package com.raghvi.assistant.voice

/**
 * Holds the `onFinished` callback of the playback in progress and runs it exactly once,
 * however that playback ends: it finished, failed, was stopped, or was replaced.
 */
class PlaybackCallback {
    private var pending: (() -> Unit)? = null

    /** Starts tracking a new playback. Any earlier one counts as finished (it was replaced). */
    fun track(onFinished: () -> Unit) {
        finish()
        pending = onFinished
    }

    /** The current playback ended. Safe to call more than once; only the first call runs it. */
    fun finish() {
        val callback = pending
        pending = null
        callback?.invoke()
    }
}
