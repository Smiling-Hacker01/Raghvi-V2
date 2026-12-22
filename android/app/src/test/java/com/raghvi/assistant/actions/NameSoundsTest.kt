package com.raghvi.assistant.actions

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class NameSoundsTest {

    @Test
    fun aNameSoundsTheSameInBothScripts() {
        listOf(
            "साहिल" to "Sahil", "राहुल" to "Rahul", "प्रिया" to "Priya", "विशाल" to "Vishal",
            "आदर्श" to "Aadarsh", "ज़ैनब" to "Zainab", "सचिन" to "Sachin"
        ).forEach { (hindi, english) ->
            assertEquals("$hindi / $english", NameSounds.key(hindi), NameSounds.key(english))
            assertTrue(NameSounds.sameName(hindi, english))
        }
        assertFalse(NameSounds.sameName("साहिल", "Amit"))
        assertFalse(NameSounds.sameName("Sahil", "Sahil")) // same script: compared by letters
    }

    @Test
    fun theAlternativeThatHeardAContactNameIsChosen() {
        val keys = NameSounds.nameKeys(listOf("Sahil Kumar", "Amit"))
        val heard = listOf(
            "साइड रूममेट को व्हाट्सएप करो",
            "साहिल रूममेट को व्हाट्सएप करो"
        )
        assertEquals("साहिल रूममेट को व्हाट्सएप करो", NameSounds.bestAlternative(heard, keys))
    }

    @Test
    fun theRecognisersFirstChoiceStandsOtherwise() {
        val heard = listOf("कल सुबह का अलार्म लगा दो", "कल सुबह का अलार्म लगा दे")
        assertEquals(heard.first(), NameSounds.bestAlternative(heard, NameSounds.nameKeys(listOf("Sahil"))))
        assertEquals(heard.first(), NameSounds.bestAlternative(heard, emptySet()))
        assertNull(NameSounds.bestAlternative(listOf(" ", ""), emptySet()))
    }
}
