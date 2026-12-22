package com.raghvi.assistant.actions

import com.raghvi.assistant.actions.PhoneActions.AppEntry
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PhoneActionsTest {

    private val apps = listOf(
        AppEntry("WhatsApp", "com.whatsapp"),
        AppEntry("WhatsApp Business", "com.whatsapp.w4b"),
        AppEntry("YouTube", "com.google.android.youtube"),
        AppEntry("YouTube Music", "com.google.android.apps.youtube.music"),
        AppEntry("Instagram", "com.instagram.android"),
        AppEntry("Google Pay", "com.google.android.apps.nbu.paisa.user"),
        AppEntry("Maps", "com.google.android.apps.maps"),
        AppEntry("X", "com.twitter.android"),
        AppEntry("Camera", "com.android.camera"),
        AppEntry("Spotify", "com.spotify.music"),
    )

    private fun labels(name: String) = PhoneActions.matchApps(apps, name).map { it.label }

    @Test
    fun `an exact app name wins over longer ones`() {
        assertEquals(listOf("WhatsApp"), labels("whatsapp"))
        assertEquals(listOf("YouTube"), labels("YouTube"))
        assertEquals(listOf("WhatsApp Business"), labels("whatsapp business"))
    }

    @Test
    fun `nicknames, typos and Hindi names find the app`() {
        assertEquals(listOf("YouTube"), labels("yt"))
        assertEquals(listOf("Instagram"), labels("insta"))
        assertEquals(listOf("WhatsApp"), labels("watsapp"))
        assertEquals(listOf("Google Pay"), labels("gpay"))
        assertEquals(listOf("X"), labels("twitter"))
        assertEquals(listOf("YouTube"), labels("यूट्यूब"))
        assertEquals(listOf("WhatsApp"), labels("व्हाट्सएप"))
        assertEquals(listOf("Instagram"), labels("Instagram app"))
    }

    @Test
    fun `a word of the name or a prefix still finds it, and unknown apps find nothing`() {
        assertEquals(listOf("Google Pay"), labels("pay"))
        assertEquals(listOf("Spotify"), labels("spoti"))
        assertTrue(labels("netflix").isEmpty())
        assertTrue(labels("").isEmpty())
        assertTrue(PhoneActions.matchApps(emptyList(), "youtube").isEmpty())
    }

    @Test
    fun `the same app listed twice is one choice`() {
        val twice = apps + AppEntry("WhatsApp", "com.whatsapp")
        assertEquals(1, PhoneActions.matchApps(twice, "whatsapp").size)
    }

    @Test
    fun `a call needs a name or a number`() {
        val byName = PhoneActions.parseCall(buildJsonObject { put("contact", "Adarsh") })!!
        assertEquals("Adarsh", byName.who)
        assertFalse(byName.viaWhatsApp)
        val byNumber = PhoneActions.parseCall(buildJsonObject { put("number", "+91 98765-43210") })!!
        assertEquals("+919876543210", byNumber.number)
        val onWhatsApp = PhoneActions.parseCall(
            buildJsonObject { put("contact", "Sahil"); put("via", "whatsapp") }
        )!!
        assertTrue(onWhatsApp.viaWhatsApp)
        assertNull(PhoneActions.parseCall(buildJsonObject { put("contact", "  ") }))
        assertNull(PhoneActions.parseCall(buildJsonObject { put("number", "12") }))
        assertNull(PhoneActions.parseCall(buildJsonObject { put("contact", JsonPrimitive(null as String?)) }))
    }

    @Test
    fun `the app name is read from any of its keys`() {
        assertEquals("YouTube", PhoneActions.parseApp(buildJsonObject { put("app", "YouTube") }))
        assertEquals("Spotify", PhoneActions.parseApp(buildJsonObject { put("app_name", "Spotify") }))
        assertNull(PhoneActions.parseApp(buildJsonObject { }))
    }

    @Test
    fun `emergency numbers are never called automatically`() {
        assertTrue(PhoneActions.isEmergency("112"))
        assertTrue(PhoneActions.isEmergency("1-0-8"))
        assertTrue(PhoneActions.isEmergency("911"))
        assertFalse(PhoneActions.isEmergency("+919876543210"))
        assertFalse(PhoneActions.isEmergency("1120"))
    }

    @Test
    fun `app names are compared without case, spaces or symbols`() {
        assertEquals("googlepay", PhoneActions.normalize("Google Pay!"))
        assertEquals("youtube", PhoneActions.canonical("YT"))
        assertEquals("instagram", PhoneActions.canonical("insta app"))
    }
}
