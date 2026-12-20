package com.raghvi.assistant.actions

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ActionDispatcherTest {
    private fun params(vararg pairs: Pair<String, String>) =
        JsonObject(pairs.associate { (k, v) -> k to JsonPrimitive(v) })

    @Test
    fun `each action says what tapping it will do`() {
        assertEquals(
            "Email to rahul@example.com",
            ActionDispatcher.summaryFor("draft_email", params("recipient" to "rahul@example.com")).getOrThrow()
        )
        assertEquals("Draft an email", ActionDispatcher.summaryFor("send_email", params()).getOrThrow())
        assertEquals(
            "Add \"Design review\" to your calendar",
            ActionDispatcher.summaryFor("schedule_meeting", params("title" to "Design review")).getOrThrow()
        )
        assertEquals(
            "Add \"Meeting\" to your calendar",
            ActionDispatcher.summaryFor("create_calendar_event", params("title" to " ")).getOrThrow()
        )
        assertEquals(
            "Directions to Connaught Place",
            ActionDispatcher.summaryFor("open_maps", params("address" to "Connaught Place")).getOrThrow()
        )
        assertEquals(
            "Open com.whatsapp",
            ActionDispatcher.summaryFor("open_app", params("package_name" to "com.whatsapp")).getOrThrow()
        )
    }

    @Test
    fun `incomplete or unknown actions are refused, not run blind`() {
        assertTrue(ActionDispatcher.summaryFor("open_maps", params()).isFailure)
        assertTrue(ActionDispatcher.summaryFor("open_app", params("package_name" to "")).isFailure)
        assertTrue(ActionDispatcher.summaryFor("run_shell", params("cmd" to "rm -rf /")).isFailure)
    }
}
