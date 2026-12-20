package com.raghvi.assistant.ui.settings

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.widget.Toast
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.ErrorOutline
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.LifecycleResumeEffect
import com.raghvi.assistant.ui.components.RaghviCard
import com.raghvi.assistant.ui.theme.RaghviTheme
import com.raghvi.assistant.ui.theme.Sizes
import com.raghvi.assistant.ui.theme.Spacing

/** Reads what the system says right now; nothing is cached, so the screen can't go stale. */
fun readDevicePermissions(
    context: Context,
    microphoneDenied: Boolean = false,
    notificationsDenied: Boolean = false,
    contactsDenied: Boolean = false
) = DevicePermissions(
    microphone = ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) ==
        PackageManager.PERMISSION_GRANTED,
    notificationsEnabled = NotificationManagerCompat.from(context).areNotificationsEnabled(),
    whatsAppListener = NotificationManagerCompat.getEnabledListenerPackages(context)
        .contains(context.packageName),
    notificationsAreRuntime = Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU,
    microphoneDenied = microphoneDenied,
    notificationsDenied = notificationsDenied,
    contacts = ContextCompat.checkSelfPermission(context, Manifest.permission.READ_CONTACTS) ==
        PackageManager.PERMISSION_GRANTED,
    contactsDenied = contactsDenied
)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PermissionsScreen(onNavigateBack: () -> Unit) {
    val context = LocalContext.current
    var micDenied by rememberSaveable { mutableStateOf(false) }
    var notificationsDenied by rememberSaveable { mutableStateOf(false) }
    var contactsDenied by rememberSaveable { mutableStateOf(false) }
    // Bumped on every resume, so coming back from system settings re-reads the real state.
    var resumes by remember { mutableIntStateOf(0) }
    LifecycleResumeEffect(Unit) {
        resumes++
        onPauseOrDispose { }
    }

    val micLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        micDenied = !granted
        resumes++
    }
    val notificationLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        notificationsDenied = !granted
        resumes++
    }

    val contactsLauncher = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        contactsDenied = !granted
        resumes++
    }

    val rows = remember(resumes, micDenied, notificationsDenied, contactsDenied) {
        permissionRows(readDevicePermissions(context, micDenied, notificationsDenied, contactsDenied))
    }

    fun act(row: PermissionRow) {
        when (row.action) {
            PermissionAction.ASK -> when (row.kind) {
                PermissionKind.MICROPHONE -> micLauncher.launch(Manifest.permission.RECORD_AUDIO)
                PermissionKind.NOTIFICATIONS -> if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    notificationLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                }
                PermissionKind.WHATSAPP_ACCESS -> Unit
                PermissionKind.CONTACTS -> contactsLauncher.launch(Manifest.permission.READ_CONTACTS)
            }
            PermissionAction.OPEN_APP_SETTINGS -> openSettings(
                context,
                Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", context.packageName, null))
            )
            PermissionAction.OPEN_NOTIFICATION_SETTINGS -> openSettings(
                context,
                Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                    .putExtra(Settings.EXTRA_APP_PACKAGE, context.packageName)
            )
            PermissionAction.OPEN_LISTENER_SETTINGS -> openSettings(
                context,
                Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)
            )
            null -> Unit
        }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Permissions") },
                navigationIcon = {
                    IconButton(onClick = onNavigateBack) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back")
                    }
                }
            )
        }
    ) { padding ->
        LazyColumn(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding),
            contentPadding = PaddingValues(Spacing.screen),
            verticalArrangement = Arrangement.spacedBy(Spacing.md)
        ) {
            item {
                Text(
                    "Raghvi only uses what you allow here. You can change any of these in Android settings at any time.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
            items(rows, key = { it.kind }) { row -> PermissionCard(row) { act(row) } }
        }
    }
}

@Composable
private fun PermissionCard(row: PermissionRow, onAction: () -> Unit) {
    val granted = row.grant == Grant.GRANTED
    RaghviCard {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Spacing.md)) {
            Icon(
                if (granted) Icons.Filled.CheckCircle else Icons.Filled.ErrorOutline,
                contentDescription = null,
                tint = if (granted) RaghviTheme.colors.success else MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.size(Sizes.iconLg)
            )
            Column(modifier = Modifier.weight(1f)) {
                Text(row.title, style = MaterialTheme.typography.titleSmall)
                Text(
                    if (granted) "Allowed" else "Not allowed",
                    style = MaterialTheme.typography.labelMedium,
                    color = if (granted) RaghviTheme.colors.success else MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
        }
        Text(row.purpose, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        row.action?.let { action ->
            OutlinedButton(onClick = onAction) {
                Text(if (action == PermissionAction.ASK) "Allow" else "Open settings")
            }
        }
    }
}

private fun openSettings(context: Context, intent: Intent) {
    try {
        context.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    } catch (e: ActivityNotFoundException) {
        Toast.makeText(context, "This phone doesn't offer that settings page.", Toast.LENGTH_LONG).show()
    }
}
