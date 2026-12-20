package com.raghvi.assistant.ui.settings

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.ui.unit.dp
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.draw.clip
import androidx.compose.ui.Alignment
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.clickable
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.automirrored.filled.Logout
import androidx.compose.material.icons.filled.Link
import androidx.compose.material.icons.filled.Security
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.Star
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.compose.LifecycleResumeEffect
import com.raghvi.assistant.network.ApiClient
import com.raghvi.assistant.network.UserProfile
import com.raghvi.assistant.ui.components.RaghviBottomBar
import com.raghvi.assistant.ui.components.RaghviCard
import com.raghvi.assistant.ui.components.RaghviListRow
import com.raghvi.assistant.ui.components.RaghviTab
import com.raghvi.assistant.ui.theme.Spacing

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsScreen(
    onNavigateToTab: (String) -> Unit,
    onOpenAccount: () -> Unit,
    onOpenConnectedAccounts: () -> Unit,
    onOpenPermissions: () -> Unit,
    onOpenPremium: () -> Unit,
    onLogout: () -> Unit
) {
    val context = LocalContext.current
    var profile by remember { mutableStateOf<UserProfile?>(null) }
    var profileFailed by remember { mutableStateOf(false) }
    var showLogoutDialog by remember { mutableStateOf(false) }
    var resumes by remember { mutableIntStateOf(0) }
    LifecycleResumeEffect(Unit) {
        resumes++
        onPauseOrDispose { }
    }
    LaunchedEffect(Unit) {
        runCatching { ApiClient.authApi.getMe() }
            .onSuccess { profile = it }
            .onFailure { profileFailed = true }
    }
    val permissionSummary = remember(resumes) {
        permissionsSummary(permissionRows(readDevicePermissions(context)))
    }

    Scaffold(
        topBar = { TopAppBar(title = { Text("Settings") }) },
        bottomBar = {
            RaghviBottomBar(currentDestination = RaghviTab.SETTINGS.destination, onNavigate = onNavigateToTab)
        }
    ) { padding ->
        LazyColumn(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding),
            contentPadding = PaddingValues(Spacing.screen),
            verticalArrangement = Arrangement.spacedBy(Spacing.lg)
        ) {
            item(key = "profile") {
                RaghviCard(padded = false) {
                    ProfileHeader(
                        name = profile?.let { it.name?.takeIf(String::isNotBlank) ?: it.username },
                        email = profile?.email,
                        failed = profileFailed,
                        onClick = onOpenAccount
                    )
                }
            }
            item(key = "main") {
                RaghviCard(padded = false) {
                    RaghviListRow(
                        title = "Connected accounts",
                        supporting = "Google calendar and email",
                        icon = Icons.Filled.Link,
                        onClick = onOpenConnectedAccounts,
                        trailing = { Chevron() }
                    )
                    HorizontalDivider()
                    RaghviListRow(
                        title = "Permissions",
                        supporting = permissionSummary,
                        icon = Icons.Filled.Security,
                        onClick = onOpenPermissions,
                        trailing = { Chevron() }
                    )
                    HorizontalDivider()
                    RaghviListRow(
                        title = "Premium",
                        supporting = "Plans and billing",
                        icon = Icons.Filled.Star,
                        onClick = onOpenPremium,
                        trailing = { Chevron() }
                    )
                }
            }
            item(key = "logout") {
                RaghviCard(padded = false) {
                    RaghviListRow(
                        title = "Log out",
                        icon = Icons.AutoMirrored.Filled.Logout,
                        onClick = { showLogoutDialog = true }
                    )
                }
            }
        }
    }

    if (showLogoutDialog) {
        AlertDialog(
            onDismissRequest = { showLogoutDialog = false },
            title = { Text("Log out?") },
            text = { Text("You'll need to sign in again to talk to Raghvi on this phone.") },
            confirmButton = {
                TextButton(onClick = {
                    showLogoutDialog = false
                    onLogout()
                }) { Text("Log out") }
            },
            dismissButton = {
                TextButton(onClick = { showLogoutDialog = false }) { Text("Cancel") }
            }
        )
    }
}

/** The signed-in person at the top of Settings; opens profile, voice and privacy. */
@Composable
private fun ProfileHeader(name: String?, email: String?, failed: Boolean, onClick: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(horizontal = Spacing.screen, vertical = Spacing.lg),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(Spacing.lg)
    ) {
        Box(
            modifier = Modifier
                .size(48.dp)
                .clip(CircleShape)
                .background(MaterialTheme.colorScheme.primaryContainer),
            contentAlignment = Alignment.Center
        ) {
            val initial = name?.trim()?.firstOrNull()?.uppercaseChar()
            if (initial != null) {
                Text(
                    initial.toString(),
                    style = MaterialTheme.typography.titleLarge,
                    color = MaterialTheme.colorScheme.onPrimaryContainer
                )
            } else {
                Icon(
                    Icons.Filled.Person,
                    contentDescription = null,
                    tint = MaterialTheme.colorScheme.onPrimaryContainer
                )
            }
        }
        Column(modifier = Modifier.weight(1f)) {
            Text(
                name ?: "Your account",
                style = MaterialTheme.typography.titleMedium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
            Text(
                when {
                    email != null -> email
                    failed -> "Couldn't load your details"
                    else -> "Profile, voice and privacy"
                },
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        }
        Chevron()
    }
}

@Composable
private fun Chevron() {
    Icon(
        Icons.AutoMirrored.Filled.KeyboardArrowRight,
        contentDescription = null,
        tint = MaterialTheme.colorScheme.onSurfaceVariant
    )
}
