package com.raghvi.assistant.actions

import android.app.AlarmManager
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.os.Build
import android.provider.AlarmClock
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import kotlinx.coroutines.delay
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.int
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonPrimitive
import java.time.DayOfWeek
import java.time.LocalDateTime
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale

/**
 * Alarms and timers through the phone's own Clock app (android.provider.AlarmClock).
 *
 * Why the Clock app and not our own AlarmManager alarms: the Clock app already survives
 * reboots, timezone changes, Doze and app kills, shows the alarm UI users expect, and
 * needs no exact-alarm permission. The backend only says *what* to set; nothing is stored
 * server-side, so a backend record is never mistaken for a real alarm.
 *
 * Results are reported honestly: an alarm counts as [ClockResult.Verified] only when
 * Android's next scheduled alarm matches it. Otherwise it was [ClockResult.SentToClock]
 * (accepted, not confirmed) or it [ClockResult.Failed].
 */
object ClockActions {

    private const val TAG = "ClockActions"
    private const val CHANNEL_ID = "raghvi_device_actions"

    val ACTION_TYPES = setOf("set_alarm", "set_timer", "show_alarms", "dismiss_alarm", "dismiss_timer")

    fun handles(actionType: String?): Boolean = actionType in ACTION_TYPES

    /** A Clock-app request, independent of android.content.Intent so it can be unit-tested. */
    data class ClockRequest(
        val action: String,
        val extras: Map<String, Any> = emptyMap(),
        /** For set_alarm: the wall-clock time and repeat days, used to verify the result. */
        val alarmHour: Int? = null,
        val alarmMinute: Int? = null,
        val alarmDays: List<Int> = emptyList(),
        val summary: String
    )

    sealed class ClockResult {
        abstract val message: String

        data object Running : ClockResult() {
            override val message = "Setting it on your phone…"
        }

        data class Verified(override val message: String) : ClockResult()
        data class SentToClock(override val message: String) : ClockResult()
        data class Failed(override val message: String) : ClockResult()
    }

    // --- request building (pure) -------------------------------------------------------

    fun buildRequest(
        actionType: String,
        params: JsonObject,
        now: LocalDateTime,
        sdkInt: Int = Build.VERSION.SDK_INT
    ): Result<ClockRequest> = runCatching {
        when (actionType) {
            "set_alarm" -> buildAlarm(params, now)
            "set_timer" -> buildTimer(params)
            "show_alarms" -> ClockRequest(AlarmClock.ACTION_SHOW_ALARMS, summary = "Opened your alarms")
            "dismiss_alarm" -> {
                val hour = params.requireInt("hour", 0..23)
                val minute = params.requireInt("minute", 0..59)
                ClockRequest(
                    AlarmClock.ACTION_DISMISS_ALARM,
                    mapOf(
                        AlarmClock.EXTRA_ALARM_SEARCH_MODE to AlarmClock.ALARM_SEARCH_MODE_TIME,
                        AlarmClock.EXTRA_HOUR to hour,
                        AlarmClock.EXTRA_MINUTES to minute
                    ),
                    summary = "Turn off the ${formatTime(hour, minute)} alarm"
                )
            }
            "dismiss_timer" ->
                if (sdkInt >= Build.VERSION_CODES.P) {
                    ClockRequest(AlarmClock.ACTION_DISMISS_TIMER, summary = "Stop the running timer")
                } else {
                    // No dismiss-timer intent before Android 9: open the timers screen instead.
                    ClockRequest(AlarmClock.ACTION_SHOW_TIMERS, summary = "Opened your timers")
                }
            else -> throw IllegalArgumentException("Not a clock action: $actionType")
        }
    }

