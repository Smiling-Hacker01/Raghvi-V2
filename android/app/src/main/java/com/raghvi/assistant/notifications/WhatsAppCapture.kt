package com.raghvi.assistant.notifications

/**
 * Pure logic for turning WhatsApp notifications into individual messages.
 *
 * WhatsApp posts one notification per chat in MessagingStyle and re-posts it with the
 * whole recent history on every new message, so the same message is seen many times.
 * The listener converts each posting into a [NotificationSnapshot]; this object extracts
 * the messages worth keeping and remembers which it has already sent to the backend.
 * Kept free of Android types so it is unit-tested on the JVM.
 */
object WhatsAppCapture {

    const val WHATSAPP_PKG = "com.whatsapp"
    const val WHATSAPP_BIZ_PKG = "com.whatsapp.w4b"

    /** One message line of a MessagingStyle notification. [sender] null = the user. */
    data class SnapshotMessage(val sender: String?, val text: String, val timestampMillis: Long)

    data class NotificationSnapshot(
        val packageName: String,
        /** Notification title: the contact, or "Group: Sender" in older WhatsApp builds. */
        val title: String?,
        /** MessagingStyle conversation title: the group name for group chats. */
        val conversationTitle: String?,
        val isGroup: Boolean,
        val isGroupSummary: Boolean,
        val messages: List<SnapshotMessage>,
        /** Fallback when there is no MessagingStyle: EXTRA_TEXT and post time. */
        val fallbackText: String? = null,
        val postTimeMillis: Long = 0L
    )

    data class CapturedMessage(
        /** Stable chat key: the contact name or group name. Used to find the reply action. */
        val conversation: String,
        val sender: String,
        val text: String,
        val timestampMillis: Long,
        val accountLabel: String,
        val isGroup: Boolean
    ) {
        val dedupeKey: String get() = "$conversation|$sender|$timestampMillis|$text"
    }

    private val countSuffix = Regex("""\s*\(\d+\s+(?:new\s+)?messages?\)\s*$""", RegexOption.IGNORE_CASE)
    // WhatsApp's own non-chat notifications ("WhatsApp", "3 new messages", backups, calls…).
    private val systemText = Regex(
        """^(?:\d+\s+new\s+messages?(?:\s+from\s+\d+\s+chats?)?|checking for new messages|""" +
            """incoming (?:voice |video )?call|missed (?:voice |video )?call|backup.*|""" +
            """this message was deleted|waiting for this message.*)$""",
        RegexOption.IGNORE_CASE
    )

    fun isWhatsApp(packageName: String) = packageName == WHATSAPP_PKG || packageName == WHATSAPP_BIZ_PKG

    fun accountLabel(packageName: String) =
        if (packageName == WHATSAPP_BIZ_PKG) "WhatsApp (Business)" else "WhatsApp (Personal)"

    /** The chat this notification belongs to, or null for WhatsApp's own notices. */
    fun conversationOf(snapshot: NotificationSnapshot): String? {
        val raw = (if (snapshot.isGroup) snapshot.conversationTitle else null)
            ?: snapshot.title?.substringBefore(": ")?.takeIf { snapshot.title.contains(": ") && snapshot.isGroup }
            ?: snapshot.title
        val name = raw?.replace(countSuffix, "")?.trim()
        if (name.isNullOrBlank() || name.equals("WhatsApp", ignoreCase = true)) return null
        return name
    }

    /** Messages from other people in this posting (the user's own lines are skipped). */
    fun extract(snapshot: NotificationSnapshot): List<CapturedMessage> {
        if (!isWhatsApp(snapshot.packageName) || snapshot.isGroupSummary) return emptyList()
        val conversation = conversationOf(snapshot) ?: return emptyList()
        val label = accountLabel(snapshot.packageName)

        val lines = snapshot.messages.ifEmpty {
            val text = snapshot.fallbackText ?: return emptyList()
            // Older builds put "Sender: text" in group notifications.
            val sender = if (snapshot.isGroup) snapshot.title?.substringAfter(": ", conversation) else conversation
            listOf(SnapshotMessage(sender ?: conversation, text, snapshot.postTimeMillis))
        }
        return lines.mapNotNull { line ->
            val sender = line.sender?.takeIf { it.isNotBlank() } ?: return@mapNotNull null
            val text = line.text.trim()
            if (text.isEmpty() || systemText.matches(text)) return@mapNotNull null
            CapturedMessage(conversation, sender, text, line.timestampMillis, label, snapshot.isGroup)
        }
    }

    /** True when the posting shows the user's own message [text]: our reply went through. */
    fun showsOwnMessage(snapshot: NotificationSnapshot, text: String): Boolean =
        snapshot.messages.any { it.sender == null && it.text.trim() == text.trim() }

    /** Remembers what was already uploaded so re-posted notifications aren't re-sent. */
    class Deduper(private val capacity: Int = 500) {
        private val seen = object : LinkedHashMap<String, Unit>(capacity, 0.75f, true) {
            override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, Unit>?) = size > capacity
        }

        @Synchronized
        fun firstTime(message: CapturedMessage): Boolean = seen.put(message.dedupeKey, Unit) == null

        @Synchronized
        fun forget(message: CapturedMessage) {
            seen.remove(message.dedupeKey)
        }
    }

    /** Digits for a wa.me link when the "contact" is really a phone number, else null. */
    fun phoneDigits(contact: String?): String? {
        val raw = contact?.trim() ?: return null
        if (!Regex("""^\+?[\d\s\-()]{8,}$""").matches(raw)) return null
        return raw.filter { it.isDigit() }.takeIf { it.length in 8..15 }
    }
}
