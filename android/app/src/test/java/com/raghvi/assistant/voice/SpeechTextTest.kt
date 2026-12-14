package com.raghvi.assistant.voice

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Guards the rule the user cares about most: emoji and markup are never spoken aloud. */
class SpeechTextTest {

    @Test
    fun stripsEmoji() {
        val out = SpeechText.clean("Hey! 😊 I'm so happy for you 🎉🔥")
        assertFalse(out.contains("😊"))
        assertFalse(out.contains("🎉"))
        assertFalse(out.contains("🔥"))
        assertTrue(out.startsWith("Hey!"))
    }

    @Test
    fun stripsMarkdownEmphasisAndKeepsWords() {
        assertEquals("That is really important", SpeechText.clean("That is **really** _important_"))
    }

    @Test
    fun stripsLinksKeepingAnchorText() {
        assertEquals("see the docs", SpeechText.clean("see [the docs](https://example.com)"))
    }

    @Test
    fun stripsBulletsAndHeaders() {
        val out = SpeechText.clean("# Title\n- first\n- second")
        assertFalse(out.contains("#"))
        assertFalse(out.contains("- "))
        assertTrue(out.contains("first"))
        assertTrue(out.contains("second"))
    }

    @Test
    fun keepsPlainHindiUnchanged() {
        assertEquals("अरे! मैं राघवी हूँ।", SpeechText.clean("अरे! मैं राघवी हूँ।"))
    }

    @Test
    fun emptyAfterStrippingReturnsEmpty() {
        assertEquals("", SpeechText.clean("🎉🔥😊"))
    }
}
