package com.raghvi.assistant.network

import kotlinx.serialization.SerializationException
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

/**
 * One event from the live-voice SSE stream (POST /chat/live-gemini-voice/stream).
 *
 * The backend emits, in order: [Meta], then one [Audio] per spoken sentence (so the
 * client can start playing the first sentence before the reply is complete), then a
 * final [Done] carrying the display text and any action proposal. [Error] is emitted
 * if the stream could not be parsed.
 */
sealed interface LiveVoiceEvent {
    data class Meta(val userMessage: String) : LiveVoiceEvent

    data class Audio(
        val seq: Int,
        val text: String,
        val audioBase64: String?,
        val provider: String?
    ) : LiveVoiceEvent

    data class Done(
        val assistantMessage: String,
        val hindiText: String?,
        val provider: String?,
        val actionProposal: ActionProposalPayload?
    ) : LiveVoiceEvent

    data class Error(val detail: String) : LiveVoiceEvent
}

@Serializable
private data class MetaData(val user_message: String = "")

@Serializable
private data class AudioData(
    val seq: Int = 0,
    val text: String = "",
    val audio_base64: String? = null,
    val provider: String? = null
)

@Serializable
private data class DoneData(
    val assistant_message: String = "",
    val hindi_text: String? = null,
    val provider: String? = null,
    val action_proposal: ActionProposalPayload? = null
)

@Serializable
private data class ErrorData(val detail: String = "Streaming failed")

/**
 * Pure (Android-free) parser for a single SSE event, so it can be unit-tested on the JVM.
 * Keeps base64 audio as a string — decoding happens later, on the device.
 */
object LiveVoiceSseParser {
    private val json = Json {
        ignoreUnknownKeys = true
        coerceInputValues = true
        isLenient = true
    }

    /** Parse one event; returns null for unknown event names or unparseable data. */
    fun parse(eventName: String, data: String): LiveVoiceEvent? {
        if (data.isBlank()) return null
        return try {
            when (eventName) {
                "meta" -> LiveVoiceEvent.Meta(json.decodeFromString<MetaData>(data).user_message)
                "audio" -> json.decodeFromString<AudioData>(data).let {
                    LiveVoiceEvent.Audio(it.seq, it.text, it.audio_base64, it.provider)
                }
                "done" -> json.decodeFromString<DoneData>(data).let {
                    LiveVoiceEvent.Done(
                        it.assistant_message,
                        it.hindi_text,
                        it.provider,
                        it.action_proposal
                    )
                }
                "error" -> LiveVoiceEvent.Error(json.decodeFromString<ErrorData>(data).detail)
                else -> null
            }
        } catch (e: SerializationException) {
            null
        }
    }
}
