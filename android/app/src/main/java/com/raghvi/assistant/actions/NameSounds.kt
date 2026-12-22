package com.raghvi.assistant.actions

import java.util.Locale

/**
 * Compares a name across scripts. Hindi speech recognition writes "साहिल" while the
 * contact is saved as "Sahil" (or the other way round); both reduce to the same consonant
 * sounds, "sl". Mirrors `sound_key` in the backend's command_text module.
 */
object NameSounds {

    private val devanagari = Regex("[\\x{0900}-\\x{097F}]")
    private val repeated = Regex("(.)\\1+")

    private val devanagariSounds: Map<Char, String> = buildMap {
        "कखगघङचछजझञटठडढणतथदधनपफबभमयरलळवशषसहंँ".toList()
            .zip(listOf(
                "k", "k", "g", "g", "n", "c", "c", "j", "j", "n", "t", "t", "d", "d", "n",
                "t", "t", "d", "d", "n", "p", "f", "b", "b", "m", "y", "r", "l", "l", "v",
                "s", "s", "s", "h", "n", "n"
            ))
            .forEach { (ch, sound) -> put(ch, sound) }
        // Letters with a nukta, as single characters (क़ ख़ ग़ ज़ ड़ ढ़ फ़ य़).
        listOf("k", "k", "g", "j", "d", "d", "f", "y").forEachIndexed { i, sound ->
            put((0x0958 + i).toChar(), sound)
        }
    }

    private val latinSounds = listOf(
        "cch" to "ch", "chh" to "\u0000", "ch" to "\u0000", "c" to "k", "\u0000" to "c",
        "sh" to "s", "kh" to "k", "gh" to "g", "jh" to "j", "th" to "t", "dh" to "d",
        "ph" to "f", "bh" to "b", "w" to "v", "z" to "j", "q" to "k", "x" to "ks"
    )

    /** The word's consonant sounds, the same for "साहिल" and "Sahil". Empty if it has none. */
    fun key(word: String): String {
        val lower = word.lowercase(Locale.ROOT)
        val raw = if (devanagari.containsMatchIn(lower)) {
            lower.mapNotNull { devanagariSounds[it] }.joinToString("")
        } else {
            var k = lower
            latinSounds.forEach { (spelled, sound) -> k = k.replace(spelled, sound) }
            k.filter { it in 'a'..'z' && it !in "aeiou" }
        }
        val collapsed = repeated.replace(raw, "$1")
        return collapsed.removeSuffix("n")
    }

    /**
     * True when [a] and [b] are the same name written in the two scripts ("साहिल" and
     * "Sahil"). Names in the same script are compared by their letters, not by sound, so
     * "Sahil" never stands for "Sohail".
     */
    fun sameName(a: String, b: String): Boolean {
        if (devanagari.containsMatchIn(a) == devanagari.containsMatchIn(b)) return false
        val ka = key(a)
        return ka.length >= 2 && ka == key(b)
    }

    /** The words of a name or sentence, in either script (vowel signs kept). */
    fun words(text: String): List<String> =
        text.lowercase(Locale.ROOT).split(Regex("[^\\p{L}\\p{M}\\p{N}]+")).filter { it.isNotEmpty() }

    /**
     * Of the recogniser's alternatives (best first), the one that names someone in the
     * user's contacts, when the first one doesn't. [nameKeys] holds the [key] of each
     * contact name word. Ties keep the recogniser's order.
     */
    fun bestAlternative(alternatives: List<String>, nameKeys: Set<String>): String? {
        val options = alternatives.map { it.trim() }.filter { it.isNotEmpty() }
        if (options.isEmpty()) return null
        if (nameKeys.isEmpty()) return options.first()
        fun names(text: String) = words(text).count { w -> key(w).let { it.length >= 2 && it in nameKeys } }
        val counts = options.map { names(it) }
        val most = counts.max()
        return options[counts.indexOf(most)]
    }

    /** The [key]s of every word of these contact names, for [bestAlternative]. */
    fun nameKeys(displayNames: List<String>): Set<String> =
        displayNames.flatMap { words(it) }.map { key(it) }.filter { it.length >= 2 }.toSet()
}
