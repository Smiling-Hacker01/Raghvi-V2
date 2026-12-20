package com.raghvi.assistant.voice

import android.content.Context
import android.os.Handler
import android.os.Looper
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.util.Log
import java.util.Locale

/**
 * On-device Hindi text-to-speech fallback.
 *
 * Used to speak Raghvi's reply out loud when the backend did not return cloned-voice
 * audio. Initialization is asynchronous, so a request made before the engine is ready is
 * queued and spoken on init. Speaking takes duckable audio focus like [AudioPlayer], and
 * `onDone` runs exactly once when the utterance ends, fails or is replaced.
 */
object RaghviTts {
    private const val TAG = "RaghviTts"
    private val hindi = Locale("hi", "IN")
    private val mainHandler = Handler(Looper.getMainLooper())

    private var tts: TextToSpeech? = null
    private var appContext: Context? = null
    private var pending: Pair<String, () -> Unit>? = null
    private var current: Pair<String, () -> Unit>? = null

    /** True while an utterance is being spoken. */
    val isSpeaking: Boolean get() = current != null

    fun speak(context: Context, text: String, onDone: () -> Unit = {}) {
        // Never speak emoji or markdown markers aloud.
        val clean = SpeechText.clean(text)
        mainHandler.post {
            if (clean.isEmpty()) {
                onDone()
                return@post
            }
            appContext = context.applicationContext
            val engine = tts
            if (engine == null) {
                pending?.second?.invoke()
                pending = clean to onDone
                tts = TextToSpeech(context.applicationContext) { status -> onInit(status) }
            } else {
                say(clean, onDone)
            }
        }
    }

    private fun onInit(status: Int) {
        mainHandler.post {
            val queued = pending
            pending = null
            if (status != TextToSpeech.SUCCESS) {
                Log.w(TAG, "TextToSpeech init failed with status $status")
                tts = null
                queued?.second?.invoke()
                return@post
            }
            tts?.apply {
                runCatching { language = hindi }
                setAudioAttributes(ReplyAudioFocus.attributes)
                setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(utteranceId: String?) {}
                    override fun onDone(utteranceId: String?) = finish(utteranceId)

                    @Deprecated("Deprecated in Java")
                    override fun onError(utteranceId: String?) = finish(utteranceId)
                    override fun onError(utteranceId: String?, errorCode: Int) = finish(utteranceId)
                    override fun onStop(utteranceId: String?, interrupted: Boolean) = finish(utteranceId)
                })
            }
            queued?.let { (text, done) -> say(text, done) }
        }
    }

    private fun say(text: String, onDone: () -> Unit) {
        finishNow(current?.first) // a new reply replaces the one still speaking
        val context = appContext
        if (context == null || !ReplyAudioFocus.acquire(context) { tts?.stop() }) {
            onDone()
            return
        }
        val id = "raghvi-${System.nanoTime()}"
        current = id to onDone
        val result = runCatching { tts?.speak(text, TextToSpeech.QUEUE_FLUSH, null, id) }.getOrNull()
        if (result != TextToSpeech.SUCCESS) {
            Log.w(TAG, "TextToSpeech refused the utterance ($result)")
            finish(id)
        }
    }

    // TTS callbacks arrive on a binder thread; hop to main.
    private fun finish(utteranceId: String?) {
        mainHandler.post { finishNow(utteranceId) }
    }

    // Main thread only.
    private fun finishNow(utteranceId: String?) {
        val active = current ?: return
        if (utteranceId != null && active.first != utteranceId) return
        current = null
        ReplyAudioFocus.release()
        active.second()
    }

    fun shutdown() {
        mainHandler.post {
            runCatching { tts?.shutdown() }
            tts = null
            pending?.second?.invoke()
            pending = null
            current?.let { finishNow(it.first) }
        }
    }
}
