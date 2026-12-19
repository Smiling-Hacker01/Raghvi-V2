package com.raghvi.assistant.notifications

import com.raghvi.assistant.actions.WhatsAppActions
import com.raghvi.assistant.notifications.WhatsAppCapture.NotificationSnapshot
import com.raghvi.assistant.notifications.WhatsAppCapture.SnapshotMessage
import kotlinx.coroutines.async
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class WhatsAppCaptureTest {

    private fun snapshot(
        title: String? = "Rahul",
        conversationTitle: String? = null,
        isGroup: Boolean = false,
        isGroupSummary: Boolean = false,
        messages: List<SnapshotMessage> = listOf(SnapshotMessage("Rahul", "Kahan ho?", 1_000L)),
        pkg: String = WhatsAppCapture.WHATSAPP_PKG,
        fallbackText: String? = null
    ) = NotificationSnapshot(pkg, title, conversationTitle, isGroup, isGroupSummary, messages, fallbackText, 5_000L)

    @After
    fun reset() = WhatsAppReplyRegistry.clearForTest()

    @Test
    fun directChatMessageIsCaptured() {
        val out = WhatsAppCapture.extract(snapshot())
        assertEquals(1, out.size)
        with(out.single()) {
            assertEquals("Rahul", conversation)
            assertEquals("Rahul", sender)
            assertEquals("Kahan ho?", text)
            assertEquals(1_000L, timestampMillis)
            assertEquals("WhatsApp (Personal)", accountLabel)
        }
    }

    @Test
    fun groupMessagesKeepGroupAsConversationAndRealSender() {
        val out = WhatsAppCapture.extract(
            snapshot(
                title = "Family: Mummy",
                conversationTitle = "Family (3 messages)",
                isGroup = true,
                messages = listOf(SnapshotMessage("Mummy", "Khana kha liya?", 1L), SnapshotMessage("Papa", "Aa jao", 2L))
            )
        )
        assertEquals(listOf("Family", "Family"), out.map { it.conversation })
        assertEquals(listOf("Mummy", "Papa"), out.map { it.sender })
        assertTrue(out.all { it.isGroup })
    }

    @Test
    fun usersOwnMessagesSummariesAndSystemNoticesAreSkipped() {
        val mine = snapshot(messages = listOf(SnapshotMessage(null, "On my way", 3L)))
        assertTrue(WhatsAppCapture.extract(mine).isEmpty())
        assertTrue(WhatsAppCapture.extract(snapshot(isGroupSummary = true)).isEmpty())
        assertTrue(WhatsAppCapture.extract(snapshot(title = "WhatsApp")).isEmpty())
        val notice = snapshot(messages = listOf(SnapshotMessage("Rahul", "5 new messages", 4L)))
        assertTrue(WhatsAppCapture.extract(notice).isEmpty())
        val deleted = snapshot(messages = listOf(SnapshotMessage("Rahul", "This message was deleted", 4L)))
        assertTrue(WhatsAppCapture.extract(deleted).isEmpty())
        assertTrue(WhatsAppCapture.extract(snapshot(pkg = "com.other.app")).isEmpty())
    }

    @Test
    fun businessAppIsLabelled() {
        val out = WhatsAppCapture.extract(snapshot(pkg = WhatsAppCapture.WHATSAPP_BIZ_PKG))
        assertEquals("WhatsApp (Business)", out.single().accountLabel)
    }

    @Test
    fun fallsBackToPlainTextWithoutMessagingStyle() {
        val out = WhatsAppCapture.extract(snapshot(messages = emptyList(), fallbackText = "Call me"))
        assertEquals("Call me", out.single().text)
        assertEquals(5_000L, out.single().timestampMillis)
    }

    @Test
    fun repostedNotificationsAreUploadedOnce() {
        val deduper = WhatsAppCapture.Deduper()
        val first = WhatsAppCapture.extract(snapshot()).single()
        assertTrue(deduper.firstTime(first))
        // WhatsApp re-posts the chat with the old message plus a new one.
        val repost = WhatsAppCapture.extract(
            snapshot(messages = listOf(SnapshotMessage("Rahul", "Kahan ho?", 1_000L), SnapshotMessage("Rahul", "?", 2_000L)))
        )
        assertEquals(listOf("?"), repost.filter { deduper.firstTime(it) }.map { it.text })
        // A failed upload is forgotten so the next re-post retries it.
        deduper.forget(first)
        assertTrue(deduper.firstTime(first))
    }

    @Test
    fun ownMessageInRepostConfirmsReply() {
        val repost = snapshot(messages = listOf(SnapshotMessage("Rahul", "Kahan ho?", 1L), SnapshotMessage(null, "Bas 5 min", 2L)))
        assertTrue(WhatsAppCapture.showsOwnMessage(repost, "Bas 5 min"))
        assertFalse(WhatsAppCapture.showsOwnMessage(repost, "Kahan ho?"))
    }

    @Test
    fun echoWaiterCompletesOnlyForTheSentText() = runBlocking {
        val waiting = async {
            WhatsAppReplyRegistry.awaitEcho("Rahul", "Bas 5 min", 2_000)
        }
        delay(50)
        WhatsAppReplyRegistry.onPosted(snapshot(messages = listOf(SnapshotMessage(null, "something else", 1L))))
        WhatsAppReplyRegistry.onPosted(snapshot(messages = listOf(SnapshotMessage(null, "Bas 5 min", 2L))))
        assertTrue(waiting.await())
        assertFalse(WhatsAppReplyRegistry.awaitEcho("Rahul", "never shown", 100))
    }

    @Test
    fun phoneNumbersAreRecognisedNamesAreNot() {
        assertEquals("919876543210", WhatsAppCapture.phoneDigits("+91 98765-43210"))
        assertNull(WhatsAppCapture.phoneDigits("Rahul"))
        assertNull(WhatsAppCapture.phoneDigits("123"))
    }

    @Test
    fun sendRoutePrefersDirectReplyThenChatLinkThenPicker() {
        val byName = WhatsAppActions.Request("Rahul", "Rahul", "Bas 5 min")
        assertEquals(WhatsAppActions.Route.DirectReply, WhatsAppActions.route(byName, hasLiveReply = true))
        assertEquals(WhatsAppActions.Route.PickChat, WhatsAppActions.route(byName, hasLiveReply = false))
        val byNumber = WhatsAppActions.Request("+91 98765 43210", null, "Hi")
        assertEquals(WhatsAppActions.Route.OpenChat("919876543210"), WhatsAppActions.route(byNumber, hasLiveReply = false))
    }

    @Test
    fun requestParsingRequiresRecipientAndWords() {
        val ok = WhatsAppActions.parse(buildJsonObject {
            put("contact", "Rahul"); put("message", "Bas 5 min"); put("conversation", "Rahul")
        })
        assertEquals(WhatsAppActions.Request("Rahul", "Rahul", "Bas 5 min"), ok)
        assertNull(WhatsAppActions.parse(buildJsonObject { put("contact", "Rahul") }))
        assertNull(WhatsAppActions.parse(buildJsonObject { put("message", "hi") }))
        // Older payloads used "recipient".
        assertEquals("Priya", WhatsAppActions.parse(buildJsonObject { put("recipient", "Priya"); put("message", "hi") })?.contact)
    }
}
