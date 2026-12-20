package com.raghvi.assistant.voice

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.util.Log

/**
 * The one audio-focus contract for Raghvi speaking or taking a spoken command: other media
 * is ducked (lowered), never paused, and focus is given back as soon as Raghvi is done.
 * Listening for the wake word never takes focus.
 */
object ReplyAudioFocus {
    private const val TAG = "ReplyAudioFocus"

    val attributes: AudioAttributes = AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_ASSISTANT)
        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
        .build()

    private var request: AudioFocusRequest? = null
    private var manager: AudioManager? = null
    private var onLoss: (() -> Unit)? = null

    /**
     * Takes transient, duckable focus. [onLost] runs if another app takes focus for real
     * (a phone call, a navigation prompt), so the caller can stop speaking. Returns false
     * when the system refuses focus; the caller should not play over it.
     */
    @Synchronized
    fun acquire(context: Context, onLost: () -> Unit = {}): Boolean {
        onLoss = onLost
        if (request != null) return true
        val audioManager = context.applicationContext.getSystemService(AudioManager::class.java) ?: return true
        val focus = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
            .setAudioAttributes(attributes)
            .setOnAudioFocusChangeListener { change ->
                if (change == AudioManager.AUDIOFOCUS_LOSS || change == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT) {
                    Log.i(TAG, "Audio focus lost ($change)")
                    val callback = onLoss
                    release()
                    callback?.invoke()
                }
            }
            .build()
        val result = audioManager.requestAudioFocus(focus)
        if (result != AudioManager.AUDIOFOCUS_REQUEST_GRANTED) {
            Log.w(TAG, "Audio focus refused ($result)")
            return false
        }
        request = focus
        manager = audioManager
        return true
    }

    @Synchronized
    fun release() {
        request?.let { manager?.abandonAudioFocusRequest(it) }
        request = null
        manager = null
        onLoss = null
    }
}
