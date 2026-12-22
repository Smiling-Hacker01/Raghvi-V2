package com.raghvi.assistant.ui.privacy

import java.util.Locale

/** The morning briefing time, kept by the server as "HH:MM" in the user's own time. */
object BriefingTime {
    const val DEFAULT = "08:00"

    private val pattern = Regex("""^([01]\d|2[0-3]):([0-5]\d)$""")

    /** (hour, minute) of [value]; the default 8:00 when it is missing or malformed. */
    fun parse(value: String?): Pair<Int, Int> {
        val match = pattern.matchEntire(value?.trim().orEmpty())
            ?: return parse(DEFAULT)
        return match.groupValues[1].toInt() to match.groupValues[2].toInt()
    }

    /** "07:05" — the form the server accepts. */
    fun format(hour: Int, minute: Int): String =
        String.format(Locale.US, "%02d:%02d", hour, minute)

    /** "7:05 AM" — the form shown to the user. */
    fun label(value: String?): String {
        val (hour, minute) = parse(value)
        val shown = if (hour % 12 == 0) 12 else hour % 12
        return String.format(
            Locale.US, "%d:%02d %s", shown, minute, if (hour < 12) "AM" else "PM"
        )
    }
}
