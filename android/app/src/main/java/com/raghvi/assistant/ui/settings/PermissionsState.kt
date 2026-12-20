package com.raghvi.assistant.ui.settings

enum class PermissionKind { MICROPHONE, NOTIFICATIONS, WHATSAPP_ACCESS, CONTACTS }

enum class Grant { GRANTED, MISSING }

/** What the user can do about a missing permission. */
enum class PermissionAction { ASK, OPEN_APP_SETTINGS, OPEN_NOTIFICATION_SETTINGS, OPEN_LISTENER_SETTINGS }

data class PermissionRow(
    val kind: PermissionKind,
    val title: String,
    val purpose: String,
    val grant: Grant,
    val action: PermissionAction?
)

/** What the device reports right now. Read fresh every time the screen comes back to front. */
data class DevicePermissions(
    val microphone: Boolean,
    val notificationsEnabled: Boolean,
    val whatsAppListener: Boolean,
    /** Android 13+ asks for notifications at runtime; older versions only have the system toggle. */
    val notificationsAreRuntime: Boolean,
    /** The user already said no to the in-app prompt, so asking again would do nothing. */
    val microphoneDenied: Boolean = false,
    val notificationsDenied: Boolean = false,
    val contacts: Boolean = false,
    val contactsDenied: Boolean = false
)

fun permissionRows(device: DevicePermissions): List<PermissionRow> = listOf(
    PermissionRow(
        kind = PermissionKind.MICROPHONE,
        title = "Microphone",
        purpose = "Talk to Raghvi and use voice replies.",
        grant = grant(device.microphone),
        action = when {
            device.microphone -> null
            device.microphoneDenied -> PermissionAction.OPEN_APP_SETTINGS
            else -> PermissionAction.ASK
        }
    ),
    PermissionRow(
        kind = PermissionKind.NOTIFICATIONS,
        title = "Notifications",
        purpose = "Reminders, briefings and messages from Raghvi.",
        grant = grant(device.notificationsEnabled),
        action = when {
            device.notificationsEnabled -> null
            device.notificationsAreRuntime && !device.notificationsDenied -> PermissionAction.ASK
            else -> PermissionAction.OPEN_NOTIFICATION_SETTINGS
        }
    ),
    PermissionRow(
        kind = PermissionKind.WHATSAPP_ACCESS,
        title = "WhatsApp notification access",
        purpose = "Lets Raghvi read incoming WhatsApp messages and reply to them for you.",
        grant = grant(device.whatsAppListener),
        // Android has no prompt for this one: the user switches it on in system settings.
        action = if (device.whatsAppListener) null else PermissionAction.OPEN_LISTENER_SETTINGS
    ),
    PermissionRow(
        kind = PermissionKind.CONTACTS,
        title = "Contacts",
        purpose = "Finds the right WhatsApp chat when you say a name, and asks which one if " +
            "several contacts share it. Your contacts stay on this phone.",
        grant = grant(device.contacts),
        action = when {
            device.contacts -> null
            device.contactsDenied -> PermissionAction.OPEN_APP_SETTINGS
            else -> PermissionAction.ASK
        }
    )
)

fun permissionsSummary(rows: List<PermissionRow>): String {
    val granted = rows.count { it.grant == Grant.GRANTED }
    return if (granted == rows.size) "All allowed" else "$granted of ${rows.size} allowed"
}

private fun grant(on: Boolean) = if (on) Grant.GRANTED else Grant.MISSING
