package com.raghvi.assistant.ui.integrations

import android.content.Intent
import android.net.Uri
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.raghvi.assistant.network.ApiClient
import com.raghvi.assistant.network.ConnectedAccount
import com.raghvi.assistant.network.friendlyError
import kotlinx.coroutines.launch

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun IntegrationsScreen(onNavigateBack: () -> Unit = {}) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current

    var accounts by remember { mutableStateOf<List<ConnectedAccount>>(emptyList()) }
    var statusMessage by remember { mutableStateOf<String?>(null) }
    var isBusy by remember { mutableStateOf(false) }

    suspend fun refreshAccounts() {
        try {
            accounts = ApiClient.authApi.getConnectedAccounts()
        } catch (e: Exception) {
            statusMessage = friendlyError(e, "We couldn't load your connected accounts.")
        }
    }

    LaunchedEffect(Unit) { refreshAccounts() }

    Scaffold(
        topBar = {
            androidx.compose.material3.TopAppBar(
                title = { Text("Integrations") },
                navigationIcon = {
                    IconButton(onClick = onNavigateBack) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back")
                    }
                }
            )
        }
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .padding(16.dp)
                .verticalScroll(rememberScrollState())
        ) {
            Text("Connected accounts", style = MaterialTheme.typography.titleMedium)
            Spacer(Modifier.height(8.dp))
            if (accounts.isEmpty()) {
                Text(
                    "No accounts connected yet. Connect Gmail below.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            } else {
                accounts.forEach { account ->
                    Card(
                        modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
                        colors = CardDefaults.cardColors(
                            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh
                        )
                    ) {
                        Column(Modifier.padding(12.dp)) {
                            Text(account.account_label, style = MaterialTheme.typography.bodyLarge)
                            account.email_address?.let {
                                Text(it, style = MaterialTheme.typography.bodySmall)
                            }
                            Text(
                                if (account.is_active) "Active" else "Inactive",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                    }
                }
            }

            Spacer(Modifier.height(20.dp))

            IntegrationRow(
                title = "Google Workspace (Gmail & Meet)",
                subtitle = "Link your Google account for email sync and meeting scheduling.",
                actionLabel = "Connect",
                enabled = !isBusy,
                onAction = {
                    scope.launch {
                        try {
                            val auth = ApiClient.authApi.getGoogleOAuthAuthorizeUrl()
                            context.startActivity(
                                Intent(Intent.ACTION_VIEW, Uri.parse(auth.authorization_url))
                                    .apply { addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) }
                            )
                        } catch (e: Exception) {
                            statusMessage = "We couldn't open Google sign-in. Please try again."
                        }
                    }
                }
            )

            IntegrationRow(
                title = "Outlook",
                subtitle = "Microsoft email sync is coming soon.",
                actionLabel = "Coming soon",
                enabled = false,
                onAction = {}
            )

            IntegrationRow(
                title = "WhatsApp message sync",
                subtitle = "Allow Raghvi to read incoming WhatsApp notifications for reply suggestions.",
                actionLabel = "Permissions",
                enabled = !isBusy,
                primary = false,
                onAction = {
                    try {
                        context.startActivity(
                            Intent("android.settings.ACTION_NOTIFICATION_LISTENER_SETTINGS")
                                .apply { addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) }
                        )
                    } catch (e: Exception) {
                        statusMessage = "We couldn't open notification settings on this device."
                    }
                }
            )

            IntegrationRow(
                title = "Sync email inbox",
                subtitle = "Fetch the latest messages from your connected accounts.",
                actionLabel = "Sync now",
                enabled = !isBusy,
                primary = false,
                onAction = {
                    scope.launch {
                        isBusy = true
                        try {
                            val results = ApiClient.authApi.syncAllConnectedAccounts()
                            val total = results.sumOf { it.new_messages_count }
                            statusMessage = "Sync complete — $total new messages."
                            refreshAccounts()
                        } catch (e: Exception) {
                            statusMessage = friendlyError(e, "We couldn't sync your email right now.")
                        } finally {
                            isBusy = false
                        }
                    }
                }
            )

            statusMessage?.let {
                Spacer(Modifier.height(16.dp))
                Text(it, style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}

@Composable
private fun IntegrationRow(
    title: String,
    subtitle: String,
    actionLabel: String,
    enabled: Boolean,
    primary: Boolean = true,
    onAction: () -> Unit
) {
    Row(
        modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
            Text(title, style = MaterialTheme.typography.bodyLarge)
            Text(
                subtitle,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
        if (primary) {
            Button(onClick = onAction, enabled = enabled) { Text(actionLabel) }
        } else {
            OutlinedButton(onClick = onAction, enabled = enabled) { Text(actionLabel) }
        }
    }
}
