package com.raghvi.assistant.actions

import android.provider.AlarmClock
import com.raghvi.assistant.actions.ClockActions.ClockResult
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlinx.serialization.json.add
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.DayOfWeek
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.ZonedDateTime

class ClockActionsTest {

    // Wednesday 17 Dec 2026, 23:50
    private val now = LocalDateTime.of(2026, 12, 17, 23, 50)
    private val zone = ZoneId.of("Asia/Kolkata")
    private val zNow = ZonedDateTime.of(now, zone)

    private fun build(type: String, params: JsonObject, sdk: Int = 34) =
        ClockActions.buildRequest(type, params, now, sdk)

    @Test
    fun alarmCarriesTimeLabelDaysAndSkipsUi() {
        val req = build("set_alarm", buildJsonObject {
            put("hour", 6); put("minute", 30); put("label", "Gym")
            putJsonArray("days") { add(2); add(3); add(4); add(5); add(6) }
        }).getOrThrow()
        assertEquals(AlarmClock.ACTION_SET_ALARM, req.action)
        assertEquals(6, req.extras[AlarmClock.EXTRA_HOUR])
        assertEquals(30, req.extras[AlarmClock.EXTRA_MINUTES])
        assertEquals("Gym", req.extras[AlarmClock.EXTRA_MESSAGE])
        assertEquals(arrayListOf(2, 3, 4, 5, 6), req.extras[AlarmClock.EXTRA_DAYS])
        assertEquals(true, req.extras[AlarmClock.EXTRA_SKIP_UI])
        assertEquals("Alarm 6:30 AM, weekdays · Gym", req.summary)
    }

    @Test
    fun oneOffAlarmHasNoDaysOrLabelExtras() {
        val req = build("set_alarm", buildJsonObject { put("hour", 19); put("minute", 0) }).getOrThrow()
        assertFalse(req.extras.containsKey(AlarmClock.EXTRA_DAYS))
        assertFalse(req.extras.containsKey(AlarmClock.EXTRA_MESSAGE))
        assertEquals("Alarm 7:00 PM", req.summary)
    }

    @Test
    fun relativeAlarmIsResolvedOnThePhoneAcrossMidnight() {
        val req = build("set_alarm", buildJsonObject { put("in_minutes", 20) }).getOrThrow()
        assertEquals(0, req.extras[AlarmClock.EXTRA_HOUR])
        assertEquals(10, req.extras[AlarmClock.EXTRA_MINUTES])
    }

    @Test
    fun invalidAlarmIsRejectedNotSent() {
        assertTrue(build("set_alarm", buildJsonObject { put("hour", 25); put("minute", 0) }).isFailure)
        assertTrue(build("set_alarm", buildJsonObject { put("minute", 0) }).isFailure)
        assertTrue(build("set_alarm", buildJsonObject {
            put("hour", 6); put("minute", 0); putJsonArray("days") { add(9) }
        }).isFailure)
        assertTrue(build("open_app", buildJsonObject {}).isFailure)
    }

    @Test
    fun timerUsesLengthInSecondsWithinClockLimit() {
        val req = build("set_timer", buildJsonObject { put("seconds", 5400); put("label", "pasta") }).getOrThrow()
        assertEquals(AlarmClock.ACTION_SET_TIMER, req.action)
        assertEquals(5400, req.extras[AlarmClock.EXTRA_LENGTH])
        assertEquals("Timer 1 h 30 min · pasta", req.summary)
        assertTrue(build("set_timer", buildJsonObject { put("seconds", 0) }).isFailure)
        assertTrue(build("set_timer", buildJsonObject { put("seconds", 86_401) }).isFailure)
    }

    @Test
    fun dismissAlarmSearchesByTime() {
        val req = build("dismiss_alarm", buildJsonObject { put("hour", 6); put("minute", 30) }).getOrThrow()
        assertEquals(AlarmClock.ACTION_DISMISS_ALARM, req.action)
        assertEquals(AlarmClock.ALARM_SEARCH_MODE_TIME, req.extras[AlarmClock.EXTRA_ALARM_SEARCH_MODE])
        assertEquals(6, req.extras[AlarmClock.EXTRA_HOUR])
    }

    @Test
    fun dismissTimerFallsBackToTimerListBeforeAndroid9() {
        assertEquals(AlarmClock.ACTION_DISMISS_TIMER, build("dismiss_timer", JsonObject(emptyMap()), sdk = 28).getOrThrow().action)
        assertEquals(AlarmClock.ACTION_SHOW_TIMERS, build("dismiss_timer", JsonObject(emptyMap()), sdk = 27).getOrThrow().action)
    }

    @Test
    fun calendarDayNumbering() {
        assertEquals(1, ClockActions.calendarDay(DayOfWeek.SUNDAY))
        assertEquals(2, ClockActions.calendarDay(DayOfWeek.MONDAY))
        assertEquals(7, ClockActions.calendarDay(DayOfWeek.SATURDAY))
    }

    @Test
    fun nextOccurrenceRollsToTomorrowAndRespectsRepeatDays() {
        // 6:30 has passed today (23:50 Wed) -> Thu 6:30
        assertEquals(ZonedDateTime.of(2026, 12, 18, 6, 30, 0, 0, zone), ClockActions.nextOccurrence(6, 30, emptyList(), zNow))
        // 23:55 is still ahead today
        assertEquals(ZonedDateTime.of(2026, 12, 17, 23, 55, 0, 0, zone), ClockActions.nextOccurrence(23, 55, emptyList(), zNow))
        // Weekends only -> Sat 19 Dec
        assertEquals(ZonedDateTime.of(2026, 12, 19, 7, 0, 0, 0, zone), ClockActions.nextOccurrence(7, 0, listOf(1, 7), zNow))
    }

    @Test
    fun alarmIsVerifiedOnlyWhenAndroidReportsIt() {
        val expected = ZonedDateTime.of(2026, 12, 18, 6, 30, 0, 0, zone)
        val millis = expected.toInstant().toEpochMilli()
        assertTrue(ClockActions.judgeAlarm(millis, expected, "Alarm 6:30 AM") is ClockResult.Verified)

        val earlier = ClockActions.judgeAlarm(millis - 3_600_000, expected, "Alarm 6:30 AM")
        assertTrue(earlier is ClockResult.SentToClock)
        assertTrue(earlier.message.contains("Another alarm rings first"))

        val none = ClockActions.judgeAlarm(null, expected, "Alarm 6:30 AM")
        assertTrue(none is ClockResult.SentToClock)
        assertTrue(none.message.contains("couldn't confirm"))
        assertFalse(none.message.contains("confirmed in"))
    }

    @Test
    fun handlesOnlyClockActions() {
        assertTrue(ClockActions.handles("set_alarm"))
        assertTrue(ClockActions.handles("dismiss_timer"))
        assertFalse(ClockActions.handles("send_whatsapp_message"))
        assertFalse(ClockActions.handles(null))
    }

    @Test
    fun formatting() {
        assertEquals("12:00 AM", ClockActions.formatTime(0, 0))
        assertEquals("12:05 PM", ClockActions.formatTime(12, 5))
        assertEquals("45 s", ClockActions.formatDuration(45))
        assertEquals("every day", ClockActions.describeDays(listOf(7, 1, 2, 3, 4, 5, 6)))
        assertEquals("Mon, Fri", ClockActions.describeDays(listOf(6, 2)))
    }
}
