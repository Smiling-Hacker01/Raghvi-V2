package com.raghvi.assistant.voice

import android.content.Context
import android.speech.tts.TextToSpeech
import android.util.Log
import java.util.Locale

/**
 * On-device Hindi text-to-speech fallback.
 *
 * Used to speak Raghvi's reply out loud when the backend did not return cloned-voice
 * audio (e.g. the IndicF5 GPU sidecar isn't running). Initialization is asynchronous,
 * so a request made before the engine is ready is queued and spoken on init.
 */
object RaghviTts {
    private const val TAG = "RaghviTts"
    private val hindi = Locale("hi", "IN")

    private var tts: TextToSpeech? = null
    private var pending: String? = null

    fun speak(context: Context, text: String) {
        // Never speak emoji or markdown markers aloud — strip them first so the voice
        // sounds like a person talking, not someone reading symbols.
        val clean = SpeechText.clean(text)
        if (clean.isEmpty()) return

        val engine = tts
        if (engine == null) {
            pending = clean
            tts = TextToSpeech(context.applicationContext) { status ->
                if (status == TextToSpeech.SUCCESS) {
                    runCatching { tts?.language = hindi }
                    pending?.let { say(it) }
                    pending = null
                } else {
                    Log.w(TAG, "TextToSpeech init failed with status $status")
                    pending = null
                }
            }
        } else {
            say(clean)
        }
    }

    private fun say(text: String) {
        runCatching {
            tts?.speak(text, TextToSpeech.QUEUE_FLUSH, null, "raghvi-${System.currentTimeMillis()}")
        }
    }

    fun shutdown() {
        runCatching { tts?.shutdown() }
        tts = null
        pending = null
    }
}
