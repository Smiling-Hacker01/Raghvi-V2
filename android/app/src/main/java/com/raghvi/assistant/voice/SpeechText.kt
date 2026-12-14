package com.raghvi.assistant.voice

/**
 * Cleans text before it is spoken aloud so the voice sounds like a person talking, not
 * someone reading markup. Strips emoji/pictographs (never read a 😊 out loud), leftover
 * XML tags, markdown emphasis/links/code, and URLs, then tidies whitespace.
 *
 * The backend already returns a cleaned spoken field (hindi_text) for the live path, but
 * the on-device TTS fallback can be handed raw chat text from any path — this is the
 * last line of defence so an emoji or a `**bold**` marker is never pronounced.
 */
object SpeechText {

    // Emoji / pictographs / variation selectors / zero-width joiners. Uses code-point
    // syntax (\x{...}) so supplementary emoji (U+1F000+) match correctly in Java regex —
    // raw surrogate ranges do not. Extra ranges cover dingbats, symbols and arrows.
    private val emoji = Regex(
        "[\\x{1F000}-\\x{1FFFF}]" + // emoji & pictographs (😊 🎉 🔥 …)
            "|[\\x{2600}-\\x{27BF}]" + // misc symbols + dingbats
            "|[\\x{2300}-\\x{23FF}]" + // technical (⏰ etc.)
            "|[\\x{2B00}-\\x{2BFF}]" + // arrows/stars (⭐ etc.)
            "|[\\x{2190}-\\x{21FF}]" + // arrows
            "|[\\x{FE00}-\\x{FE0F}]" + // variation selectors
            "|[\\x{200B}-\\x{200D}]" + // zero-width chars
            "|\\x{20E3}|\\x{2764}|\\x{2122}|\\x{2139}"
    )

    private val htmlTag = Regex("<[^>]+>")
    private val codeFence = Regex("```[\\s\\S]*?```")
    private val inlineCode = Regex("`([^`]+)`")
    private val mdLink = Regex("\\[([^\\]]+)]\\([^)]+\\)")
    private val url = Regex("https?://\\S+")
    private val header = Regex("(?m)^\\s*#{1,6}\\s+")
    private val bold = Regex("\\*\\*([^*]+)\\*\\*")
    private val italicStar = Regex("\\*([^*]+)\\*")
    private val boldUnderscore = Regex("__([^_]+)__")
    private val italicUnderscore = Regex("_([^_]+)_")
    private val strike = Regex("~~([^~]+)~~")
    private val bullet = Regex("(?m)^\\s*[-*•]\\s+")
    private val quote = Regex("(?m)^\\s*>\\s*")
    private val whitespace = Regex("[ \\t]+")
    private val newlines = Regex("\\n+")

    fun clean(raw: String): String {
        var t = raw
        t = codeFence.replace(t, " ")
        t = htmlTag.replace(t, " ")
        t = mdLink.replace(t, "$1")
        t = url.replace(t, " ")
        t = inlineCode.replace(t, "$1")
        t = header.replace(t, "")
        t = bold.replace(t, "$1")
        t = boldUnderscore.replace(t, "$1")
        t = italicStar.replace(t, "$1")
        t = italicUnderscore.replace(t, "$1")
        t = strike.replace(t, "$1")
        t = quote.replace(t, "")
        t = bullet.replace(t, "")
        t = emoji.replace(t, " ")
        t = newlines.replace(t, ". ")
        t = whitespace.replace(t, " ")
        return t.trim()
    }
}
