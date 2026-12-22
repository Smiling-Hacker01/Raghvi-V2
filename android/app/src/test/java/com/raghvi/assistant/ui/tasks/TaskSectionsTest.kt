package com.raghvi.assistant.ui.tasks

import com.raghvi.assistant.network.TaskItem
import java.time.LocalDate
import java.time.ZoneId
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TaskSectionsTest {
    private val zone = ZoneId.of("Asia/Kolkata")
    private val today = LocalDate.of(2026, 12, 22)

    private fun task(
        id: String,
        kind: String = "task",
        status: String = "pending",
        due: String? = null,
        doneToday: Boolean = false,
        remind: String? = null
    ) = TaskItem(
        id = id,
        title = id,
        status = status,
        created_at = "2026-12-01T00:00:00",
        updated_at = "2026-12-01T00:00:00",
        due_date = due,
        kind = kind,
        done_today = doneToday,
        remind_time = remind
    )

    // 9 AM IST on a day is 03:30 UTC, as the server stores it.
    private fun at9(day: Int) = "2026-12-${day.toString().padStart(2, '0')}T03:30:00"

    @Test
    fun `due day is read in the phone's timezone`() {
        // 20:00 UTC on the 22nd is already the 23rd in India.
        assertEquals(LocalDate.of(2026, 12, 23), TaskSections.dueDay(task("a", due = "2026-12-22T20:00:00"), zone))
        assertNull(TaskSections.dueDay(task("b", due = "garbage"), zone))
        // An offset is honoured, not dropped: 23:30 IST on the 22nd stays the 22nd.
        assertEquals(LocalDate.of(2026, 12, 22), TaskSections.dueDay(task("c", due = "2026-12-22T23:30:00+05:30"), zone))
        assertEquals(LocalDate.of(2026, 12, 23), TaskSections.dueDay(task("d", due = "2026-12-22T20:00:00Z"), zone))
    }

    @Test
    fun `sections split one-off tasks, habits, goals and history`() {
        val tasks = listOf(
            task("today", due = at9(22)),
            task("late", due = at9(20)),
            task("later", due = at9(25)),
            task("gym", kind = "habit", doneToday = true),
            task("padhai", kind = "habit"),
            task("python", kind = "goal", due = at9(30)),
            task("done", status = "completed", due = at9(21)),
            task("missed", status = "failed", due = at9(21))
        )
        fun ids(section: TaskSection) = TaskSections.of(tasks, section, today, zone).map { it.id }

        assertEquals(listOf("late", "today"), ids(TaskSection.TODAY))
        assertEquals(listOf("padhai", "gym"), ids(TaskSection.HABITS)) // not done yet first
        assertEquals(listOf("later", "python"), ids(TaskSection.GOALS))
        assertEquals(setOf("done", "missed"), ids(TaskSection.HISTORY).toSet())
        assertEquals(2, TaskSections.counts(tasks, today, zone)[TaskSection.TODAY])
    }

    @Test
    fun `deadline labels say how much time is left`() {
        fun label(t: TaskItem) = TaskSections.deadlineLabel(t, today, zone)
        assertEquals("Today", label(task("a", due = at9(22))))
        assertEquals("Tomorrow", label(task("a", due = at9(23))))
        assertEquals("8 days left", label(task("a", kind = "goal", due = at9(30))))
        assertEquals("Overdue 2 days", label(task("a", kind = "goal", due = at9(20))))
        assertEquals("Not done · 21 Dec", label(task("a", status = "failed", due = at9(21))))
        assertEquals("Dropped", label(task("a", status = "archived", due = at9(21))))
        assertEquals("Dropped", label(task("a", kind = "habit", status = "archived")))
        val done = task("a", status = "completed", due = at9(25)).copy(completed_at = "2026-12-21T20:00:00")
        assertEquals("Done · 22 Dec", label(done)) // the day it was done, in the user's time
        assertEquals("Done", label(task("a", status = "completed")))
        assertEquals("Every day at 6:30 AM", label(task("a", kind = "habit", remind = "06:30")))
        assertEquals("Every day", label(task("a", kind = "habit")))
    }

    @Test
    fun `late means open and past its day`() {
        assertTrue(TaskSections.isLate(task("a", due = at9(21)), today, zone))
        assertEquals(false, TaskSections.isLate(task("a", status = "failed", due = at9(21)), today, zone))
        assertEquals(false, TaskSections.isLate(task("a", kind = "habit"), today, zone))
    }

    @Test
    fun `clock reads 24-hour times in 12-hour form`() {
        assertEquals("6 PM", TaskSections.clock("18:00"))
        assertEquals("12:05 AM", TaskSections.clock("00:05"))
    }
    @Test
    fun `a new task opens the tab it shows up in`() {
        val today = LocalDate.of(2026, 12, 22)
        assertEquals(TaskSection.HABITS, TaskSections.sectionFor("habit", null, today))
        assertEquals(TaskSection.GOALS, TaskSections.sectionFor("goal", null, today))
        assertEquals(TaskSection.TODAY, TaskSections.sectionFor("task", null, today))
        assertEquals(TaskSection.TODAY, TaskSections.sectionFor("task", today, today))
        assertEquals(TaskSection.GOALS, TaskSections.sectionFor("task", today.plusDays(2), today))
    }

    @Test
    fun `a picked day reads like a person would say it`() {
        val today = LocalDate.of(2026, 12, 22)
        assertEquals("Today", TaskSections.dayLabel(today, today))
        assertEquals("Tomorrow", TaskSections.dayLabel(today.plusDays(1), today))
        assertEquals("Thu, 24 Dec", TaskSections.dayLabel(today.plusDays(2), today))
        assertEquals("Fri, 15 Jan 2027", TaskSections.dayLabel(LocalDate.of(2027, 1, 15), today))
    }
}
