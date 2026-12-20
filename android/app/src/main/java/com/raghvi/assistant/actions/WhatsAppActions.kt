package com.raghvi.assistant.actions

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.RemoteInput
import android.content.ActivityNotFoundException
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import com.raghvi.assistant.notifications.WhatsAppCapture
import com.raghvi.assistant.notifications.WhatsAppReplyRegistry
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * Sends a WhatsApp message the user confirmed, by the only supported routes:
 *
 * 1. **Direct reply** — through the chat's own notification Reply action, when that chat
 *    has a notification showing. Confirmed when WhatsApp re-posts the chat with it.
 * 2. **Open the chat** — `wa.me/<number>?text=…` when the contact is a phone number, or
 *    a name found in the phone's contacts (the user picks which one when several match).
 * 3. **Pick the chat** — WhatsApp's share screen with the text filled in.
 *
 * Routes 2 and 3 leave the final tap to the user: no supported API sends silently from a
 * personal account. Results say exactly which happened; "sent" is never claimed unless
 * WhatsApp showed the message.
 */
object WhatsAppActions {

    private const val TAG = "WhatsAppActions"
    private const val ECHO_TIMEOUT_MS = 6_000L
    private const val CHANNEL_ID = "raghvi_whatsapp_actions"
    const val ACTION_SEND = "com.raghvi.assistant.WHATSAPP_SEND"
    const val EXTRA_CONTACT = "contact"
    const val EXTRA_CONVERSATION = "conversation"
    const val EXTRA_MESSAGE = "message"

    data class Request(
        val contact: String,
        val conversation: String?,
        val message: String,
        /** The number picked from the phone's contacts for [contact], digits only. */
        val phoneDigits: String? = null
    )

    sealed class Route {
        data object DirectReply : Route()
        data class OpenChat(val phoneDigits: String) : Route()
        data object PickChat : Route()
    }

    sealed class Result {
        abstract val message: String

        data object Sending : Result() {
            override val message = "Sending…"
        }

        /** WhatsApp showed the message in the chat. */
        data class Sent(override val message: String) : Result()

        /** Handed to WhatsApp's reply action, but it did not show up in time to confirm. */
        data class Unconfirmed(override val message: String) : Result()

        /** WhatsApp is open with the text filled in; the user taps send. */
        data class NeedsYourTap(override val message: String) : Result()
        data class Failed(override val message: String) : Result()

        /** Several contacts match the name: the user picks one before anything opens. */
        data class ChooseContact(
            val options: List<ContactLookup.PhoneContact>,
            override val message: String
        ) : Result()
    }

    /** What to do with the contacts found for a request's name. */
    sealed class ContactChoice {
        data class Go(val request: Request) : ContactChoice()
        data class Ask(val result: Result.ChooseContact) : ContactChoice()
    }

    /**
     * True when the request names someone Raghvi can't reach directly: no chat
     * notification to reply in and no number, so the phone's contacts are worth a look.
     */
    fun needsContact(request: Request, hasLiveReply: Boolean): Boolean =
        !hasLiveReply && request.phoneDigits == null && WhatsAppCapture.phoneDigits(request.contact) == null

    fun hasLiveReply(request: Request): Boolean =
        WhatsAppReplyRegistry.find(request.conversation, request.contact) != null

    /** One match opens that chat; several ask which; none falls back to picking the chat. Pure. */
    fun withContacts(request: Request, matches: List<ContactLookup.PhoneContact>): ContactChoice =
        when (matches.size) {
            0 -> ContactChoice.Go(request)
            1 -> ContactChoice.Go(choose(request, matches.single()))
            else -> ContactChoice.Ask(
                Result.ChooseContact(
                    matches,
                    "You have ${matches.size} contacts named ${request.contact}. Which one should get this?"
                )
            )
        }

    fun choose(request: Request, contact: ContactLookup.PhoneContact): Request =
        request.copy(contact = contact.name, phoneDigits = contact.digits)

    fun parse(params: JsonObject): Request? {
        val message = params["message"]?.jsonPrimitive?.content?.trim().orEmpty()
        val contact = (params["contact"] ?: params["recipient"])?.jsonPrimitive?.content?.trim().orEmpty()
        if (message.isEmpty() || contact.isEmpty()) return null
        val conversation = params["conversation"]?.jsonPrimitive?.content?.trim()?.takeIf { it.isNotEmpty() }
        return Request(contact, conversation, message)
    }

    /** Which route a request takes, given whether a live Reply action exists. Pure. */
    fun route(request: Request, hasLiveReply: Boolean): Route = when {
        hasLiveReply -> Route.DirectReply
        request.phoneDigits != null -> Route.OpenChat(request.phoneDigits)
        WhatsAppCapture.phoneDigits(request.contact) != null ->
            Route.OpenChat(WhatsAppCapture.phoneDigits(request.contact)!!)
        else -> Route.PickChat
    }

    fun openChatUri(phoneDigits: String, message: String): String =
        "https://wa.me/$phoneDigits?text=" + Uri.encode(message)

    /**
     * Send a confirmed message. [allowOpen] is false in the background, where Android
     * silently blocks opening WhatsApp — there, only a direct reply is attempted.
     */
    suspend fun send(context: Context, request: Request, allowOpen: Boolean = true): Result {
        val handle = WhatsAppReplyRegistry.find(request.conversation, request.contact)
        val cantOpen = Result.Failed(
            "${request.contact}'s chat notification is gone, so I couldn't reply. Open Raghvi and send it from there."
        )
        return when (val route = route(request, handle != null)) {
            Route.DirectReply -> {
                val sent = sendDirectReply(context, handle!!, request.message)
                if (!sent) {
                    // The notification was dismissed in the meantime: fall back honestly.
                    if (allowOpen) open(context, request, route(request, hasLiveReply = false)) else cantOpen
                } else if (WhatsAppReplyRegistry.awaitEcho(handle.conversation, request.message, ECHO_TIMEOUT_MS)) {
                    Result.Sent("Sent to ${handle.conversation} on WhatsApp")
                } else {
                    Result.Unconfirmed(
                        "Handed to WhatsApp for ${handle.conversation}, but I couldn't confirm it went. Check the chat."
                    )
                }
            }
            else -> if (allowOpen) open(context, request, route) else cantOpen
        }
    }

