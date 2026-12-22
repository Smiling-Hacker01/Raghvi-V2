package com.raghvi.assistant.ui.tasks

import com.raghvi.assistant.network.TaskItem
import java.time.LocalDate
import java.time.ZoneId
import java.time.temporal.ChronoUnit

/** The four views of the Tasks screen. */
enum class TaskSection(val label: String) {
    TODAY("Today"),
    HABITS("Habits"),
    GOALS("Goals"),
    HISTORY("History")
}

/**
 * Sorts tasks into the Tasks screen's sections, in the user's own days. The server keeps
 * times as UTC without an offset; [zone] is the phone's timezone.
 */
object TaskSections {
    private val OPEN = setOf("pending", "in_progress")
    private val CLOSED = setOf("completed", "failed", "archived")

    fun isOpen(task: TaskItem) = task.status in OPEN

    /** The local calendar day a task is due, or null. */
    fun dueDay(task: TaskItem, zone: ZoneId): LocalDate? = localDay(task.due_date, zone)

    /**
     * A server time as a day in [zone], or null. Bare timestamps are UTC; a timestamp with an
     * offset (or "Z") is honoured; a plain date is taken as is.
     */
    fun localDay(raw: String?, zone: ZoneId): LocalDate? = com.raghvi.assistant.ui.today.dueDate(raw, zone)

    fun of(tasks: List<TaskItem>, section: TaskSection, today: LocalDate, zone: ZoneId): List<TaskItem> =
        when (section) {
            // One-off tasks for today, and any whose day passed but aren't closed yet.
            TaskSection.TODAY -> tasks
                .filter { it.kind == "task" && isOpen(it) }
                .filter { dueDay(it, zone)?.let { day -> !day.isAfter(today) } ?: true }
                .sortedWith(compareBy({ dueDay(it, zone) }, { it.due_date }))
            TaskSection.HABITS -> tasks
                .filter { it.kind == "habit" && isOpen(it) }
                .sortedWith(compareBy({ it.done_today }, { it.remind_time ?: "99" }))
            // Goals, then one-off tasks planned for later days.
            TaskSection.GOALS -> tasks
                .filter { isOpen(it) && (it.kind == "goal" || (it.kind == "task" && dueDay(it, zone)?.isAfter(today) == true)) }
                .sortedWith(compareBy { dueDay(it, zone) ?: LocalDate.MAX })
            TaskSection.HISTORY -> tasks
                .filter { it.status in CLOSED }
                .sortedByDescending { it.completed_at ?: it.failed_at ?: it.updated_at }
        }

    fun counts(tasks: List<TaskItem>, today: LocalDate, zone: ZoneId): Map<TaskSection, Int> =
        TaskSection.entries.associateWith { of(tasks, it, today, zone).size }

    /** The deadline as the user reads it: "Today", "Tomorrow", "5 days left", "Overdue 2 days". */
    fun deadlineLabel(task: TaskItem, today: LocalDate, zone: ZoneId): String? {
        if (!isOpen(task)) {
            // History: what happened, and on which day.
            val (word, day) = when (task.status) {
                "completed" -> "Done" to (localDay(task.completed_at, zone) ?: dueDay(task, zone))
                "failed" -> "Not done" to dueDay(task, zone)
                else -> "Dropped" to null
            }
            return day?.let { "$word · ${it.dayOfMonth} ${month(it)}" } ?: word
        }
        if (task.kind == "habit") {
            return task.remind_time?.let { "Every day at ${clock(it)}" } ?: "Every day"
        }
        val day = dueDay(task, zone) ?: return null
        val days = ChronoUnit.DAYS.between(today, day)
        return when {
            days == 0L -> "Today"
            days == 1L -> "Tomorrow"
            days > 1L -> "$days days left"
            days == -1L -> "Overdue 1 day"
            else -> "Overdue ${-days} days"
        }
    }

    /** The tab a new task shows up in, so the user sees it right after saving. */
    fun sectionFor(kind: String, day: LocalDate?, today: LocalDate): TaskSection = when {
        kind == "habit" -> TaskSection.HABITS
        kind == "goal" -> TaskSection.GOALS
        day != null && day.isAfter(today) -> TaskSection.GOALS
        else -> TaskSection.TODAY
    }

    /** A picked day as the user reads it: "Today", "Tomorrow", "Thu, 24 Dec". */
    fun dayLabel(day: LocalDate, today: LocalDate): String = when (ChronoUnit.DAYS.between(today, day)) {
        0L -> "Today"
        1L -> "Tomorrow"
        else -> {
            val weekday = day.dayOfWeek.name.take(3).lowercase().replaceFirstChar { it.uppercase() }
            val year = if (day.year != today.year) " ${day.year}" else ""
            "$weekday, ${day.dayOfMonth} ${month(day)}$year"
        }
    }

    fun isLate(task: TaskItem, today: LocalDate, zone: ZoneId): Boolean =
        isOpen(task) && task.kind != "habit" && dueDay(task, zone)?.isBefore(today) == true

    /** "18:30" -> "6:30 PM". */
    fun clock(hhmm: String): String {
        val (h, m) = hhmm.split(":").map { it.toIntOrNull() ?: 0 }.let { it[0] to it.getOrElse(1) { 0 } }
        val shown = if (h % 12 == 0) 12 else h % 12
        val minutes = if (m == 0) "" else ":" + m.toString().padStart(2, '0')
        return "$shown$minutes ${if (h < 12) "AM" else "PM"}"
    }

    private fun month(day: LocalDate) =
        day.month.name.take(3).lowercase().replaceFirstChar { it.uppercase() }
}
