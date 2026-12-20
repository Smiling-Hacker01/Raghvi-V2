package com.raghvi.assistant.voice.wake

import kotlin.math.min

/**
 * Where the hands-free assistant is. Exactly one state at a time, so the wake engine, the
 * command recognizer and reply playback never hold the microphone or speaker together.
 *
 * Off -> Listening -> Capturing -> Processing -> Speaking -> Listening
 *
 * Listening is the only state with the wake engine running. It takes no audio focus, so
 * media in other apps keeps playing. Capturing and Speaking duck other media briefly.
 */
sealed interface WakeState {
    data object Off : WakeState
    data object Listening : WakeState
    data object Capturing : WakeState
    data object Processing : WakeState
    data object Speaking : WakeState

    /** Another app took the microphone; the engine keeps running and resumes on its own. */
    data object MicBusy : WakeState

    /** The engine failed; it is retried after [retryInMs]. */
    data class Retrying(val reason: String, val attempt: Int, val retryInMs: Long) : WakeState

    /** Cannot run until the user fixes something (setup, key, permission). */
    data class Unavailable(val reason: String) : WakeState
}

sealed interface WakeEvent {
    data object Start : WakeEvent
    data object WakeHeard : WakeEvent
    data class CommandHeard(val text: String) : WakeEvent
    data object NothingHeard : WakeEvent
    data object ReplyReady : WakeEvent
    data object ReplyFailed : WakeEvent
    data object PlaybackDone : WakeEvent
    data object MicSilenced : WakeEvent
    data object MicFree : WakeEvent
    /** [attempt] counts failures in a row (the service resets it once listening holds). */
    data class EngineFailed(val reason: String, val permanent: Boolean, val attempt: Int = 1) : WakeEvent
    data class CannotRun(val reason: String) : WakeEvent
    data object Stop : WakeEvent
}

object WakeSession {
    private const val FIRST_RETRY_MS = 2_000L
    private const val MAX_RETRY_MS = 60_000L

    /** Waits 2 s, 4 s, 8 s ... up to a minute between engine restarts. */
    fun backoffMs(attempt: Int): Long =
        min(MAX_RETRY_MS, FIRST_RETRY_MS shl (attempt.coerceIn(1, 16) - 1))

    /**
     * The next state. Events that make no sense in the current state are ignored (the state
     * is returned unchanged), e.g. a late wake hit while a reply is playing.
     */
    fun next(state: WakeState, event: WakeEvent): WakeState = when (event) {
        WakeEvent.Stop -> WakeState.Off
        is WakeEvent.CannotRun -> WakeState.Unavailable(event.reason)
        WakeEvent.Start -> when (state) {
            WakeState.Off, is WakeState.Retrying -> WakeState.Listening
            else -> state
        }
        WakeEvent.WakeHeard -> if (state == WakeState.Listening) WakeState.Capturing else state
        is WakeEvent.CommandHeard -> when {
            state != WakeState.Capturing -> state
            event.text.isBlank() -> WakeState.Listening
            else -> WakeState.Processing
        }
        WakeEvent.NothingHeard -> if (state == WakeState.Capturing) WakeState.Listening else state
        WakeEvent.ReplyReady -> if (state == WakeState.Processing) WakeState.Speaking else state
        WakeEvent.ReplyFailed -> if (state == WakeState.Processing) WakeState.Speaking else state
        WakeEvent.PlaybackDone -> if (state == WakeState.Speaking) WakeState.Listening else state
        WakeEvent.MicSilenced -> if (state == WakeState.Listening) WakeState.MicBusy else state
        WakeEvent.MicFree -> if (state == WakeState.MicBusy) WakeState.Listening else state
        is WakeEvent.EngineFailed -> when {
            state == WakeState.Off || state is WakeState.Unavailable -> state
            event.permanent -> WakeState.Unavailable(event.reason)
            else -> WakeState.Retrying(event.reason, event.attempt, backoffMs(event.attempt))
        }
    }

    /** Only these states may have the wake engine reading the microphone. */
    fun engineRuns(state: WakeState): Boolean = state == WakeState.Listening || state == WakeState.MicBusy

    /** Text for the foreground-service notification, so the user always sees what it's doing. */
    fun describe(state: WakeState): String = when (state) {
        WakeState.Off -> "Off"
        WakeState.Listening -> "Listening for \"Hey Raghvi\""
        WakeState.Capturing -> "Listening to you…"
        WakeState.Processing -> "Thinking…"
        WakeState.Speaking -> "Speaking…"
        WakeState.MicBusy -> "Paused: another app is using the microphone"
        is WakeState.Retrying -> "Paused: ${state.reason}. Trying again in ${state.retryInMs / 1000} s"
        is WakeState.Unavailable -> "Off: ${state.reason}"
    }
}
