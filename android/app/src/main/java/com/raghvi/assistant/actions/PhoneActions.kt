package com.raghvi.assistant.actions

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import kotlinx.serialization.json.JsonObject
import com.raghvi.assistant.notifications.WhatsAppCapture
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import java.util.Locale

/**
 * Calls and opening apps, asked for in chat ("Adarsh ko call karo", "YouTube kholo").
 *
 * The server only says who to call or which app to open. The phone finds the contact
 * (contacts never leave it) or the installed app, and starts it with a public intent:
 * ACTION_CALL after a short countdown the user can cancel when they allowed direct calls,
 * otherwise ACTION_DIAL with the number filled in. Emergency numbers are only ever dialled,
 * never called automatically. Apps are found among the phone's launcher apps, which Android
 * lets us see through a `<queries>` entry, without asking to see every installed package.
 */
object PhoneActions {
    private const val TAG = "PhoneActions"
    private const val CHANNEL_ID = "raghvi_actions"
    const val CALL = "call_contact"
    const val OPEN_APP = "open_app"
    const val COUNTDOWN_SECONDS = 3
    private const val MAX_APP_CHOICES = 5

    fun handles(actionType: String) = actionType == CALL || actionType == OPEN_APP

    /** What happened to a call or app request, as the chat card shows it. */
    sealed class Result {
        abstract val message: String

        data class Working(override val message: String) : Result()
        data class Countdown(val contact: ContactLookup.PhoneContact, val secondsLeft: Int) : Result() {
            override val message: String get() = "Calling ${contact.name} in $secondsLeft…"
        }
        /** Done on the phone. [askDirectCalls]: the dialer opened because calls aren't allowed yet. */
        data class Done(override val message: String, val askDirectCalls: Boolean = false) : Result()
        data class ChooseContact(override val message: String, val options: List<ContactLookup.PhoneContact>) : Result()
        data class ChooseApp(override val message: String, val options: List<AppEntry>) : Result()
        data class NeedsContacts(override val message: String) : Result()
        data class NotInstalled(override val message: String, val appName: String) : Result()
        data class Cancelled(override val message: String) : Result()
        data class Failed(override val message: String) : Result()
    }

    data class AppEntry(val label: String, val packageName: String)

    data class CallRequest(val contact: String?, val number: String?, val viaWhatsApp: Boolean) {
        val who: String get() = contact ?: number.orEmpty()
    }

    // --- reading the request (pure, unit-tested) ---------------------------------------

    fun parseCall(params: JsonObject): CallRequest? {
        val contact = params.text("contact")
        val number = params.text("number")?.filter { it.isDigit() || it == '+' }?.takeIf { it.count(Char::isDigit) >= 3 }
        if (contact == null && number == null) return null
        return CallRequest(contact, number, params.text("via") == "whatsapp")
    }

    fun parseApp(params: JsonObject): String? = params.text("app", "app_name", "package_name")

    private fun JsonObject.text(vararg keys: String): String? =
        keys.firstNotNullOfOrNull { key ->
            (this[key] as? JsonPrimitive)?.takeIf { it !is JsonNull }?.content?.trim()?.takeIf { it.isNotEmpty() }
        }

    private val EMERGENCY = setOf("100", "101", "102", "108", "112", "1091", "1098", "911", "999", "000")

    /** Emergency numbers are dialled for the user to press call, never called automatically. */
    fun isEmergency(number: String): Boolean = number.filter { it.isDigit() } in EMERGENCY

    /** How people say app names, to the words in the app's label. */
    private val ALIASES = mapOf(
        "yt" to "youtube", "insta" to "instagram", "ig" to "instagram", "fb" to "facebook",
        "wa" to "whatsapp", "whatsap" to "whatsapp", "watsapp" to "whatsapp", "watsap" to "whatsapp",
        "whatapp" to "whatsapp", "gpay" to "google pay", "googlepay" to "google pay",
        "playstore" to "play store", "googlemaps" to "maps", "google maps" to "maps", "map" to "maps",
        "setting" to "settings", "calc" to "calculator", "twitter" to "x", "snap" to "snapchat",
        "prime" to "prime video", "amazon prime" to "prime video", "phone pe" to "phonepe",
        "photo" to "photos", "contact" to "contacts", "message" to "messages", "sms" to "messages",
        "यूट्यूब" to "youtube", "व्हाट्सएप" to "whatsapp", "व्हाट्सऐप" to "whatsapp",
        "वॉट्सऐप" to "whatsapp", "वाट्सएप" to "whatsapp", "इंस्टाग्राम" to "instagram",
        "इंस्टा" to "instagram", "फेसबुक" to "facebook", "कैमरा" to "camera", "स्पॉटिफाई" to "spotify",
        "जीमेल" to "gmail", "क्रोम" to "chrome", "सेटिंग्स" to "settings", "सेटिंग" to "settings",
        "मैप्स" to "maps", "कैलकुलेटर" to "calculator", "टेलीग्राम" to "telegram", "गैलरी" to "gallery",
        "फोन पे" to "phonepe", "पेटीएम" to "paytm", "नेटफ्लिक्स" to "netflix", "स्नैपचैट" to "snapchat",
    )

