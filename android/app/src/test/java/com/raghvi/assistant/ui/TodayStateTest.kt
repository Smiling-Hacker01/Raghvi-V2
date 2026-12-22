package com.raghvi.assistant.ui

import com.raghvi.assistant.network.CalendarEventItem
import com.raghvi.assistant.network.CalendarEventsResponse
import com.raghvi.assistant.network.TaskItem
import com.raghvi.assistant.ui.components.RaghviTab
import com.raghvi.assistant.ui.today.CalendarSection
import com.raghvi.assistant.ui.today.calendarSection
import com.raghvi.assistant.ui.today.dueDate
import com.raghvi.assistant.ui.today.todayTasks
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.ZoneId

class TodayStateTest {
    private val kolkata = ZoneId.of("Asia/Kolkata")
    private val today = LocalDate.of(2026, 12, 19)

    private fun task(
        id: String,
        due: String?,
        status: String = "pending",
        kind: String = "task",
        doneToday: Boolean = false
    ) = TaskItem(
        id = id, title = "Task $id", status = status, due_date = due, kind = kind, done_today = doneToday,
        created_at = "2026-12-01T00:00:00", updated_at = "2026-12-01T00:00:00"
    )

    @Test
    fun `events are shown in the user's own timezone`() {
        val section = calendarSection(
            CalendarEventsResponse(
                status = "ok",
                timezone = "Asia/Kolkata",
                events = listOf(
                    CalendarEventItem(
                        id = "1", title = "Design review",
                        start = "2026-12-19T04:30:00+00:00", end = "2026-12-19T05:30:00Z",
                        attendees = listOf("a@x.com", "b@x.com"), meet_link = "https://meet.google.com/x"
                    )
                )
            )
        )
        val event = (section as CalendarSection.Events).events.single()
        assertEquals("10:00 AM – 11:00 AM", event.timeRange)
        assertEquals(2, event.attendeeCount)
        assertEquals("https://meet.google.com/x", event.meetLink)
    }

    @Test
    fun `every empty calendar says why`() {
        fun of(status: String, detail: String? = null) =
            calendarSection(CalendarEventsResponse(status = status, timezone = "UTC", detail = detail))

        assertTrue(of("premium_required") is CalendarSection.PremiumRequired)
        assertTrue(of("not_connected") is CalendarSection.NotConnected)
        assertTrue(of("needs_reauth") is CalendarSection.NeedsReauth)
        assertEquals(
            CalendarSection.Unavailable("Google is down"),
            of("unavailable", "Google is down")
        )
        // A status this app doesn't know yet is never shown as "nothing today".
        assertTrue(of("something_new") is CalendarSection.Unavailable)
        assertEquals(CalendarSection.Events(emptyList()), of("ok"))
    }

    @Test
    fun `tasks are split into overdue, today and later`() {
        val split = todayTasks(
            listOf(
                task("later", "2026-12-25T10:00:00+05:30"),
                task("today", "2026-12-19T18:00:00+05:30"),
                task("overdue", "2026-12-17"),
                task("undated", null),
                task("someday-goal", null, kind = "goal"),
                task("done", "2026-12-18", status = "completed")
            ),
            today, kolkata
        )
        assertEquals(listOf("overdue"), split.overdue.map { it.id })
        // A one-off with no date is for today, as on the Tasks screen.
        assertEquals(listOf("today", "undated"), split.dueToday.map { it.id })
        assertEquals(listOf("later", "someday-goal"), split.later.map { it.id })
    }

    @Test
    fun `later tasks are capped and completed ones never show`() {
        val many = (1..6).map { task("t$it", null, kind = "goal") } + task("done", null, status = "completed")
        val split = todayTasks(many, today, kolkata, laterLimit = 3)
        assertEquals(3, split.later.size)
        assertTrue(split.later.none { it.id == "done" })
        assertTrue(todayTasks(listOf(task("done", null, "completed")), today, kolkata).isEmpty)
    }

    @Test
    fun `due dates are read in the user's day`() {
        // 20:00 UTC on the 18th is already the 19th in India.
        assertEquals(today, dueDate("2026-12-18T20:00:00+00:00", kolkata))
        assertEquals(today, dueDate("2026-12-18T20:00:00", kolkata)) // bare timestamps are UTC
        assertEquals(today, dueDate("2026-12-19", kolkata))
        assertNull(dueDate("next week", kolkata))
        assertNull(dueDate(null, kolkata))
    }

    @Test
    fun `an unreadable due date still lists the task`() {
        val split = todayTasks(listOf(task("odd", "someday")), today, kolkata)
        assertEquals(listOf("odd"), split.dueToday.map { it.id })
    }

    @Test
    fun `missed, dropped and deleted-looking tasks never show as open`() {
        val split = todayTasks(
            listOf(
                task("failed", "2026-12-18", status = "failed"),
                task("dropped", null, status = "archived"),
                task("busy", "2026-12-19", status = "in_progress")
            ),
            today, kolkata
        )
        assertEquals(listOf("busy"), split.dueToday.map { it.id })
        assertTrue(split.overdue.isEmpty() && split.later.isEmpty())
    }

    @Test
    fun `habits are listed on their own until ticked today`() {
        val split = todayTasks(
            listOf(
                task("gym", null, kind = "habit"),
                task("read", null, kind = "habit", doneToday = true),
                task("milk", null)
            ),
            today, kolkata
        )
        assertEquals(listOf("gym"), split.habits.map { it.id })
        assertEquals(listOf("milk"), split.dueToday.map { it.id })
        assertTrue(split.later.none { it.kind == "habit" })
        assertTrue(todayTasks(listOf(task("read", null, kind = "habit", doneToday = true)), today, kolkata).isEmpty)
    }

    @Test
    fun `the tab bar has the four agreed places`() {
        assertEquals(
            listOf("chat", "today", "memories", "settings"),
            RaghviTab.entries.map { it.destination }
        )
    }
}