    private fun buildAlarm(params: JsonObject, now: LocalDateTime): ClockRequest {
        val label = params["label"]?.jsonPrimitive?.content?.takeIf { it.isNotBlank() }
        val (hour, minute) = params["in_minutes"]?.jsonPrimitive?.intOrNull?.let { inMinutes ->
            require(inMinutes in 1..(24 * 60)) { "Alarm must be within 24 hours" }
            // Resolved on the phone, in the phone's own timezone.
            val at = now.plusMinutes(inMinutes.toLong())
            at.hour to at.minute
        } ?: (params.requireInt("hour", 0..23) to params.requireInt("minute", 0..59))

        val days = params["days"]?.jsonArray?.map { it.jsonPrimitive.int }.orEmpty()
        require(days.all { it in 1..7 }) { "Repeat days must be Calendar.SUNDAY..SATURDAY" }

        val extras = buildMap<String, Any> {
            put(AlarmClock.EXTRA_HOUR, hour)
            put(AlarmClock.EXTRA_MINUTES, minute)
            put(AlarmClock.EXTRA_SKIP_UI, true)
            if (label != null) put(AlarmClock.EXTRA_MESSAGE, label)
            if (days.isNotEmpty()) put(AlarmClock.EXTRA_DAYS, ArrayList(days))
        }
        val summary = buildString {
            append("Alarm ").append(formatTime(hour, minute))
            if (days.isNotEmpty()) append(", ").append(describeDays(days))
            if (label != null) append(" · ").append(label)
        }
        return ClockRequest(AlarmClock.ACTION_SET_ALARM, extras, hour, minute, days, summary)
    }

    private fun buildTimer(params: JsonObject): ClockRequest {
        val seconds = params.requireInt("seconds", 1..86_400)
        val label = params["label"]?.jsonPrimitive?.content?.takeIf { it.isNotBlank() }
        val extras = buildMap<String, Any> {
            put(AlarmClock.EXTRA_LENGTH, seconds)
            put(AlarmClock.EXTRA_SKIP_UI, true)
            if (label != null) put(AlarmClock.EXTRA_MESSAGE, label)
        }
        val summary = "Timer " + formatDuration(seconds) + (label?.let { " · $it" } ?: "")
        return ClockRequest(AlarmClock.ACTION_SET_TIMER, extras, summary = summary)
    }

    private fun JsonObject.requireInt(key: String, range: IntRange): Int {
        val value = this[key]?.jsonPrimitive?.intOrNull
            ?: throw IllegalArgumentException("Missing '$key'")
        require(value in range) { "'$key' out of range: $value" }
        return value
    }

    // --- verification (pure) -----------------------------------------------------------

    /** When an alarm at hour:minute (repeating on [days], Calendar numbers) next rings. */
    fun nextOccurrence(hour: Int, minute: Int, days: List<Int>, now: ZonedDateTime): ZonedDateTime {
        var candidate = now.withHour(hour).withMinute(minute).withSecond(0).withNano(0)
        if (!candidate.isAfter(now)) candidate = candidate.plusDays(1)
        if (days.isEmpty()) return candidate
        repeat(7) {
            if (calendarDay(candidate.dayOfWeek) in days) return candidate
            candidate = candidate.plusDays(1)
        }
        return candidate
    }

    /** java.util.Calendar numbering: SUNDAY = 1 … SATURDAY = 7. */
    fun calendarDay(day: DayOfWeek): Int = day.value % 7 + 1

    /** Compare Android's next alarm with the one we asked for. */
    fun judgeAlarm(nextAlarmMillis: Long?, expected: ZonedDateTime, summary: String): ClockResult {
        val expectedMillis = expected.toInstant().toEpochMilli()
        return when {
            nextAlarmMillis != null && kotlin.math.abs(nextAlarmMillis - expectedMillis) < 60_000 ->
                ClockResult.Verified("$summary — confirmed in your Clock app")
            nextAlarmMillis != null && nextAlarmMillis < expectedMillis ->
                ClockResult.SentToClock(
                    "$summary — sent to your Clock app. Another alarm rings first, so I can't confirm it yet; check Clock."
                )
            else ->
                ClockResult.SentToClock("$summary — sent to your Clock app, but I couldn't confirm it. Please check Clock.")
        }
    }

    // --- execution ---------------------------------------------------------------------

    fun toIntent(request: ClockRequest): Intent = Intent(request.action).apply {
        request.extras.forEach { (key, value) ->
            when (value) {
                is Int -> putExtra(key, value)
                is Boolean -> putExtra(key, value)
                is String -> putExtra(key, value)
                is ArrayList<*> -> @Suppress("UNCHECKED_CAST") putIntegerArrayListExtra(key, value as ArrayList<Int>)
                else -> error("Unsupported extra type for $key")
            }
        }
        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    }

