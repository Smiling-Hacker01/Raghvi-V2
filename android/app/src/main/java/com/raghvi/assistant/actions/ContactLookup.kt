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

    /** Every saved number whose contact name matches [name]. Empty without permission. */
    fun find(context: Context, name: String): List<PhoneContact> {
        val query = name.trim()
        if (query.isEmpty() || !hasPermission(context)) return emptyList()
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
                "${ContactsContract.CommonDataKinds.Phone.DISPLAY_NAME} LIKE ?",
                arrayOf("%$query%"),
                null
            )?.use { c ->
                while (c.moveToNext()) {
                    val display = c.getString(0) ?: continue
                    val number = c.getString(1) ?: continue
                    if (!nameMatches(display, query)) continue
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
        return distinctNumbers(found)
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
        val words = displayName.lowercase(Locale.ROOT).split(Regex("""[\s.,_-]+""")).filter { it.isNotEmpty() }
        val wanted = query.lowercase(Locale.ROOT).split(Regex("""\s+""")).filter { it.isNotEmpty() }
        return wanted.isNotEmpty() && wanted.all { w -> words.any { it.startsWith(w) } }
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
