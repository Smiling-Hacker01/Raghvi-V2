package com.raghvi.assistant.actions

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.provider.ContactsContract
import android.telephony.PhoneNumberUtils
import android.telephony.TelephonyManager
import android.util.Log
import androidx.core.content.ContextCompat
import java.util.Locale

/**
 * Finds the phone contacts a spoken name ("Aadarsh") could mean, so a WhatsApp message
 * opens the right chat instead of the share sheet, and Raghvi asks which one when several
 * contacts match. Contacts are read on the phone only and never leave it.
 */
object ContactLookup {

    private const val TAG = "ContactLookup"
    private const val MAX_QUERY_WORDS = 4

    data class PhoneContact(
        val name: String,
        /** The number as saved, for showing to the user. */
        val number: String,
        /** Country code + number, digits only, as wa.me needs it. */
        val digits: String,
        /** "Mobile", "Work"… when the contact has more than one number. */
        val label: String? = null
    )

    fun hasPermission(context: Context): Boolean =
        ContextCompat.checkSelfPermission(context, Manifest.permission.READ_CONTACTS) ==
            PackageManager.PERMISSION_GRANTED

    /**
     * The saved numbers whose contact name best matches [name] (see [bestMatches]): "Sahil
     * roommate" finds "Sahil (Roommate)", or "Sahil Kumar" when no contact has both words,
     * and "साहिल" when the name is saved in Hindi. Empty without permission.
     */
    fun find(context: Context, name: String): List<PhoneContact> {
        val query = name.trim()
        if (query.isEmpty() || !hasPermission(context)) return emptyList()
        val wanted = NameSounds.words(query).take(MAX_QUERY_WORDS)
        if (wanted.isEmpty()) return emptyList()
        val column = ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME
        val byWord = read(context, wanted.joinToString(" OR ") { "$column LIKE ?" }, wanted.map { "%$it%" })
        val matches = bestMatches(byWord, query)
        // A name saved in the other script ("साहिल" for "Sahil") has no letters in common.
        return matches.ifEmpty { bestMatches(read(context, null, emptyList()), query) }
    }

    /** Display names of the phone's contacts, to help speech recognition hear names. */
    fun displayNames(context: Context): List<String> {
        if (!hasPermission(context)) return emptyList()
        return try {
            context.contentResolver.query(
                ContactsContract.Contacts.CONTENT_URI,
                arrayOf(ContactsContract.Contacts.DISPLAY_NAME),
                null, null, null
            )?.use { c -> buildList { while (c.moveToNext()) c.getString(0)?.let { add(it) } } }.orEmpty()
        } catch (e: SecurityException) {
            Log.w(TAG, "Contacts permission was revoked", e)
            emptyList()
        }
    }

    private fun read(context: Context, selection: String?, args: List<String>): List<PhoneContact> {
        val country = countryIso(context)
        val found = mutableListOf<PhoneContact>()
        val projection = arrayOf(
            ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME,
            ContactsContract.CommonDataKinds.Phone.NUMBER,
            ContactsContract.CommonDataKinds.Phone.NORMALIZED_NUMBER,
            ContactsContract.CommonDataKinds.Phone.TYPE,
            ContactsContract.CommonDataKinds.Phone.LABEL
        )
        try {
            context.contentResolver.query(
                ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
                projection,
                selection,
                args.toTypedArray().takeIf { it.isNotEmpty() },
                null
            )?.use { c ->
                while (c.moveToNext()) {
                    val display = c.getString(0) ?: continue
                    val number = c.getString(1) ?: continue
                    val e164 = c.getString(2)
                        ?: runCatching { PhoneNumberUtils.formatNumberToE164(number, country) }.getOrNull()
                    val digits = whatsAppDigits(number, e164, country) ?: continue
                    val label = ContactsContract.CommonDataKinds.Phone.getTypeLabel(
                        context.resources, c.getInt(3), c.getString(4)
                    )?.toString()
                    found += PhoneContact(display, number, digits, label)
                }
            }
        } catch (e: SecurityException) {
            Log.w(TAG, "Contacts permission was revoked", e)
            return emptyList()
        }
        return found
    }

    private fun countryIso(context: Context): String {
        val tm = context.getSystemService(TelephonyManager::class.java)
        val iso = tm?.simCountryIso?.takeIf { it.isNotBlank() }
            ?: tm?.networkCountryIso?.takeIf { it.isNotBlank() }
            ?: Locale.getDefault().country
        return iso.uppercase(Locale.ROOT)
    }

    // --- pure helpers (unit-tested) ----------------------------------------------------

    /** True when every word of [query] starts a word of the contact's name. */
    fun nameMatches(displayName: String, query: String): Boolean {
        val wanted = NameSounds.words(query)
        return wanted.isNotEmpty() && matchedWords(displayName, wanted) == wanted.size
    }

    /** How many of the [wanted] words the name has: as a word start, or the same name in the other script. */
    private fun matchedWords(displayName: String, wanted: List<String>): Int {
        val words = NameSounds.words(displayName)
        return wanted.count { w -> words.any { it.startsWith(w) || NameSounds.sameName(it, w) } }
    }

    /**
     * The contacts that match the most words of [query], one per number. Contacts with
     * every word win; otherwise the closest ones ("Sahil Kumar" for "Sahil roommate"), so
     * the user picks from a short list instead of searching WhatsApp. Empty if none match.
     */
    fun bestMatches(contacts: List<PhoneContact>, query: String): List<PhoneContact> {
        val wanted = NameSounds.words(query)
        if (wanted.isEmpty()) return emptyList()
        val scored = contacts.map { it to matchedWords(it.name, wanted) }
        val most = scored.maxOfOrNull { it.second } ?: 0
        if (most == 0) return emptyList()
        return distinctNumbers(scored.filter { it.second == most }.map { it.first })
    }

    /**
     * The number in the form wa.me needs (country code + number, digits only), or null
     * when it can't be known for sure. [e164] is the phone's own normalisation, if any.
     */
    fun whatsAppDigits(number: String, e164: String?, countryIso: String): String? {
        e164?.filter { it.isDigit() }?.takeIf { it.length in 8..15 }?.let { return it }
        val trimmed = number.trim()
        val digits = trimmed.filter { it.isDigit() }
        return when {
            trimmed.startsWith("+") -> digits
            digits.startsWith("00") -> digits.drop(2)
            // An Indian mobile saved without the country code, with or without a leading 0.
            countryIso == "IN" && digits.length == 11 && digits.startsWith("0") -> "91" + digits.drop(1)
            countryIso == "IN" && digits.length == 10 -> "91$digits"
            else -> null
        }?.takeIf { it.length in 8..15 }
    }

    /** One entry per number: the same number saved twice is one person, not a choice. */
    fun distinctNumbers(contacts: List<PhoneContact>): List<PhoneContact> =
        contacts.distinctBy { it.digits }.sortedBy { it.name.lowercase(Locale.ROOT) }
}
