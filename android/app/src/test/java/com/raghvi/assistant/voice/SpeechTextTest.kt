package com.raghvi.assistant.voice

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Guards the rule the user cares about most: emoji and markup are never spoken aloud. */
class SpeechTextTest {

    @Test
    fun ownNameIsSpokenAsRaaghVee() {
        assertEquals("मैं राघवी हूँ", SpeechText.clean("मैं Raghavi हूँ"))
        assertEquals("Hi, I'm राघवी!", SpeechText.clean("Hi, I'm Raghvi!"))
        assertEquals("राघवी", SpeechText.clean("रघवी"))
        assertEquals("Raghavendra", SpeechText.clean("Raghavendra"))
    }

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
    fun speaksEmailsAndUrlsInsteadOfDroppingThem() {
        assertEquals(
            "Mail rahul dot k at example dot com or visit google dot com now.",
            SpeechText.clean("Mail rahul.k@example.com or visit https://www.google.com/search?q=1 now."),
        )
        assertEquals("Open example dot co dot in", SpeechText.clean("Open example.co.in"))
    }

    @Test
    fun speaksCurrencyPercentAndAmpersand() {
        assertEquals(
            "Pay 500 rupees, 20 dollars and 200 rupees at 50 percent off",
            SpeechText.clean("Pay ₹500, \$20 & Rs. 200 at 50% off"),
        )
    }

    @Test
    fun speaksCodeNamesMathsAndMentions() {
        assertEquals("C plus plus and C sharp", SpeechText.clean("C++ & C#"))
        assertEquals("2 plus 2 equals 4", SpeechText.clean("2 + 2 = 4"))
        assertEquals("ask at dev team about max retry count", SpeechText.clean("ask @dev_team about max_retry_count"))
    }

    @Test
    fun comparisonIsNotMistakenForATag() {
        val out = SpeechText.clean("5 < 10 and 20 > 3")
        assertTrue(out.contains("10 and 20"))
    }

    @Test
    fun leavesNoSpeakableSymbols() {
        val out = SpeechText.clean("Done! (really) [ok] {x} | ~ ^ ≈ #tag *star*")
        assertFalse(out.any { it in "*_~|\\^#=+<>{}[]()@%$€£₹°•" })
    }

        @Test
    fun emptyAfterStrippingReturnsEmpty() {
        assertEquals("", SpeechText.clean("🎉🔥😊"))
    }
}