    private fun sendDirectReply(
        context: Context,
        handle: WhatsAppReplyRegistry.ReplyHandle,
        text: String
    ): Boolean {
        val inputs = handle.action.remoteInputs ?: return false
        val fillIn = Intent()
        val results = Bundle().apply { inputs.forEach { putCharSequence(it.resultKey, text) } }
        RemoteInput.addResultsToIntent(inputs, fillIn, results)
        return try {
            handle.action.actionIntent.send(context, 0, fillIn)
            true
        } catch (e: PendingIntent.CanceledException) {
            Log.w(TAG, "WhatsApp reply action expired for ${handle.conversation}")
            WhatsAppReplyRegistry.unregister(handle.notificationKey)
            false
        }
    }

    private fun intentFor(route: Route, request: Request): Intent = when (route) {
        is Route.OpenChat -> Intent(Intent.ACTION_VIEW, Uri.parse(openChatUri(route.phoneDigits, request.message)))
        else -> Intent(Intent.ACTION_SEND).apply {
            type = "text/plain"
            putExtra(Intent.EXTRA_TEXT, request.message)
        }
    }.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)

    private fun open(context: Context, request: Request, route: Route): Result {
        val base = intentFor(route, request)
        for (pkg in listOf(WhatsAppCapture.WHATSAPP_PKG, WhatsAppCapture.WHATSAPP_BIZ_PKG)) {
            try {
                context.startActivity(Intent(base).setPackage(pkg))
                return Result.NeedsYourTap(
                    if (route is Route.OpenChat) {
                        "Opened your chat with ${request.contact} with the message filled in — tap send."
                    } else {
                        "Opened WhatsApp with the message filled in — pick ${request.contact} and tap send."
                    }
                )
            } catch (_: ActivityNotFoundException) {
                // try the next WhatsApp package
            }
        }
        return Result.Failed("WhatsApp isn't installed on this phone.")
    }

    // --- wake word with the app closed -------------------------------------------------

    /**
     * Background path: never send without the user's tap. Post a notification showing the
     * message; its button either replies directly (live chat notification) or opens
     * WhatsApp with the text filled in. Returns false if notifications are blocked.
     */
    fun notifyToConfirm(context: Context, request: Request): Boolean {
        val manager = NotificationManagerCompat.from(context)
        if (!manager.areNotificationsEnabled()) return false
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            context.getSystemService(NotificationManager::class.java)?.createNotificationChannel(
                NotificationChannel(CHANNEL_ID, "WhatsApp messages from Raghvi", NotificationManager.IMPORTANCE_HIGH)
            )
        }
        val id = request.hashCode()
        val live = WhatsAppReplyRegistry.find(request.conversation, request.contact) != null
        val action = if (live) {
            // A broadcast, not an activity: replying needs no screen and is allowed here.
            val send = Intent(context, WhatsAppSendReceiver::class.java).apply {
                action = ACTION_SEND
                putExtra(EXTRA_CONTACT, request.contact)
                putExtra(EXTRA_CONVERSATION, request.conversation)
                putExtra(EXTRA_MESSAGE, request.message)
            }
            NotificationCompat.Action(
                0, "Send",
                PendingIntent.getBroadcast(context, id, send, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            )
        } else {
            val open = intentFor(route(request, hasLiveReply = false), request).setPackage(WhatsAppCapture.WHATSAPP_PKG)
            NotificationCompat.Action(
                0, "Open WhatsApp",
                PendingIntent.getActivity(context, id, open, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            )
        }
        val notification = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_notify_chat)
            .setContentTitle("Send to ${request.contact}?")
            .setContentText(request.message)
            .setStyle(NotificationCompat.BigTextStyle().bigText(request.message))
            .addAction(action)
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

    /** Report the outcome of a background send in a notification. */
    fun notifyResult(context: Context, id: Int, result: Result) {
        val manager = NotificationManagerCompat.from(context)
        if (!manager.areNotificationsEnabled()) return
        val notification = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_notify_chat)
            .setContentTitle(if (result is Result.Sent) "WhatsApp sent" else "WhatsApp")
            .setContentText(result.message)
            .setAutoCancel(true)
            .build()
        try {
            manager.notify(id, notification)
        } catch (e: SecurityException) {
            Log.w(TAG, "Notification permission missing", e)
        }
    }
}

/** Handles the "Send" button of a background confirmation notification. */
class WhatsAppSendReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != WhatsAppActions.ACTION_SEND) return
        val request = WhatsAppActions.Request(
            contact = intent.getStringExtra(WhatsAppActions.EXTRA_CONTACT) ?: return,
            conversation = intent.getStringExtra(WhatsAppActions.EXTRA_CONVERSATION),
            message = intent.getStringExtra(WhatsAppActions.EXTRA_MESSAGE) ?: return
        )
        val pending = goAsync()
        CoroutineScope(Dispatchers.Main).launch {
            try {
                val result = WhatsAppActions.send(context.applicationContext, request, allowOpen = false)
                WhatsAppActions.notifyResult(context, request.hashCode(), result)
            } finally {
                pending.finish()
            }
        }
    }
}
