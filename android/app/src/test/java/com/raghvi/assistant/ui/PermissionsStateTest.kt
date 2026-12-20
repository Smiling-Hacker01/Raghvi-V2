package com.raghvi.assistant.ui

import com.raghvi.assistant.ui.settings.DevicePermissions
import com.raghvi.assistant.ui.settings.Grant
import com.raghvi.assistant.ui.settings.PermissionAction
import com.raghvi.assistant.ui.settings.PermissionKind
import com.raghvi.assistant.ui.settings.permissionRows
import com.raghvi.assistant.ui.settings.permissionsSummary
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PermissionsStateTest {
    private fun device(
        mic: Boolean = false,
        notifications: Boolean = false,
        listener: Boolean = false,
        runtime: Boolean = true,
        micDenied: Boolean = false,
        notificationsDenied: Boolean = false,
        contacts: Boolean = false,
        contactsDenied: Boolean = false
    ) = DevicePermissions(mic, notifications, listener, runtime, micDenied, notificationsDenied, contacts, contactsDenied)

    private fun row(d: DevicePermissions, kind: PermissionKind) = permissionRows(d).single { it.kind == kind }

    @Test
    fun `granted permissions offer no action`() {
        val rows = permissionRows(device(mic = true, notifications = true, listener = true, contacts = true))
        rows.forEach {
            assertEquals(Grant.GRANTED, it.grant)
            assertNull(it.action)
        }
        assertEquals("All allowed", permissionsSummary(rows))
    }

    @Test
    fun `missing microphone is asked for, then sent to settings once refused`() {
        assertEquals(PermissionAction.ASK, row(device(), PermissionKind.MICROPHONE).action)
        assertEquals(
            PermissionAction.OPEN_APP_SETTINGS,
            row(device(micDenied = true), PermissionKind.MICROPHONE).action
        )
    }

    @Test
    fun `notifications are asked for only where Android allows asking`() {
        assertEquals(PermissionAction.ASK, row(device(runtime = true), PermissionKind.NOTIFICATIONS).action)
        assertEquals(
            PermissionAction.OPEN_NOTIFICATION_SETTINGS,
            row(device(runtime = false), PermissionKind.NOTIFICATIONS).action
        )
        assertEquals(
            PermissionAction.OPEN_NOTIFICATION_SETTINGS,
            row(device(notificationsDenied = true), PermissionKind.NOTIFICATIONS).action
        )
    }

    @Test
    fun `whatsApp access always goes to the system switch`() {
        val whatsApp = row(device(), PermissionKind.WHATSAPP_ACCESS)
        assertEquals(Grant.MISSING, whatsApp.grant)
        assertEquals(PermissionAction.OPEN_LISTENER_SETTINGS, whatsApp.action)
    }

    @Test
    fun `summary counts what is allowed`() {
        assertEquals("1 of 4 allowed", permissionsSummary(permissionRows(device(mic = true))))
        assertEquals("0 of 4 allowed", permissionsSummary(permissionRows(device())))
    }

    @Test
    fun `contacts are asked for, then sent to settings once refused`() {
        assertEquals(PermissionAction.ASK, row(device(), PermissionKind.CONTACTS).action)
        assertEquals(
            PermissionAction.OPEN_APP_SETTINGS,
            row(device(contactsDenied = true), PermissionKind.CONTACTS).action
        )
        assertNull(row(device(contacts = true), PermissionKind.CONTACTS).action)
    }
}
