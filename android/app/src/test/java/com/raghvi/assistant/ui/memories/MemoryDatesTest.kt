package com.raghvi.assistant.ui.memories

import java.time.LocalDate
import java.time.ZoneId
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class MemoryDatesTest {
    private val zone = ZoneId.of("Asia/Kolkata")
    private val today = LocalDate.of(2026, 12, 22)

    @Test
    fun `saved dates read like a person would say them`() {
        assertEquals("Today", savedOn("2026-12-22T05:00:00", zone, today))
        // 20:00 UTC on the 20th is already the 21st in India.
        assertEquals("Yesterday", savedOn("2026-12-20T20:00:00", zone, today))
        assertEquals("20 Dec", savedOn("2026-12-20T05:00:00+00:00", zone, today))
        assertEquals("3 Mar 2025", savedOn("2025-03-03T05:00:00", zone, today))
        assertNull(savedOn("not a date", zone, today))
    }
}
