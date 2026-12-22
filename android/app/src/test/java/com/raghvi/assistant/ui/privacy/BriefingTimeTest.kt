package com.raghvi.assistant.ui.privacy

import org.junit.Assert.assertEquals
import org.junit.Test

class BriefingTimeTest {

    @Test
    fun `reads the server's HH-MM time`() {
        assertEquals(7 to 30, BriefingTime.parse("07:30"))
        assertEquals(23 to 59, BriefingTime.parse("23:59"))
    }

    @Test
    fun `falls back to 8 AM when the time is missing or malformed`() {
        assertEquals(8 to 0, BriefingTime.parse(null))
        assertEquals(8 to 0, BriefingTime.parse("8am"))
        assertEquals(8 to 0, BriefingTime.parse("24:00"))
    }

    @Test
    fun `writes the time the server accepts`() {
        assertEquals("07:05", BriefingTime.format(7, 5))
        assertEquals("00:00", BriefingTime.format(0, 0))
    }

    @Test
    fun `shows the time in 12-hour form`() {
        assertEquals("7:30 AM", BriefingTime.label("07:30"))
        assertEquals("12:00 AM", BriefingTime.label("00:00"))
        assertEquals("12:15 PM", BriefingTime.label("12:15"))
        assertEquals("9:00 PM", BriefingTime.label("21:00"))
        assertEquals("8:00 AM", BriefingTime.label("bad"))
    }
}
