package com.raghvi.assistant.voice

import org.junit.Assert.assertEquals
import org.junit.Test

class PlaybackCallbackTest {
    @Test
    fun `finishing runs the callback once, however often it is reported`() {
        var calls = 0
        val callback = PlaybackCallback()
        callback.track { calls++ }
        callback.finish() // e.g. MediaPlayer error
        callback.finish() // then the stop that follows it
        assertEquals(1, calls)
    }

    @Test
    fun `a replaced playback still counts as finished`() {
        val ended = mutableListOf<String>()
        val callback = PlaybackCallback()
        callback.track { ended += "first" }
        callback.track { ended += "second" }
        assertEquals(listOf("first"), ended)
        callback.finish()
        assertEquals(listOf("first", "second"), ended)
    }

    @Test
    fun `finishing with nothing playing does nothing`() {
        PlaybackCallback().finish()
    }
}
