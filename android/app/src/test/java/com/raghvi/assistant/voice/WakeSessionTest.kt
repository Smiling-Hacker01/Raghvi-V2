package com.raghvi.assistant.voice

import ai.picovoice.porcupine.PorcupineActivationLimitException
import ai.picovoice.porcupine.PorcupineActivationThrottledException
import ai.picovoice.porcupine.PorcupineIOException
import ai.picovoice.porcupine.PorcupineKeyException
import ai.picovoice.porcupine.PorcupineRuntimeException
import com.raghvi.assistant.voice.wake.WakeEvent
import com.raghvi.assistant.voice.wake.WakeSession
import com.raghvi.assistant.voice.wake.WakeState
import com.raghvi.assistant.voice.wake.WakeWordSetup
import com.raghvi.assistant.voice.wake.classifyPorcupineError
import com.raghvi.assistant.voice.wake.wakeWordSetup
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class WakeSessionTest {
    private fun run(vararg events: WakeEvent, from: WakeState = WakeState.Off): WakeState =
        events.fold(from) { state, event -> WakeSession.next(state, event) }

    @Test
    fun `a full turn goes listen, capture, think, speak and back to listening`() {
        var state = run(WakeEvent.Start)
        assertEquals(WakeState.Listening, state)
        state = WakeSession.next(state, WakeEvent.WakeHeard)
        assertEquals(WakeState.Capturing, state)
        state = WakeSession.next(state, WakeEvent.CommandHeard("aaj ka weather batao"))
        assertEquals(WakeState.Processing, state)
        state = WakeSession.next(state, WakeEvent.ReplyReady)
        assertEquals(WakeState.Speaking, state)
        assertEquals(WakeState.Listening, WakeSession.next(state, WakeEvent.PlaybackDone))
    }

    @Test
    fun `the mic is only open to the wake engine while listening`() {
        assertTrue(WakeSession.engineRuns(WakeState.Listening))
        assertTrue(WakeSession.engineRuns(WakeState.MicBusy))
        listOf(
            WakeState.Off, WakeState.Capturing, WakeState.Processing, WakeState.Speaking,
            WakeState.Retrying("x", 1, 2000), WakeState.Unavailable("x")
        ).forEach { assertFalse("$it must not run the engine", WakeSession.engineRuns(it)) }
    }

    @Test
    fun `raghvi can't wake herself or stack sessions`() {
        // A wake hit while speaking or thinking is ignored, so her own voice can't restart her.
        assertEquals(WakeState.Speaking, WakeSession.next(WakeState.Speaking, WakeEvent.WakeHeard))
        assertEquals(WakeState.Processing, WakeSession.next(WakeState.Processing, WakeEvent.WakeHeard))
        assertEquals(WakeState.Capturing, WakeSession.next(WakeState.Capturing, WakeEvent.WakeHeard))
        // Stale callbacks from an earlier turn change nothing.
        assertEquals(WakeState.Listening, WakeSession.next(WakeState.Listening, WakeEvent.PlaybackDone))
        assertEquals(WakeState.Listening, WakeSession.next(WakeState.Listening, WakeEvent.CommandHeard("hi")))
    }

    @Test
    fun `silence or an empty command goes quietly back to listening`() {
        assertEquals(WakeState.Listening, run(WakeEvent.NothingHeard, from = WakeState.Capturing))
        assertEquals(WakeState.Listening, run(WakeEvent.CommandHeard("  "), from = WakeState.Capturing))
    }

    @Test
    fun `a failed request is still answered out loud`() {
        assertEquals(WakeState.Speaking, run(WakeEvent.ReplyFailed, from = WakeState.Processing))
    }

    @Test
    fun `engine failures back off and recover`() {
        val first = run(WakeEvent.EngineFailed("mic glitch", permanent = false, attempt = 1), from = WakeState.Listening)
        assertEquals(WakeState.Retrying("mic glitch", 1, 2_000), first)
        assertEquals(WakeState.Listening, WakeSession.next(first, WakeEvent.Start))
        val third = run(WakeEvent.EngineFailed("mic glitch", permanent = false, attempt = 3), from = WakeState.Listening)
        assertEquals(8_000L, (third as WakeState.Retrying).retryInMs)
        assertEquals(60_000L, WakeSession.backoffMs(10))
        assertEquals(60_000L, WakeSession.backoffMs(100))
    }

    @Test
    fun `a rejected key stops for good with the reason`() {
        val state = run(WakeEvent.EngineFailed("bad key", permanent = true), from = WakeState.Listening)
        assertEquals(WakeState.Unavailable("bad key"), state)
        // Nothing restarts it behind the user's back.
        assertEquals(state, WakeSession.next(state, WakeEvent.Start))
        assertEquals(state, WakeSession.next(state, WakeEvent.EngineFailed("again", permanent = false)))
    }

    @Test
    fun `another app on the mic pauses and resumes`() {
        val busy = run(WakeEvent.MicSilenced, from = WakeState.Listening)
        assertEquals(WakeState.MicBusy, busy)
        assertEquals(WakeState.MicBusy, WakeSession.next(busy, WakeEvent.WakeHeard))
        assertEquals(WakeState.Listening, WakeSession.next(busy, WakeEvent.MicFree))
    }

    @Test
    fun `stop always wins`() {
        listOf(WakeState.Listening, WakeState.Capturing, WakeState.Speaking, WakeState.MicBusy)
            .forEach { assertEquals(WakeState.Off, WakeSession.next(it, WakeEvent.Stop)) }
    }

    @Test
    fun `every state has words for the notification`() {
        assertEquals("Listening for \"Hey Raghvi\"", WakeSession.describe(WakeState.Listening))
        assertTrue(WakeSession.describe(WakeState.Retrying("mic glitch", 2, 4_000)).contains("4 s"))
        assertTrue(WakeSession.describe(WakeState.Unavailable("bad key")).contains("bad key"))
    }

    @Test
    fun `setup needs both an access key and a keyword file`() {
        assertTrue(wakeWordSetup("", listOf("hey_raghvi_android.ppn")) is WakeWordSetup.Missing)
        assertTrue(wakeWordSetup("key", listOf("readme.txt")) is WakeWordSetup.Missing)
        assertEquals(
            WakeWordSetup.Ready("key", listOf("wakeword/aur_raghvi.ppn", "wakeword/hey_raghvi.ppn")),
            wakeWordSetup(" key ", listOf("hey_raghvi.ppn", "notes.txt", "aur_raghvi.PPN".lowercase()))
        )
    }

    @Test
    fun `porcupine errors are split into retry and stop`() {
        assertTrue(classifyPorcupineError(PorcupineKeyException("x")).permanent)
        assertTrue(classifyPorcupineError(PorcupineActivationLimitException("x")).permanent)
        assertTrue(classifyPorcupineError(PorcupineIOException("x")).permanent)
        assertFalse(classifyPorcupineError(PorcupineActivationThrottledException("x")).permanent)
        assertFalse(classifyPorcupineError(PorcupineRuntimeException("x")).permanent)
    }
}
