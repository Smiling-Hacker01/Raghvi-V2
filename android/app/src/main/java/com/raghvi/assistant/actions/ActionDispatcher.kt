package com.raghvi.assistant.actions

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.CalendarContract
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonPrimitive

/** An action turned into the explicit intent that carries it out, and a line describing it. */
data class PreparedAction(val intent: Intent, val summary: String)

/**
 * Turns a confirmed action into an explicit Android intent (never a shell command or an
 * arbitrary component) and runs it.
 *
 * In the foreground the intent opens directly. A background service may not open activities
 * on Android 10+, and the system drops such attempts silently, so [notifyToRun] posts a
 * notification the user taps instead.
 */
object ActionDispatcher {
    private const val TAG = "ActionDispatcher"
    private const val CHANNEL_ID = "raghvi_actions"

    /** Opens the action now. For use while Raghvi is on screen. */
    fun dispatchAction(
        context: Context,
        actionType: String,
        parameters: JsonObject
    ): Result<String> = prepare(context, actionType, parameters).mapCatching { action ->
        try {
            context.startActivity(action.intent)
        } catch (e: ActivityNotFoundException) {
            throw IllegalStateException(noAppMessage(actionType), e)
        }
        action.summary
    }

    /**
     * Posts a "tap to continue" notification for the action. Returns false when the action is
     * invalid or notifications are blocked, so the caller can tell the user.
     */
    fun notifyToRun(context: Context, actionType: String, parameters: JsonObject): Boolean {
        val action = prepare(context, actionType, parameters).getOrElse {
            Log.w(TAG, "Action $actionType not shown: ${it.message}")
            return false
        }
        val manager = NotificationManagerCompat.from(context)
        if (!manager.areNotificationsEnabled()) return false

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            context.getSystemService(NotificationManager::class.java)?.createNotificationChannel(
                NotificationChannel(CHANNEL_ID, "Actions from Raghvi", NotificationManager.IMPORTANCE_HIGH)
            )
        }
        val id = action.summary.hashCode()
        val pending = PendingIntent.getActivity(
            context,
            id,
            action.intent,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val notification = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_menu_send)
            .setContentTitle("Tap to continue")
            .setContentText(action.summary)
            .setContentIntent(pending)
            .setAutoCancel(true)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .build()
        return try {
            manager.notify(id, notification)
            true
        } catch (e: SecurityException) {
            Log.w(TAG, "Notification permission missing", e)
            false
        }
    }

    /** Builds the intent without starting anything. */
    fun prepare(context: Context, actionType: String, params: JsonObject): Result<PreparedAction> =
        summaryFor(actionType, params).mapCatching { summary ->
            val intent = when (actionType) {
                "draft_email", "send_email" -> emailIntent(params)
                "schedule_meeting", "create_calendar_event" -> meetingIntent(params)
                "open_maps" -> mapsIntent(params)
                else -> appIntent(context, params)
            }
            PreparedAction(intent, summary)
        }

    /**
     * Checks an action has what it needs and says in a few words what it will do. Pure Kotlin,
     * so the rules are unit-tested without a device.
     */
    fun summaryFor(actionType: String, params: JsonObject): Result<String> = runCatching {
        when (actionType) {
            "draft_email", "send_email" -> params.text("recipient")
                .let { if (it.isNotBlank()) "Email to $it" else "Draft an email" }
            "schedule_meeting", "create_calendar_event" ->
                "Add \"${params.text("title").ifBlank { "Meeting" }}\" to your calendar"
            "open_maps" -> params.text("destination", "address")
                .also { require(it.isNotBlank()) { "Destination address is required" } }
                .let { "Directions to $it" }
            "open_app" -> params.text("package_name", "app_name", "app")
                .also { require(it.isNotBlank()) { "Package or application name required" } }
                .let { "Open $it" }
            else -> throw IllegalArgumentException("Unsupported action type: $actionType")
        }
    }

    private fun JsonObject.text(vararg keys: String): String =
        keys.firstNotNullOfOrNull { key -> this[key]?.jsonPrimitive?.content?.takeIf { it.isNotBlank() } } ?: ""

    private fun emailIntent(params: JsonObject): Intent {
        val recipient = params.text("recipient")
        val subject = params.text("subject")
        val body = params.text("body")
        val intent = Intent(Intent.ACTION_SENDTO, Uri.parse("mailto:" + Uri.encode(recipient, "@.+,"))).apply {
            if (subject.isNotBlank()) putExtra(Intent.EXTRA_SUBJECT, subject)
            if (body.isNotBlank()) putExtra(Intent.EXTRA_TEXT, body)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        return intent
    }

    private fun mapsIntent(params: JsonObject): Intent {
        val destination = params.text("destination", "address")
        return Intent(Intent.ACTION_VIEW, Uri.parse("geo:0,0?q=" + Uri.encode(destination)))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    }

    private fun appIntent(context: Context, params: JsonObject): Intent {
        val name = params.text("package_name", "app_name", "app")
        val pm = context.packageManager
        // A package name opens directly; an app's name ("YouTube") is looked up among the
        // launcher apps, and only a single clear match is opened.
        val intent = pm.getLaunchIntentForPackage(name)
            ?: PhoneActions.matchApps(PhoneActions.launcherApps(context), name).singleOrNull()
                ?.let { pm.getLaunchIntentForPackage(it.packageName) }
            ?: throw IllegalStateException("Application '$name' is not installed")
        return intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    }

    private fun meetingIntent(params: JsonObject): Intent {
        val title = params.text("title").ifBlank { "Meeting" }
        val description = params.text("description")
        val meetLink = params.text("meet_link")
        val attendees = runCatching {
            params["attendees"]?.jsonArray?.joinToString(",") { it.jsonPrimitive.content }
        }.getOrNull().orEmpty()

        val fullDescription = when {
            meetLink.isBlank() -> description
            description.isBlank() -> "Google Meet: $meetLink"
            else -> "$description\n\nGoogle Meet: $meetLink"
        }
        return Intent(Intent.ACTION_INSERT).apply {
            data = CalendarContract.Events.CONTENT_URI
            putExtra(CalendarContract.Events.TITLE, title)
            if (fullDescription.isNotBlank()) putExtra(CalendarContract.Events.DESCRIPTION, fullDescription)
            if (meetLink.isNotBlank()) putExtra(CalendarContract.Events.EVENT_LOCATION, meetLink)
            if (attendees.isNotBlank()) putExtra(Intent.EXTRA_EMAIL, attendees)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
    }

    private fun noAppMessage(actionType: String): String = when (actionType) {
        "draft_email", "send_email" -> "No email app found on this phone"
        "schedule_meeting", "create_calendar_event" -> "No calendar app found on this phone"
        "open_maps" -> "No maps app found on this phone"
        else -> "No app on this phone can do that"
    }
}
