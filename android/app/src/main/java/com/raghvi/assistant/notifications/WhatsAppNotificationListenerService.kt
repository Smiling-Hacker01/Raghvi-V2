package com.raghvi.assistant.notifications

import android.app.Notification
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import android.util.Log
import androidx.core.app.NotificationCompat
import com.raghvi.assistant.network.ApiClient
import com.raghvi.assistant.network.SeedCommunicationRequest
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import java.time.Instant

/**
 * Captures incoming WhatsApp messages from notifications (with the user's notification
 * access) so Raghvi can tell the user what arrived, and keeps each chat's Reply action so
 * Raghvi can answer while that notification is showing.
 *
 * This is the only supported view into a personal WhatsApp account: Raghvi sees messages
 * that arrive as notifications from the moment access is on — not older history, not
 * chats that are muted or were read on another device, and not the user's own messages.
 */
class WhatsAppNotificationListenerService : NotificationListenerService() {

    private val serviceScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    companion object {
        private const val TAG = "RaghviWhatsAppListener"
        private val deduper = WhatsAppCapture.Deduper()
    }

    override fun onNotificationPosted(sbn: StatusBarNotification?) {
        super.onNotificationPosted(sbn)
        if (sbn == null || !WhatsAppCapture.isWhatsApp(sbn.packageName)) return

        val snapshot = snapshotOf(sbn)
        WhatsAppReplyRegistry.onPosted(snapshot)
        WhatsAppCapture.conversationOf(snapshot)?.let { conversation ->
            if (!snapshot.isGroupSummary) WhatsAppReplyRegistry.register(conversation, sbn.key, sbn.notification)
        }

        val fresh = WhatsAppCapture.extract(snapshot).filter { deduper.firstTime(it) }
        if (fresh.isEmpty()) return
        serviceScope.launch {
            for (message in fresh) upload(message)
        }
    }

    override fun onNotificationRemoved(sbn: StatusBarNotification?) {
        super.onNotificationRemoved(sbn)
        if (sbn != null && WhatsAppCapture.isWhatsApp(sbn.packageName)) {
            // The Reply action dies with the notification; never keep using a stale one.
            WhatsAppReplyRegistry.unregister(sbn.key)
        }
    }

    private suspend fun upload(message: WhatsAppCapture.CapturedMessage) {
        try {
            ApiClient.authApi.seedCommunication(
                SeedCommunicationRequest(
                    channel = "whatsapp",
                    sender = message.sender,
                    sender_name = message.sender,
                    body = message.text,
                    thread_id = message.conversation,
                    account_label = message.accountLabel,
                    received_at = Instant.ofEpochMilli(message.timestampMillis).toString()
                )
            )
        } catch (e: Exception) {
            // Let a later re-post of the same notification retry the upload.
            deduper.forget(message)
            Log.w(TAG, "Couldn't sync WhatsApp message to Raghvi: ${e.message}")
        }
    }

    /** Null when the message is the user's own: no person, or the style's own user. */
    private fun senderName(
        message: NotificationCompat.MessagingStyle.Message,
        style: NotificationCompat.MessagingStyle
    ): String? {
        val person = message.person ?: return null
        val user = style.user
        val isUser = (person.key != null && person.key == user.key) ||
            (person.key == null && person.name?.toString() == user.name?.toString())
        return if (isUser) null else person.name?.toString()
    }

    private fun snapshotOf(sbn: StatusBarNotification): WhatsAppCapture.NotificationSnapshot {
        val notification = sbn.notification
        val extras = notification.extras
        val style = NotificationCompat.MessagingStyle.extractMessagingStyleFromNotification(notification)
        return WhatsAppCapture.NotificationSnapshot(
            packageName = sbn.packageName,
            title = extras?.getCharSequence(Notification.EXTRA_TITLE)?.toString(),
            conversationTitle = style?.conversationTitle?.toString(),
            isGroup = style?.isGroupConversation == true,
            isGroupSummary = notification.flags and Notification.FLAG_GROUP_SUMMARY != 0,
            messages = style?.let { st ->
                st.messages.map { m ->
                    WhatsAppCapture.SnapshotMessage(
                        sender = senderName(m, st),
                        text = m.text?.toString().orEmpty(),
                        timestampMillis = m.timestamp
                    )
                }
            }.orEmpty(),
            fallbackText = (
                extras?.getCharSequence(Notification.EXTRA_TEXT)
                    ?: extras?.getCharSequence(Notification.EXTRA_BIG_TEXT)
                )?.toString(),
            postTimeMillis = sbn.postTime
        )
    }
}
