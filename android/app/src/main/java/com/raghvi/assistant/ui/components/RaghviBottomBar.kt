package com.raghvi.assistant.ui.components

import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AutoAwesome
import androidx.compose.material.icons.filled.ChatBubble
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Today
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector

/** The four top-level places. Everything else opens on top of one of them, with a back arrow. */
enum class RaghviTab(val destination: String, val label: String, val icon: ImageVector) {
    CHAT("chat", "Chat", Icons.Filled.ChatBubble),
    TODAY("today", "Today", Icons.Filled.Today),
    MEMORIES("memories", "Memories", Icons.Filled.AutoAwesome),
    SETTINGS("settings", "Settings", Icons.Filled.Settings)
}

@Composable
fun RaghviBottomBar(
    currentDestination: String,
    onNavigate: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    NavigationBar(
        modifier = modifier,
        containerColor = MaterialTheme.colorScheme.surfaceContainer,
        contentColor = MaterialTheme.colorScheme.onSurface
    ) {
        RaghviTab.entries.forEach { tab ->
            NavigationBarItem(
                selected = currentDestination == tab.destination,
                onClick = {
                    if (currentDestination != tab.destination) onNavigate(tab.destination)
                },
                // The label already names the tab, so the icon stays silent for screen readers.
                icon = { Icon(tab.icon, contentDescription = null) },
                label = { Text(tab.label) },
                colors = NavigationBarItemDefaults.colors(
                    selectedIconColor = MaterialTheme.colorScheme.onPrimaryContainer,
                    selectedTextColor = MaterialTheme.colorScheme.primary,
                    indicatorColor = MaterialTheme.colorScheme.primaryContainer,
                    unselectedIconColor = MaterialTheme.colorScheme.onSurfaceVariant,
                    unselectedTextColor = MaterialTheme.colorScheme.onSurfaceVariant
                )
            )
        }
    }
}
