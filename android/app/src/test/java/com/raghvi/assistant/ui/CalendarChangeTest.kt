package com.raghvi.assistant.ui

import com.raghvi.assistant.network.ActionProposalResponse
import com.raghvi.assistant.ui.chat.CalendarChange
import com.raghvi.assistant.ui.chat.MeetingCardState
import com.raghvi.assistant.ui.chat.TimezoneSync
import com.raghvi.assistant.ui.chat.meetingResultState
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CalendarChangeTest {

    private fun params(json: String): JsonObject = Json.parseToJsonElement(json).jsonObject

    private fun response(type: String, status: String, parameters: String, outcome: String?) =
        ActionProposalResponse(
            id = "p1",
            user_id = "u1",
            action_type = type,
            parameters = params(parameters),
            status = status,
            expires_at = "2026-12-20T10:00:00",
            created_at = "2026-12-20T09:00:00",
            outcome = outcome
        )

    @Test
    fun `handles only calendar changes`() {
        assertTrue(CalendarChange.handles("reschedule_meeting"))
        assertTrue(CalendarChange.handles("cancel_meeting"))
        assertTrue(CalendarChange.handles("update_meeting_attendees"))
        assertFalse(CalendarChange.handles("schedule_meeting"))
        assertFalse(CalendarChange.handles(null))
    }

    @Test
    fun `move card shows the old and new time`() {
        val s = CalendarChange.summarize(
            "reschedule_meeting",
            params("""{"title":"Design Review","when":"Mon 3 PM","new_when":"Mon 5 PM"}""")
        )
        assertEquals("Design Review", s.title)
        assertEquals(listOf("From: Mon 3 PM", "To: Mon 5 PM"), s.lines)
        assertFalse(s.destructive)
    }

    @Test
    fun `cancel card is marked destructive`() {
        val s = CalendarChange.summarize("cancel_meeting", params("""{"title":"Sync","when":"Tue"}"""))
        assertTrue(s.destructive)
        assertEquals("Cancel this event", s.confirmLabel)
    }

    @Test
    fun `people card lists who is invited and removed`() {
        val s = CalendarChange.summarize(
            "update_meeting_attendees",
            params("""{"title":"Sync","add":["a@x.com"],"remove":["b@x.com"]}""")
        )
        assertEquals(listOf("Invite: a@x.com", "Remove: b@x.com"), s.lines)
    }

    @Test
    fun `result shows the backend's outcome, failure included`() {
        val done = meetingResultState(
            response("cancel_meeting", "executed", """{}""", "'Sync' is cancelled.")
        )
        assertTrue(done.succeeded)
        assertEquals("'Sync' is cancelled.", done.message)
        assertNull(done.meetLink)

        val failed = meetingResultState(
            response("reschedule_meeting", "failed", """{"error":"access refused"}""", null)
        )
        assertFalse(failed.succeeded)
        assertEquals("Couldn't change it: access refused.", failed.message)
    }

    @Test
    fun `a card reloaded from history keeps its real state`() {
        assertEquals(
            MeetingCardState.AwaitingConfirmation,
            CalendarChange.initialState("awaiting_confirmation", params("{}"))
        )
        val failed = CalendarChange.initialState("failed", params("""{"error":"gone"}"""))
            as MeetingCardState.Finished
        assertFalse(failed.succeeded)
        val expired = CalendarChange.initialState("expired", params("{}")) as MeetingCardState.Finished
        assertFalse(expired.succeeded)
    }

    @Test
    fun `timezone is sent only when the backend's copy differs`() {
        assertEquals("Asia/Kolkata", TimezoneSync.zoneToSend(params("{}"), "Asia/Kolkata"))
        assertNull(TimezoneSync.zoneToSend(params("""{"timezone":"Asia/Kolkata"}"""), "Asia/Kolkata"))
        assertEquals(
            "Europe/Berlin",
            TimezoneSync.zoneToSend(params("""{"timezone":"Asia/Kolkata"}"""), "Europe/Berlin")
        )
        assertNull(TimezoneSync.zoneToSend(params("{}"), ""))
    }
}
