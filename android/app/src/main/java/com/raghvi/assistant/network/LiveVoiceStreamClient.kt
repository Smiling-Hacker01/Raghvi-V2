package com.raghvi.assistant.network

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import kotlin.coroutines.coroutineContext

/**
 * Streams Raghvi's live-voice reply from POST /chat/live-gemini-voice/stream as a
 * cold [Flow] of [LiveVoiceEvent]s, so the UI can play each spoken sentence the moment
 * it arrives instead of waiting for the whole reply.
 *
 * Runs on [Dispatchers.IO]; cancelling the collecting coroutine closes the HTTP call.
 */
object LiveVoiceStreamClient {
    private const val PATH = "chat/live-gemini-voice/stream"
    private val jsonMedia = "application/json".toMediaType()
    private val json = Json {
        ignoreUnknownKeys = true
        isLenient = true
        encodeDefaults = true
    }

    fun stream(
        message: String,
        mode: String = "chat",
        history: List<Map<String, String>> = emptyList(),
        speed: Float = 1.0f
    ): Flow<LiveVoiceEvent> = flow {
        val url = ApiClient.baseUrl().trimEnd('/') + "/" + PATH
        val payload = json.encodeToString(
            LiveGeminiVoiceRequest(message = message, mode = mode, history = history, speed = speed)
        )
        val request = Request.Builder()
            .url(url)
            .post(payload.toRequestBody(jsonMedia))
            .header("Accept", "text/event-stream")
            .build()

        val call = ApiClient.streamingClient.newCall(request)
        val response = call.execute()
        try {
            if (!response.isSuccessful) {
                emit(LiveVoiceEvent.Error("HTTP ${response.code}"))
                return@flow
            }
            val source = response.body?.source()
            if (source == null) {
                emit(LiveVoiceEvent.Error("Empty response"))
                return@flow
            }

            var eventName = ""
            val data = StringBuilder()
            while (!source.exhausted()) {
                coroutineContext.ensureActive()
                val line = source.readUtf8Line() ?: break
                when {
                    line.isEmpty() -> {
                        // Blank line terminates one SSE event.
                        if (data.isNotEmpty()) {
                            LiveVoiceSseParser.parse(eventName, data.toString())?.let { emit(it) }
                        }
                        eventName = ""
                        data.clear()
                    }
                    line.startsWith("event:") -> eventName = line.substring(6).trim()
                    line.startsWith("data:") -> {
                        if (data.isNotEmpty()) data.append('\n')
                        data.append(line.substring(5).trim())
                    }
                    // Ignore comments (":") and other SSE fields we don't use.
                }
            }
            // Flush a trailing event that had no terminating blank line.
            if (data.isNotEmpty()) {
                LiveVoiceSseParser.parse(eventName, data.toString())?.let { emit(it) }
            }
        } finally {
            call.cancel()
            response.close()
        }
    }.flowOn(Dispatchers.IO)
}
