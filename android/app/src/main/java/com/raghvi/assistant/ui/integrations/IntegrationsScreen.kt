package com.raghvi.assistant.ui.integrations

import com.raghvi.assistant.ui.theme.Sizes
import com.raghvi.assistant.ui.theme.Spacing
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
import androidx.compose.foundation.layout.size
import androidx.compose.material3.AlertDialog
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
import androidx.compose.material3.TextButton
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleResumeEffect
import com.raghvi.assistant.network.ApiClient
import com.raghvi.assistant.network.ConnectedAccount
import com.raghvi.assistant.network.friendlyError
import kotlinx.coroutines.launch

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun IntegrationsScreen(onNavigateBack: () -> Unit = {}) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current

    var accountsState by remember { mutableStateOf<AccountsState>(AccountsState.Loading) }
    var statusMessage by remember { mutableStateOf<String?>(null) }
    var isBusy by remember { mutableStateOf(false) }
    var pendingDisconnect by remember { mutableStateOf<ConnectedAccount?>(null) }

    suspend fun refreshAccounts() {
        val result = runCatching { ApiClient.authApi.getConnectedAccounts() }
        result.exceptionOrNull()?.let {
            statusMessage = friendlyError(it, "We couldn't load your connected accounts.")
        }
        accountsState = accountsAfterRefresh(accountsState, result) {
            friendlyError(it, "We couldn't load your connected accounts.")
        }
    }

    fun startGoogleSignIn() {
        scope.launch {
            try {
                val auth = ApiClient.authApi.getGoogleOAuthAuthorizeUrl()
                if (!auth.configured) {
                    statusMessage = "Google sign-in isn't set up on the server yet."
                    return@launch
                }
                context.startActivity(
                    Intent(Intent.ACTION_VIEW, Uri.parse(auth.authorization_url))
                        .apply { addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) }
                )
            } catch (e: Exception) {
                statusMessage = friendlyError(e, "We couldn't open Google sign-in. Please try again.")
            }
        }
    }

    // Google sign-in finishes in the browser, so re-read the backend every time the user
    // comes back to this screen; the list only ever shows what the backend holds.
    LifecycleResumeEffect(Unit) {
        scope.launch { refreshAccounts() }
        onPauseOrDispose { }
    }

    pendingDisconnect?.let { account ->
        AlertDialog(
            onDismissRequest = { pendingDisconnect = null },
            title = { Text("Disconnect ${account.identifier.ifBlank { account.account_label }}?") },
            text = { Text("Raghvi will stop reading and sending email from this account.") },
            confirmButton = {
                TextButton(onClick = {
                    pendingDisconnect = null
                    scope.launch {
                        isBusy = true
                        try {
                            ApiClient.authApi.disconnectConnectedAccount(account.id)
                            statusMessage = "Disconnected ${account.identifier.ifBlank { account.account_label }}."
                        } catch (e: Exception) {
                            statusMessage = friendlyError(e, "We couldn't disconnect that account.")
                        } finally {
                            refreshAccounts()
                            isBusy = false
                        }
                    }
                }) { Text("Disconnect") }
            },
            dismissButton = {
                TextButton(onClick = { pendingDisconnect = null }) { Text("Cancel") }
            }
        )
    }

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
                .padding(Spacing.lg)
                .verticalScroll(rememberScrollState())
        ) {
            Text("Connected accounts", style = MaterialTheme.typography.titleMedium)
            Spacer(Modifier.height(Spacing.sm))
            when (val state = accountsState) {
                AccountsState.Loading -> CircularProgressIndicator(modifier = Modifier.size(Sizes.iconLg))
                is AccountsState.Failed -> Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        state.message,
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.error,
                        modifier = Modifier.weight(1f)
                    )
                    TextButton(onClick = {
                        accountsState = AccountsState.Loading
                        scope.launch { refreshAccounts() }
                    }) { Text("Retry") }
                }
                is AccountsState.Loaded -> if (state.accounts.isEmpty()) {
                    Text(
                        "No accounts connected yet.",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                } else {
                    state.accounts.forEach { account ->
                        Card(
                            modifier = Modifier.fillMaxWidth().padding(vertical = Spacing.xs),
                            colors = CardDefaults.cardColors(
                                containerColor = MaterialTheme.colorScheme.surfaceContainerHigh
                            )
                        ) {
                            Row(
                                modifier = Modifier.padding(start = Spacing.md, top = Spacing.sm, bottom = Spacing.sm),
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Column(Modifier.weight(1f)) {
                                    Text(
                                        account.identifier.ifBlank { account.account_label },
                                        style = MaterialTheme.typography.bodyLarge
                                    )
                                    Text(
                                        "${account.account_label} · ${accountStatusLabel(account)}",
                                        style = MaterialTheme.typography.bodySmall,
                                        color = if (account.is_active && account.needs_reauth)
                                            MaterialTheme.colorScheme.error
                                        else MaterialTheme.colorScheme.onSurfaceVariant
                                    )
                                }
                                TextButton(
                                    onClick = { pendingDisconnect = account },
                                    enabled = !isBusy
                                ) {
                                    Text("Disconnect", color = MaterialTheme.colorScheme.error)
                                }
                            }
                        }
                    }
                }
            }

            Spacer(Modifier.height(20.dp))

            when (val google = googleRowState(accountsState)) {
                GoogleRowState.Checking, GoogleRowState.CouldNotCheck -> IntegrationRow(
                    title = "Google Workspace (Gmail & Meet)",
                    subtitle = if (google == GoogleRowState.Checking) "Checking your Google connection…"
                    else "We couldn't check your Google connection.",
                    actionLabel = "Connect",
                    // Unknown state: never offer "Connect" as if nothing were connected.
                    enabled = false,
                    onAction = {}
                )
                GoogleRowState.NotConnected -> IntegrationRow(
                    title = "Google Workspace (Gmail & Meet)",
                    subtitle = "Link your Google account for email sync and meeting scheduling.",
                    actionLabel = "Connect",
                    enabled = !isBusy,
                    onAction = ::startGoogleSignIn
                )
                is GoogleRowState.NeedsReconnect -> IntegrationRow(
                    title = "Google Workspace (Gmail & Meet)",
                    subtitle = "Raghvi can't reach ${google.emails.joinToString(", ")} any more. " +
                        "Reconnect to keep your email and calendar working.",
                    actionLabel = "Reconnect",
                    enabled = !isBusy,
                    onAction = ::startGoogleSignIn
                )
                is GoogleRowState.Connected -> IntegrationRow(
                    title = "Google Workspace (Gmail & Meet)",
                    subtitle = "Connected as ${google.emails.joinToString(", ")}. " +
                        "Reconnect if Raghvi loses access, or to add another account.",
                    actionLabel = "Reconnect",
                    enabled = !isBusy,
                    primary = false,
                    onAction = ::startGoogleSignIn
                )
            }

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
                            statusMessage = syncSummary(ApiClient.authApi.syncAllConnectedAccounts())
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
                Spacer(Modifier.height(Spacing.lg))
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
        modifier = Modifier.fillMaxWidth().padding(vertical = Spacing.sm),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(modifier = Modifier.weight(1f).padding(end = Spacing.md)) {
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