    /** Lower case, letters and digits only: "Google Pay" and "googlepay" read the same. */
    fun normalize(text: String): String =
        text.lowercase(Locale.ROOT).filter { it.isLetterOrDigit() }

    /** The name as an app label would say it ("insta" -> "instagram"). */
    fun canonical(name: String): String {
        val trimmed = name.trim().lowercase(Locale.ROOT).removeSuffix(" app").trim()
        return ALIASES[trimmed] ?: ALIASES[normalize(trimmed)] ?: trimmed
    }

    /**
     * The launcher apps [name] most likely means: an exact label first ("WhatsApp", not
     * "WhatsApp Business"), then labels starting with it, then a word of the label, then
     * the package name. Several are returned only when nothing is clearly best.
     */
    fun matchApps(apps: List<AppEntry>, name: String): List<AppEntry> {
        val wanted = normalize(canonical(name))
        if (wanted.isEmpty()) return emptyList()
        val unique = apps.distinctBy { it.packageName }
        val tiers = listOf<(AppEntry) -> Boolean>(
            { normalize(it.label) == wanted },
            { normalize(it.label).startsWith(wanted) },
            { app -> app.label.split(' ', '-', ':').any { normalize(it).startsWith(wanted) } },
            { wanted.length >= 4 && normalize(it.label).contains(wanted) },
            { wanted.length >= 4 && it.packageName.lowercase(Locale.ROOT).split('.').any { part -> part == wanted } },
        )
        for (tier in tiers) {
            val found = unique.filter(tier)
            if (found.isNotEmpty()) return found.sortedBy { it.label.length }.take(MAX_APP_CHOICES)
        }
        return emptyList()
    }

    // --- on the phone --------------------------------------------------------------------

    fun canPlaceCalls(context: Context): Boolean =
        context.packageManager.hasSystemFeature(PackageManager.FEATURE_TELEPHONY)

    fun hasCallPermission(context: Context): Boolean =
        ContextCompat.checkSelfPermission(context, Manifest.permission.CALL_PHONE) == PackageManager.PERMISSION_GRANTED

    /** The phone's launcher apps (what the user sees in the app drawer), Raghvi excluded. */
    fun launcherApps(context: Context): List<AppEntry> {
        val pm = context.packageManager
        val intent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        return try {
            pm.queryIntentActivities(intent, 0).mapNotNull { info ->
                val pkg = info.activityInfo?.packageName ?: return@mapNotNull null
                if (pkg == context.packageName) return@mapNotNull null
                AppEntry(info.loadLabel(pm).toString(), pkg)
            }
        } catch (e: RuntimeException) {
            Log.w(TAG, "Couldn't list apps", e)
            emptyList()
        }
    }

    /** The intent that calls (or, when [direct] is false or it's an emergency, dials) [number]. */
    fun callIntent(number: String, direct: Boolean): Intent {
        val uri = Uri.fromParts("tel", number, null)
        val action = if (direct && !isEmergency(number)) Intent.ACTION_CALL else Intent.ACTION_DIAL
        return Intent(action, uri).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    }

    /**
     * Calls [contact] now: directly when allowed, otherwise the dialer opens with the number
     * so one tap calls. Says honestly which one happened.
     */
    fun placeCall(context: Context, contact: ContactLookup.PhoneContact): Result {
        val direct = hasCallPermission(context) && !isEmergency(contact.number)
        return try {
            context.startActivity(callIntent(contact.number, direct))
            when {
                direct -> Result.Done("Calling ${contact.name}…")
                isEmergency(contact.number) -> Result.Done("Opened the dialer with ${contact.number} — tap call.")
                else -> Result.Done("Opened the dialer for ${contact.name} — tap call.", askDirectCalls = true)
            }
        } catch (e: SecurityException) {
            Log.w(TAG, "Direct call refused; opening the dialer", e)
            dialInstead(context, contact)
        } catch (e: ActivityNotFoundException) {
            Result.Failed("No phone app on this device can make calls.")
        }
    }

    private fun dialInstead(context: Context, contact: ContactLookup.PhoneContact): Result = try {
        context.startActivity(callIntent(contact.number, direct = false))
        Result.Done("Opened the dialer for ${contact.name} — tap call.", askDirectCalls = true)
    } catch (e: ActivityNotFoundException) {
        Result.Failed("No phone app on this device can make calls.")
    }

