package com.raghvi.assistant.network

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class LiveVoiceSseParserTest {

    @Test
    fun parsesMetaEvent() {
        val e = LiveVoiceSseParser.parse("meta", """{"user_message":"hello"}""")
        assertTrue(e is LiveVoiceEvent.Meta)
        assertEquals("hello", (e as LiveVoiceEvent.Meta).userMessage)
    }

    @Test
    fun parsesAudioEventKeepingBase64AsString() {
        val e = LiveVoiceSseParser.parse(
            "audio",
            """{"seq":2,"text":"नमस्ते!","audio_base64":"QUJD","provider":"Raghvi Voice (Premium)"}"""
        )
        assertTrue(e is LiveVoiceEvent.Audio)
        e as LiveVoiceEvent.Audio
        assertEquals(2, e.seq)
        assertEquals("नमस्ते!", e.text)
        assertEquals("QUJD", e.audioBase64)
        assertEquals("Raghvi Voice (Premium)", e.provider)
    }

    @Test
    fun audioEventToleratesNullAudio() {
        val e = LiveVoiceSseParser.parse("audio", """{"seq":0,"text":"hi","audio_base64":null}""")
        assertTrue(e is LiveVoiceEvent.Audio)
        assertNull((e as LiveVoiceEvent.Audio).audioBase64)
    }

    @Test
    fun parsesDoneEventWithoutActionProposal() {
        val e = LiveVoiceSseParser.parse(
            "done",
            """{"assistant_message":"Hi! ✨","hindi_text":"नमस्ते","provider":"Raghvi Voice","action_proposal":null}"""
        )
        assertTrue(e is LiveVoiceEvent.Done)
        e as LiveVoiceEvent.Done
        assertEquals("Hi! ✨", e.assistantMessage)
        assertEquals("नमस्ते", e.hindiText)
        assertNull(e.actionProposal)
    }

    @Test
    fun parsesStatusEvent() {
        val e = LiveVoiceSseParser.parse("status", """{"text":"Checking your mail"}""")
        assertEquals(LiveVoiceEvent.Status("Checking your mail"), e)
    }

    @Test
    fun blankStatusIsIgnored() {
        assertNull(LiveVoiceSseParser.parse("status", """{"text":"  "}"""))
    }

    @Test
    fun parsesFinalErrorEvent() {
        val e = LiveVoiceSseParser.parse("error", """{"detail":"no reply","retryable":false}""")
        assertEquals(LiveVoiceEvent.Error("no reply", retryable = false), e)
    }

    @Test
    fun parsesErrorEvent() {
        val e = LiveVoiceSseParser.parse("error", """{"detail":"boom"}""")
        assertTrue(e is LiveVoiceEvent.Error)
        assertEquals("boom", (e as LiveVoiceEvent.Error).detail)
    }

    @Test
    fun unknownEventOrBadDataReturnsNull() {
        assertNull(LiveVoiceSseParser.parse("whatever", """{"x":1}"""))
        assertNull(LiveVoiceSseParser.parse("audio", "not-json"))
        assertNull(LiveVoiceSseParser.parse("meta", ""))
    }
}
