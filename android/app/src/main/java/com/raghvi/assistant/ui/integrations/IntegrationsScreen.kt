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
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.Chat
import androidx.compose.material.icons.filled.AccountCircle
import androidx.compose.material.icons.filled.AlternateEmail
import androidx.compose.material.icons.filled.LinkOff
import androidx.compose.material.icons.filled.Mail
import androidx.compose.material.icons.filled.Sync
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
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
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
                        AccountRow(
                            account = account,
                            enabled = !isBusy,
                            onDisconnect = { pendingDisconnect = account }
                        )
                    }
                }
            }

            Spacer(Modifier.height(Spacing.xl))
            Text("Services", style = MaterialTheme.typography.titleMedium)
            Spacer(Modifier.height(Spacing.sm))

            val googleTitle = "Google Workspace"
            when (val google = googleRowState(accountsState)) {
                GoogleRowState.Checking, GoogleRowState.CouldNotCheck -> IntegrationRow(
                    icon = Icons.Default.Mail,
                    title = googleTitle,
                    status = if (google == GoogleRowState.Checking) "Checking…" else "Couldn't check",
                    subtitle = "Gmail, Calendar and Meet.",
                    actionLabel = "Connect",
                    // Unknown state: never offer "Connect" as if nothing were connected.
                    enabled = false,
                    onAction = {}
                )
                GoogleRowState.NotConnected -> IntegrationRow(
                    icon = Icons.Default.Mail,
                    title = googleTitle,
                    status = "Not connected",
                    subtitle = "Link your Google account for email, calendar and meeting scheduling.",
                    actionLabel = "Connect",
                    enabled = !isBusy,
                    onAction = ::startGoogleSignIn
                )
                is GoogleRowState.NeedsReconnect -> IntegrationRow(
                    icon = Icons.Default.Mail,
                    title = googleTitle,
                    status = "Reconnect needed",
                    warning = true,
                    subtitle = "Raghvi lost access to " +
                        (if (google.emails.size == 1) "this account" else "${google.emails.size} accounts") +
                        ". Reconnect to keep email and calendar working.",
                    actionLabel = "Reconnect",
                    enabled = !isBusy,
                    onAction = ::startGoogleSignIn
                )
                is GoogleRowState.Connected -> IntegrationRow(
                    icon = Icons.Default.Mail,
                    title = googleTitle,
                    status = "Connected",
                    subtitle = "Gmail, Calendar and Meet. Reconnect if Raghvi loses access, " +
                        "or to add another account.",
                    actionLabel = "Reconnect",
                    enabled = !isBusy,
                    primary = false,
                    onAction = ::startGoogleSignIn
                )
            }

            IntegrationRow(
                icon = Icons.Default.AlternateEmail,
                title = "Outlook",
                status = "Coming soon",
                subtitle = "Microsoft email sync is on the way.",
                actionLabel = "Connect",
                enabled = false,
                onAction = {}
            )

            IntegrationRow(
                icon = Icons.AutoMirrored.Filled.Chat,
                title = "WhatsApp messages",
                subtitle = "Let Raghvi read incoming WhatsApp notifications to suggest replies.",
                actionLabel = "Open settings",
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
                icon = Icons.Default.Sync,
                title = "Email inbox",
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

/** One connected account: its address on a single line, its state, and Disconnect. */
@Composable
private fun AccountRow(account: ConnectedAccount, enabled: Boolean, onDisconnect: () -> Unit) {
    val needsReconnect = account.is_active && account.needs_reauth
    Card(
        modifier = Modifier.fillMaxWidth().padding(vertical = Spacing.xs),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh
        )
    ) {
        Row(
            modifier = Modifier.padding(start = Spacing.lg, top = Spacing.sm, bottom = Spacing.sm),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Icon(
                Icons.Default.AccountCircle,
                contentDescription = null,
                tint = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.size(Sizes.avatar)
            )
            Spacer(Modifier.width(Spacing.md))
            Column(Modifier.weight(1f)) {
                Text(
                    account.identifier.ifBlank { account.account_label },
                    style = MaterialTheme.typography.bodyLarge,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
                Text(
                    "${account.account_label} · ${accountStatusLabel(account)}",
                    style = MaterialTheme.typography.bodySmall,
                    color = if (needsReconnect) MaterialTheme.colorScheme.error
                    else MaterialTheme.colorScheme.onSurfaceVariant,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
            }
            IconButton(onClick = onDisconnect, enabled = enabled) {
                Icon(
                    Icons.Default.LinkOff,
                    contentDescription = "Disconnect ${account.identifier.ifBlank { account.account_label }}",
                    tint = MaterialTheme.colorScheme.error
                )
            }
        }
    }
}

/**
 * One service: icon, name and state on top, what it does below at full width, and its
 * button at the bottom right, so long text never squeezes the button or wraps it.
 */
@Composable
private fun IntegrationRow(
    icon: ImageVector,
    title: String,
    subtitle: String,
    actionLabel: String,
    enabled: Boolean,
    status: String? = null,
    warning: Boolean = false,
    primary: Boolean = true,
    onAction: () -> Unit
) {
    Card(
        modifier = Modifier.fillMaxWidth().padding(vertical = Spacing.xs),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.surfaceContainerLow
        )
    ) {
        Column(modifier = Modifier.padding(Spacing.card)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(
                    icon,
                    contentDescription = null,
                    tint = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.size(Sizes.iconLg)
                )
                Spacer(Modifier.width(Spacing.md))
                Text(
                    title,
                    style = MaterialTheme.typography.titleSmall,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f)
                )
                status?.let {
                    Spacer(Modifier.width(Spacing.sm))
                    Text(
                        it,
                        style = MaterialTheme.typography.labelMedium,
                        color = if (warning) MaterialTheme.colorScheme.error
                        else MaterialTheme.colorScheme.onSurfaceVariant,
                        maxLines = 1
                    )
                }
            }
            Spacer(Modifier.height(Spacing.sm))
            Text(
                subtitle,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            Spacer(Modifier.height(Spacing.md))
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                if (primary) {
                    Button(onClick = onAction, enabled = enabled) { Text(actionLabel, maxLines = 1) }
                } else {
                    OutlinedButton(onClick = onAction, enabled = enabled) {
                        Text(actionLabel, maxLines = 1)
                    }
                }
            }
        }
    }
}
