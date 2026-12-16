package com.raghvi.assistant.ui

import com.raghvi.assistant.network.ActionProposalResponse
import com.raghvi.assistant.ui.chat.MeetingCardState
import com.raghvi.assistant.ui.chat.initialMeetingCardState
import com.raghvi.assistant.ui.chat.meetingResultState
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class MeetingConfirmationTest {

    private fun params(json: String): JsonObject = Json.parseToJsonElement(json).jsonObject

    private fun response(status: String, parameters: String, outcome: String? = null) =
        ActionProposalResponse(
            id = "p1",
            user_id = "u1",
            action_type = "schedule_meeting",
            parameters = params(parameters),
            status = status,
            expires_at = "2026-12-16T10:00:00",
            created_at = "2026-12-16T09:00:00",
            outcome = outcome
        )

    @Test
    fun `new proposal waits for confirmation`() {
        val state = initialMeetingCardState("awaiting_confirmation", params("""{"title":"Sync"}"""))
        assertEquals(MeetingCardState.AwaitingConfirmation, state)
    }

    @Test
    fun `old proposal with a locally made link never offers it`() {
        // Proposals from before the fix carried a random meet.google.com link.
        val state = initialMeetingCardState(
            "awaiting_confirmation",
            params("""{"meet_link":"https://meet.google.com/abc-defg-hij"}""")
        )
        assertEquals(MeetingCardState.AwaitingConfirmation, state)

        val executedWithoutCalendar = initialMeetingCardState(
            "executed",
            params("""{"meet_link":"https://meet.google.com/abc-defg-hij","calendar_created":false}""")
        ) as MeetingCardState.Finished
        assertNull(executedWithoutCalendar.meetLink)
    }

    @Test
    fun `success shows the backend outcome and Google's link`() {
        val state = meetingResultState(
            response(
                status = "executed",
                parameters = """{"calendar_created":true,
                    "meet_link":"https://meet.google.com/real-link",
                    "event_link":"https://calendar.google.com/event?eid=1"}""",
                outcome = "Invitations sent to rahul@example.com."
            )
        )
        assertTrue(state.succeeded)
        assertEquals("Invitations sent to rahul@example.com.", state.message)
        assertEquals("https://meet.google.com/real-link", state.meetLink)
        assertEquals("https://calendar.google.com/event?eid=1", state.eventLink)
    }

    @Test
    fun `failure is reported as failure with no links`() {
        val state = meetingResultState(
            response(
                status = "failed",
                parameters = """{"calendar_created":false,"meet_link":null,
                    "error":"No Google account with calendar access is connected"}"""
            )
        )
        assertFalse(state.succeeded)
        assertEquals(
            "Couldn't schedule: No Google account with calendar access is connected.",
            state.message
        )
        assertNull(state.meetLink)
        assertNull(state.eventLink)
    }

    @Test
    fun `json null link is treated as absent, not as the text null`() {
        val state = meetingResultState(
            response(status = "executed", parameters = """{"calendar_created":true,"meet_link":null}""")
        )
        assertNull(state.meetLink)
    }
}
