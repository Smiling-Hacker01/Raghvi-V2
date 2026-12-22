package com.raghvi.assistant.ui.today

import com.raghvi.assistant.network.CalendarEventItem
import com.raghvi.assistant.network.CalendarEventsResponse
import com.raghvi.assistant.network.TaskItem
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.Locale

/** What the calendar card shows. Every way of having no events says why. */
sealed interface CalendarSection {
    data object Loading : CalendarSection
    data class Events(val events: List<TodayEvent>) : CalendarSection
    data class PremiumRequired(val detail: String) : CalendarSection
    data class NotConnected(val detail: String) : CalendarSection
    data class NeedsReauth(val detail: String) : CalendarSection
    data class Unavailable(val detail: String) : CalendarSection
}

data class TodayEvent(
    val id: String,
    val title: String,
    val timeRange: String,
    val attendeeCount: Int,
    val meetLink: String?
)

private val timeFormat = DateTimeFormatter.ofPattern("h:mm a", Locale.ENGLISH)

/** Turns the backend answer into what the card shows, with times in the user's own zone. */
fun calendarSection(response: CalendarEventsResponse): CalendarSection {
    val fallback = "Your calendar isn't available right now."
    return when (response.status) {
        "ok" -> {
            val zone = zoneOrDefault(response.timezone)
            CalendarSection.Events(response.events.map { it.toTodayEvent(zone) })
        }
        "premium_required" -> CalendarSection.PremiumRequired(
            response.detail ?: "Your calendar is part of Premium."
        )
        "not_connected" -> CalendarSection.NotConnected(
            response.detail ?: "Connect your Google account to see your calendar."
        )
        "needs_reauth" -> CalendarSection.NeedsReauth(
            response.detail ?: "Google needs you to sign in again."
        )
        else -> CalendarSection.Unavailable(response.detail ?: fallback)
    }
}

private fun CalendarEventItem.toTodayEvent(zone: ZoneId): TodayEvent {
    val from = OffsetDateTime.parse(start).atZoneSameInstant(zone)
    val to = OffsetDateTime.parse(end).atZoneSameInstant(zone)
    return TodayEvent(
        id = id,
        title = title,
        timeRange = "${from.format(timeFormat)} – ${to.format(timeFormat)}",
        attendeeCount = attendees.size,
        meetLink = meet_link
    )
}

fun zoneOrDefault(name: String?): ZoneId =
    name?.let { runCatching { ZoneId.of(it) }.getOrNull() } ?: ZoneId.systemDefault()

/** Open tasks split the way the Today screen lists them. */
data class TodayTasks(
    val overdue: List<TaskItem>,
    val dueToday: List<TaskItem>,
    val later: List<TaskItem>,
    /** Daily habits not yet ticked off today. */
    val habits: List<TaskItem> = emptyList()
) {
    val isEmpty: Boolean
        get() = overdue.isEmpty() && dueToday.isEmpty() && later.isEmpty() && habits.isEmpty()
}

/**
 * Splits open tasks into overdue, due today (a one-off with no date is for today), daily habits
 * still to tick, and the rest (goals and later days), soonest first. Done, missed and dropped
 * tasks are left out. [laterLimit] keeps the screen short; the Tasks screen has all.
 */
fun todayTasks(
    tasks: List<TaskItem>,
    today: LocalDate,
    zone: ZoneId,
    laterLimit: Int = 3
): TodayTasks {
    val open = tasks.filter { it.status == "pending" || it.status == "in_progress" }
    val habits = open.filter { it.kind == "habit" && !it.done_today }.sortedBy { it.remind_time ?: "99:99" }
    val rest = open.filter { it.kind != "habit" }
    val dated = rest.mapNotNull { task -> dueDate(task.due_date, zone)?.let { task to it } }
        .sortedBy { it.second }
    val overdue = dated.filter { it.second < today }.map { it.first }
    val dueToday = dated.filter { it.second == today }.map { it.first }
    val upcoming = dated.filter { it.second > today }.map { it.first }
    val datedIds = dated.map { it.first.id }.toSet()
    val (undatedToday, undatedLater) = rest.filter { it.id !in datedIds }.partition { it.kind == "task" }
    return TodayTasks(overdue, dueToday + undatedToday, (upcoming + undatedLater).take(laterLimit), habits)
}

/**
 * The calendar day a task is due, in [zone]. The backend may send an offset, a bare
 * timestamp (stored as UTC) or a plain date. Anything else is treated as undated.
 */
fun dueDate(raw: String?, zone: ZoneId): LocalDate? {
    if (raw.isNullOrBlank()) return null
    runCatching { return OffsetDateTime.parse(raw).atZoneSameInstant(zone).toLocalDate() }
    runCatching {
        return LocalDateTime.parse(raw).atOffset(ZoneOffset.UTC).atZoneSameInstant(zone).toLocalDate()
    }
    return runCatching { LocalDate.parse(raw) }.getOrNull()
}