    /**
     * Run a clock action while the app is in the foreground and report what really happened.
     * Must not be used from the background: Android blocks background activity starts
     * silently — use [notifyToRun] there.
     */
    suspend fun run(context: Context, actionType: String, params: JsonObject): ClockResult {
        val request = buildRequest(actionType, params, LocalDateTime.now()).getOrElse {
            Log.w(TAG, "Invalid clock action $actionType: ${it.message}")
            return ClockResult.Failed("Couldn't set that up: ${it.message}")
        }
        val intent = toIntent(request)
        if (intent.resolveActivity(context.packageManager) == null) {
            return ClockResult.Failed("No Clock app on this phone can do that.")
        }
        try {
            context.startActivity(intent)
        } catch (e: ActivityNotFoundException) {
            return ClockResult.Failed("No Clock app on this phone can do that.")
        } catch (e: SecurityException) {
            Log.w(TAG, "Clock app refused $actionType", e)
            return ClockResult.Failed("The Clock app refused the request.")
        }

        if (request.action != AlarmClock.ACTION_SET_ALARM) {
            // Android exposes no read-back for timers or dismissals: report what we know.
            return ClockResult.SentToClock("${request.summary} — sent to your Clock app.")
        }

        val expected = nextOccurrence(
            request.alarmHour!!, request.alarmMinute!!, request.alarmDays, ZonedDateTime.now()
        )
        val alarmManager = context.getSystemService(AlarmManager::class.java)
        var verdict = judgeAlarm(null, expected, request.summary)
        // The Clock app schedules asynchronously; give it a few seconds to register.
        repeat(6) {
            delay(500)
            val next = alarmManager?.nextAlarmClock?.triggerTime
            verdict = judgeAlarm(next, expected, request.summary)
            if (verdict is ClockResult.Verified) return verdict
        }
        return verdict
    }

    /**
     * Background path (wake word with the app closed): Android won't let a background
     * service open the Clock app, so post a notification the user taps to run it.
     * Returns false when notifications are blocked, so the caller can say so.
     */
    fun notifyToRun(context: Context, actionType: String, params: JsonObject): Boolean {
        val request = buildRequest(actionType, params, LocalDateTime.now()).getOrElse {
            Log.w(TAG, "Invalid clock action $actionType: ${it.message}")
            return false
        }
        val manager = NotificationManagerCompat.from(context)
        if (!manager.areNotificationsEnabled()) return false

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            context.getSystemService(NotificationManager::class.java)?.createNotificationChannel(
                NotificationChannel(CHANNEL_ID, "Alarms & timers from Raghvi", NotificationManager.IMPORTANCE_HIGH)
            )
        }
        val pending = PendingIntent.getActivity(
            context,
            request.summary.hashCode(),
            toIntent(request),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val notification = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
            .setContentTitle("Tap to confirm")
            .setContentText(request.summary)
            .setContentIntent(pending)
            .setAutoCancel(true)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .build()
        return try {
            manager.notify(request.summary.hashCode(), notification)
            true
        } catch (e: SecurityException) {
            Log.w(TAG, "Notification permission missing", e)
            false
        }
    }

    // --- formatting --------------------------------------------------------------------

    fun formatTime(hour: Int, minute: Int): String =
        LocalDateTime.of(2000, 1, 1, hour, minute)
            .format(DateTimeFormatter.ofPattern("h:mm a", Locale.ENGLISH))

    fun formatDuration(seconds: Int): String {
        val h = seconds / 3600
        val m = (seconds % 3600) / 60
        val s = seconds % 60
        return listOfNotNull(
            h.takeIf { it > 0 }?.let { "$it h" },
            m.takeIf { it > 0 }?.let { "$it min" },
            s.takeIf { it > 0 }?.let { "$it s" }
        ).joinToString(" ")
    }

    private val dayNames = mapOf(1 to "Sun", 2 to "Mon", 3 to "Tue", 4 to "Wed", 5 to "Thu", 6 to "Fri", 7 to "Sat")

    fun describeDays(days: List<Int>): String = when (days.sorted()) {
        listOf(1, 2, 3, 4, 5, 6, 7) -> "every day"
        listOf(2, 3, 4, 5, 6) -> "weekdays"
        listOf(1, 7) -> "weekends"
        else -> days.sorted().joinToString(", ") { dayNames.getValue(it) }
    }
}
