package com.raghvi.assistant.voice

/**
 * Cleans text before it is spoken aloud so the voice sounds like a person talking, not
 * someone reading markup. Strips emoji/pictographs (never read a 😊 out loud), leftover
 * XML tags and markdown emphasis/links/code, speaks symbols the way a person would
 * ("example dot com", "500 rupees", "50 percent", "C plus plus"), then tidies whitespace.
 * Mirrors the core rules of the backend's symbol_speech module.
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

    // Tag-shaped only, so "5 < 10 and 20 > 3" is not swallowed as a tag.
    private val htmlTag = Regex("</?[A-Za-z][\\w:-]*(?:\\s[^<>]*)?/?>")
    private val codeFence = Regex("```[\\s\\S]*?```")
    private val inlineCode = Regex("`([^`]+)`")
    private val mdLink = Regex("\\[([^\\]]+)]\\([^)]+\\)")
    private val url = Regex("(?i)\\b(?:https?://|www\\.)[^\\s<>()\\[\\]]+")
    private val email = Regex("(?<![\\w.+-])([\\w.+-]+)@([A-Za-z0-9-]+(?:\\.[A-Za-z0-9-]+)+)\\b")
    private val bareDomain = Regex(
        "(?<![\\w@/.-])((?:[A-Za-z0-9-]+\\.)+(?:com|in|org|net|io|ai|co|dev|app))(?![\\w-])(/\\S*)?"
    )
    private val mention = Regex("(?<!\\w)@(\\w+)")
    private val money = Regex("(?:(\\$)|(₹|\\bRs\\.?|\\bINR))\\s?(\\d(?:[\\d,]*\\d)?(?:\\.\\d+)?)")
    private val percent = Regex("(\\d)\\s?%")
    private val ampersand = Regex("\\s*&\\s*")
    private val cPlusPlus = Regex("\\b([Cc])\\+\\+")
    private val cSharp = Regex("\\b([CFcf])#(?!\\w)")
    private val plus = Regex("(?<=\\d)\\s*\\+\\s*(?=\\d)")
    private val equalsSign = Regex("(?<=\\d)\\s*=\\s*(?=\\d)")
    // snake_case_name -> "snake case name"; must run before _italic_ stripping.
    private val snakeUnderscore = Regex("(?<=[A-Za-z0-9])_+(?=[A-Za-z0-9])")
    private val leftoverSymbols = Regex("[*_~|\\\\^#=+<>{}\\[\\]()@%$€£₹°•]")
    private val header = Regex("(?m)^\\s*#{1,6}\\s+")
    private val bold = Regex("\\*\\*([^*]+)\\*\\*")
    private val italicStar = Regex("\\*([^*]+)\\*")
    private val boldUnderscore = Regex("__([^_]+)__")
    private val italicUnderscore = Regex("_([^_]+)_")
    private val strike = Regex("~~([^~]+)~~")
    private val bullet = Regex("(?m)^\\s*[-*•]\\s+")
    private val quote = Regex("(?m)^\\s*>\\s*")
    // Her name however it is written ("Raghvi", "Raghavi", "रघवी"), said "Raagh-vee":
    // the phone's voice is Hindi, so it is spoken from Devanagari.
    private val ownName = Regex(
        "(?<![\\w\\x{0900}-\\x{097F}])(?:[Rr]a+gh+a?vi+|RAGH?A?VI|र[ाअ]?घ्?व[ीि])" +
            "(?![\\w\\x{0900}-\\x{097F}])"
    )
    private val whitespace = Regex("[ \\t]+")
    private val newlines = Regex("\\n+")

    /** "www.example.com" -> "example dot com". */
    private fun spokenDomain(domain: String): String =
        domain.removePrefix("www.").split('.').filter { it.isNotEmpty() }.joinToString(" dot ")

    fun clean(raw: String): String {
        var t = raw
        t = codeFence.replace(t, " ")
        t = htmlTag.replace(t, " ")
        t = mdLink.replace(t, "$1")
        t = url.replace(t) { m ->
            val host = m.value.replace(Regex("(?i)^https?://"), "")
                .split('/', '?', '#', ':').first().trimEnd('.', ',', ';', '!')
            " ${spokenDomain(host)} "
        }
        t = email.replace(t) { m ->
            val local = m.groupValues[1].replace(".", " dot ").replace("_", " underscore ")
            " $local at ${spokenDomain(m.groupValues[2])} "
        }
        t = bareDomain.replace(t) { m -> " ${spokenDomain(m.groupValues[1])} " }
        t = snakeUnderscore.replace(t, " ")
        t = mention.replace(t, "at $1")
        t = cPlusPlus.replace(t, "$1 plus plus")
        t = cSharp.replace(t) { m -> "${m.groupValues[1].uppercase()} sharp" }
        t = money.replace(t) { m ->
            val unit = if (m.groupValues[1].isNotEmpty()) "dollars" else "rupees"
            "${m.groupValues[3]} $unit"
        }
        t = percent.replace(t, "$1 percent")
        t = ampersand.replace(t, " and ")
        t = plus.replace(t, " plus ")
        t = equalsSign.replace(t, " equals ")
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
        t = leftoverSymbols.replace(t, " ")
        t = ownName.replace(t, "राघवी")
        t = newlines.replace(t, ". ")
        t = whitespace.replace(t, " ")
        return t.trim()
    }
}
