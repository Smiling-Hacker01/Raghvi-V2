package com.raghvi.assistant.notifications

import android.app.Notification
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.withTimeoutOrNull
import java.util.concurrent.ConcurrentHashMap

/**
 * The reply buttons of WhatsApp chats that currently have a notification showing.
 *
 * WhatsApp's notification "Reply" action is the only supported way for another app to
 * send into a personal chat. It exists only while that chat's notification is showing, so
 * entries are added when a notification is posted and removed when it goes away. After a
 * reply is sent, WhatsApp re-posts the notification with the user's own message: that
 * re-post is the confirmation the message went through.
 */
object WhatsAppReplyRegistry {

    data class ReplyHandle(
        val conversation: String,
        val notificationKey: String,
        val action: Notification.Action
    )

    private val handles = ConcurrentHashMap<String, ReplyHandle>()
    private val echoWaiters = ConcurrentHashMap<String, Pair<String, CompletableDeferred<Unit>>>()

    private fun key(conversation: String) = conversation.trim().lowercase()

    fun register(conversation: String, notificationKey: String, notification: Notification) {
        val reply = notification.actions?.firstOrNull { action ->
            action.remoteInputs?.any { it.allowFreeFormInput } == true
        } ?: return
        handles[key(conversation)] = ReplyHandle(conversation, notificationKey, reply)
    }

    fun unregister(notificationKey: String) {
        handles.entries.removeIf { it.value.notificationKey == notificationKey }
    }

    /** The live reply action for a chat, matched by exact chat name, then by contact name. */
    fun find(conversation: String?, contact: String?): ReplyHandle? {
        conversation?.let { handles[key(it)] }?.let { return it }
        val name = contact?.trim()?.lowercase()?.takeIf { it.isNotEmpty() } ?: return null
        handles[name]?.let { return it }
        // "Rahul" should find "Rahul Sharma" when it is the only match.
        val partial = handles.values.filter { it.conversation.lowercase().split(" ").contains(name) }
        return partial.singleOrNull()
    }

    /** Called by the listener for every WhatsApp posting. */
    fun onPosted(snapshot: WhatsAppCapture.NotificationSnapshot) {
        val conversation = WhatsAppCapture.conversationOf(snapshot) ?: return
        val waiter = echoWaiters[key(conversation)] ?: return
        if (WhatsAppCapture.showsOwnMessage(snapshot, waiter.first)) waiter.second.complete(Unit)
    }

    /** Wait until WhatsApp shows [text] as the user's message in [conversation]. */
    suspend fun awaitEcho(conversation: String, text: String, timeoutMillis: Long): Boolean {
        val deferred = CompletableDeferred<Unit>()
        echoWaiters[key(conversation)] = text to deferred
        return try {
            withTimeoutOrNull(timeoutMillis) { deferred.await() } != null
        } finally {
            echoWaiters.remove(key(conversation))
        }
    }

    internal fun clearForTest() {
        handles.clear()
        echoWaiters.clear()
    }
}
