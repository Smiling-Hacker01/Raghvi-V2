package com.raghvi.assistant.actions

import com.raghvi.assistant.actions.ContactLookup.PhoneContact
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ContactLookupTest {

    private val aadarshSingh = PhoneContact("Aadarsh Singh", "98765 43210", "919876543210", "Mobile")
    private val aadarshGym = PhoneContact("Aadarsh Gym", "+91 91234 56789", "919123456789")
    private val request = WhatsAppActions.Request("Aadarsh", null, "Kal milte hain")

    @Test
    fun nameMatchesWholeWordStartsOnly() {
        assertTrue(ContactLookup.nameMatches("Aadarsh Singh", "aadarsh"))
        assertTrue(ContactLookup.nameMatches("Singh, Aadarsh", "Aadarsh Singh"))
        assertTrue(ContactLookup.nameMatches("Aadarsh-Gym", "gym"))
        assertFalse(ContactLookup.nameMatches("Raadarsh", "aadarsh"))
        assertFalse(ContactLookup.nameMatches("Aadarsh Singh", "aadarsh kumar"))
        assertFalse(ContactLookup.nameMatches("Aadarsh", "  "))
    }

    @Test
    fun nameMatchesIgnoresBracketsAndOtherScript() {
        assertTrue(ContactLookup.nameMatches("Sahil (Roommate)", "Sahil roommate"))
        assertTrue(ContactLookup.nameMatches("साहिल", "Sahil"))
        assertTrue(ContactLookup.nameMatches("Sahil Kumar", "साहिल"))
        // Same script: letters, not sound, so one name never stands for another.
        assertFalse(ContactLookup.nameMatches("Sohail", "Sahil"))
    }

    private val sahilRoommate = PhoneContact("Sahil (Roommate)", "98111 22233", "919811122233")
    private val sahilKumar = PhoneContact("Sahil Kumar", "98444 55566", "919844455566")
    private val sahilGym = PhoneContact("Sahil Gym", "98777 88899", "919877788899")
    private val amit = PhoneContact("Amit", "98000 11122", "919800011122")

    @Test
    fun contactWithEveryWordWins() {
        val found = ContactLookup.bestMatches(listOf(sahilKumar, sahilRoommate, amit), "Sahil roommate")
        assertEquals(listOf(sahilRoommate), found)
    }

    @Test
    fun withoutAFullMatchTheClosestContactsAreOffered() {
        // "Sahil roommate" when he is saved as "Sahil Kumar": offer the Sahils, not nothing.
        val found = ContactLookup.bestMatches(listOf(sahilKumar, sahilGym, amit), "Sahil roommate")
        assertEquals(listOf(sahilGym, sahilKumar), found)
        assertTrue(ContactLookup.bestMatches(listOf(amit), "Sahil roommate").isEmpty())
        assertTrue(ContactLookup.bestMatches(listOf(amit), "  ").isEmpty())
    }

    @Test
    fun aNameSavedInHindiIsFound() {
        val hindi = PhoneContact("साहिल", "98111 22233", "919811122233")
        assertEquals(listOf(hindi), ContactLookup.bestMatches(listOf(hindi, amit), "Sahil"))
    }

    @Test
    fun numbersBecomeWhatsAppDigits() {
        assertEquals("919876543210", ContactLookup.whatsAppDigits("98765 43210", "+919876543210", "IN"))
        assertEquals("919876543210", ContactLookup.whatsAppDigits("98765 43210", null, "IN"))
        assertEquals("919876543210", ContactLookup.whatsAppDigits("098765 43210", null, "IN"))
        assertEquals("447700900123", ContactLookup.whatsAppDigits("+44 7700 900123", null, "IN"))
        assertEquals("447700900123", ContactLookup.whatsAppDigits("0044 7700 900123", null, "IN"))
        // Without a country code and outside India the number can't be known for sure.
        assertNull(ContactLookup.whatsAppDigits("7700 900123", null, "GB"))
        assertNull(ContactLookup.whatsAppDigits("123", null, "IN"))
    }

    @Test
    fun sameNumberSavedTwiceIsOneChoice() {
        val twice = aadarshSingh.copy(name = "Aadarsh S", number = "+919876543210")
        val distinct = ContactLookup.distinctNumbers(listOf(aadarshSingh, twice, aadarshGym))
        assertEquals(listOf("919123456789", "919876543210"), distinct.map { it.digits })
    }

    @Test
    fun severalMatchesAskWhichOne() {
        val choice = WhatsAppActions.withContacts(request, listOf(aadarshSingh, aadarshGym))
        choice as WhatsAppActions.ContactChoice.Ask
        assertEquals(listOf(aadarshSingh, aadarshGym), choice.result.options)
        assertTrue(choice.result.message.contains("2 contacts for Aadarsh"))
    }

    @Test
    fun oneMatchOpensThatChat() {
        val choice = WhatsAppActions.withContacts(request, listOf(aadarshSingh))
        choice as WhatsAppActions.ContactChoice.Go
        assertEquals("Aadarsh Singh", choice.request.contact)
        assertEquals(
            WhatsAppActions.Route.OpenChat("919876543210"),
            WhatsAppActions.route(choice.request, hasLiveReply = false)
        )
    }

    @Test
    fun noMatchFallsBackToPickingTheChat() {
        val choice = WhatsAppActions.withContacts(request, emptyList())
        choice as WhatsAppActions.ContactChoice.Go
        assertEquals(WhatsAppActions.Route.PickChat, WhatsAppActions.route(choice.request, hasLiveReply = false))
    }

    @Test
    fun contactsAreOnlyNeededForANameWithNoChatToReplyIn() {
        assertTrue(WhatsAppActions.needsContact(request, hasLiveReply = false))
        assertFalse(WhatsAppActions.needsContact(request, hasLiveReply = true))
        assertFalse(WhatsAppActions.needsContact(request.copy(contact = "+91 98765 43210"), hasLiveReply = false))
        assertFalse(WhatsAppActions.needsContact(WhatsAppActions.choose(request, aadarshGym), hasLiveReply = false))
    }

    @Test
    fun aLiveChatNotificationStillWinsOverAPickedNumber() {
        val picked = WhatsAppActions.choose(request, aadarshGym)
        assertEquals(WhatsAppActions.Route.DirectReply, WhatsAppActions.route(picked, hasLiveReply = true))
    }
}