    /** Opens the WhatsApp chat with [contact], where the user taps the call button. */
    fun openWhatsAppChat(context: Context, contact: ContactLookup.PhoneContact): Result {
        val intent = Intent(Intent.ACTION_VIEW, Uri.parse("https://wa.me/${contact.digits}"))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        for (pkg in listOf(WhatsAppCapture.WHATSAPP_PKG, WhatsAppCapture.WHATSAPP_BIZ_PKG)) {
            try {
                context.startActivity(Intent(intent).setPackage(pkg))
                return Result.Done("Opened your WhatsApp chat with ${contact.name} — tap the call button.")
            } catch (_: ActivityNotFoundException) {
                // try the next WhatsApp
            }
        }
        return Result.Failed("WhatsApp isn't installed on this phone.")
    }

    fun openApp(context: Context, app: AppEntry): Result {
        val intent = context.packageManager.getLaunchIntentForPackage(app.packageName)
            ?: return Result.Failed("${app.label} can't be opened from here.")
        return try {
            context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            Result.Done("Opened ${app.label}.")
        } catch (e: ActivityNotFoundException) {
            Result.Failed("${app.label} can't be opened from here.")
        } catch (e: SecurityException) {
            Result.Failed("${app.label} can't be opened from here.")
        }
    }

    /** Finds [name] among the phone's apps: opens the one match, or says what to do next. */
    fun findAndOpen(context: Context, name: String): Result {
        val matches = matchApps(launcherApps(context), name)
        return when (matches.size) {
            0 -> Result.NotInstalled("No app called “$name” on this phone.", name)
            1 -> openApp(context, matches.first())
            else -> Result.ChooseApp("Which one should I open?", matches)
        }
    }

    /** Play Store search for an app that isn't installed. */
    fun storeIntent(name: String): Intent =
        Intent(Intent.ACTION_VIEW, Uri.parse("market://search?q=" + Uri.encode(name) + "&c=apps"))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)

    fun openStore(context: Context, name: String) {
        try {
            context.startActivity(storeIntent(name))
        } catch (_: ActivityNotFoundException) {
            runCatching {
                context.startActivity(
                    Intent(Intent.ACTION_VIEW, Uri.parse("https://play.google.com/store/search?q=" + Uri.encode(name) + "&c=apps"))
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                )
            }
        }
    }

    // --- wake word with the app closed --------------------------------------------------

    /**
     * Background path: Android won't let a service start a call or an app silently, so post
     * a notification the user taps. Returns null when it was posted, or a short sentence to
     * say aloud when it couldn't be (no such contact, several matches, notifications off).
     */
    fun notifyToRun(context: Context, actionType: String, params: JsonObject): String? {
        val (title, intent) = when (actionType) {
            CALL -> {
                val request = parseCall(params) ?: return "I didn't catch who to call."
                if (!canPlaceCalls(context)) return "This device can't make phone calls."
                val contact = if (request.number != null) {
                    ContactLookup.PhoneContact(request.number, request.number, request.number.filter { it.isDigit() })
                } else {
                    if (!ContactLookup.hasPermission(context)) return "Open the app and allow contacts so I can find ${request.who}."
                    val matches = ContactLookup.find(context, request.who)
                    when (matches.size) {
                        0 -> return "I couldn't find ${request.who} in your contacts."
                        1 -> matches.first()
                        else -> return "You have more than one ${request.who}. Open the app and I'll ask which one."
                    }
                }
                if (request.viaWhatsApp) {
                    "Tap to open WhatsApp with ${contact.name}" to
                        Intent(Intent.ACTION_VIEW, Uri.parse("https://wa.me/${contact.digits}"))
                } else {
                    "Tap to call ${contact.name}" to callIntent(contact.number, hasCallPermission(context))
                }
            }
            OPEN_APP -> {
                val name = parseApp(params) ?: return "I didn't catch which app."
                val matches = matchApps(launcherApps(context), name)
                val app = when (matches.size) {
                    0 -> return "I couldn't find $name on this phone."
                    1 -> matches.first()
                    else -> return "More than one app matches $name. Open Raghvi and I'll ask which one."
                }
                val launch = context.packageManager.getLaunchIntentForPackage(app.packageName)
                    ?: return "I couldn't open ${app.label}."
                "Tap to open ${app.label}" to launch
            }
            else -> return "I can't do that from here."
        }
        val manager = NotificationManagerCompat.from(context)
        if (!manager.areNotificationsEnabled()) return "Notifications are off, so I couldn't show it. Open the app and ask me again."
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            context.getSystemService(NotificationManager::class.java)?.createNotificationChannel(
                NotificationChannel(CHANNEL_ID, "Actions from Raghvi", NotificationManager.IMPORTANCE_HIGH)
            )
        }
        val id = title.hashCode()
        val pending = PendingIntent.getActivity(
            context, id, intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val notification = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_menu_call)
            .setContentTitle(title)
            .setContentIntent(pending)
            .setAutoCancel(true)
            .setPriority(NotificationCompat.PRIORITY_HIGH)
            .build()
        return try {
            manager.notify(id, notification)
            null
        } catch (e: SecurityException) {
            Log.w(TAG, "Notification permission missing", e)
            "Notifications are off, so I couldn't show it. Open the app and ask me again."
        }
    }
}
