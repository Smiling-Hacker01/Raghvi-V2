package com.raghvi.assistant.ui.memories

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.CloudOff
import androidx.compose.material.icons.filled.DeleteOutline
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.Psychology
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Badge
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextOverflow
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import androidx.lifecycle.viewmodel.compose.viewModel
import com.raghvi.assistant.network.MemoryItem
import com.raghvi.assistant.ui.components.RaghviBottomBar
import com.raghvi.assistant.ui.components.RaghviEmptyState
import com.raghvi.assistant.ui.components.RaghviTabs
import com.raghvi.assistant.ui.components.RaghviTopBar
import com.raghvi.assistant.ui.components.StatusBanner
import com.raghvi.assistant.ui.theme.Sizes
import com.raghvi.assistant.ui.theme.Spacing
import com.raghvi.assistant.ui.today.dueDate
import java.time.LocalDate
import java.time.ZoneId

/** Search shows once there is enough to search through. */
private const val SEARCH_FROM = 4

@OptIn(ExperimentalMaterial3Api::class, androidx.compose.foundation.ExperimentalFoundationApi::class)
@Composable
fun MemoriesScreen(
    onNavigateBack: () -> Unit = {},
    onNavigateToTab: ((String) -> Unit)? = null,
    viewModel: MemoriesViewModel = viewModel()
) {
    val uiState by viewModel.uiState.collectAsState()
    // Load whenever the screen comes into view, so things learned in chat show up.
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) { viewModel.loadMemories() }

    var newMemoryText by remember { mutableStateOf("") }
    var searchQuery by remember { mutableStateOf("") }
    var editingMemory by remember { mutableStateOf<MemoryItem?>(null) }
    var memoryToDelete by remember { mutableStateOf<MemoryItem?>(null) }

    val saved = uiState.approvedMemories
    val toReview = uiState.pendingMemories
    val onSavedTab = uiState.selectedTab == 0

    fun save() {
        val text = newMemoryText
        viewModel.createMemory(text) { newMemoryText = "" }
    }

    Scaffold(
        topBar = {
            RaghviTopBar(
                title = "Memories",
                subtitle = when {
                    uiState.isLoading && saved.isEmpty() && toReview.isEmpty() -> "Loading…"
                    saved.isEmpty() -> "What Raghvi knows about you"
                    else -> listOfNotNull(
                        "Remembers ${saved.size} ${if (saved.size == 1) "thing" else "things"}",
                        if (toReview.isNotEmpty()) "${toReview.size} to review" else null
                    ).joinToString(" · ")
                },
                // As a tab it is a top-level place: the tab bar, not a back arrow, leaves it.
                onBack = if (onNavigateToTab == null) onNavigateBack else null,
                refreshing = uiState.isLoading,
                onRefresh = { viewModel.loadMemories() }
            )
        },
        bottomBar = {
            if (onNavigateToTab != null) {
                RaghviBottomBar(currentDestination = "memories", onNavigate = onNavigateToTab)
            }
        }
    ) { paddingValues ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(paddingValues)
        ) {
            uiState.errorMessage?.let {
                StatusBanner(message = it, onDismiss = viewModel::dismissError)
            }

            val fullList = if (onSavedTab) saved else toReview
            val query = searchQuery.trim()
            val shown = if (!onSavedTab || query.isEmpty() || saved.size < SEARCH_FROM) fullList
            else fullList.filter { it.content.contains(query, ignoreCase = true) }
            val column = Modifier
                .widthIn(max = Sizes.contentMax)
                .fillMaxWidth()
                .padding(horizontal = Spacing.screen)

            // One list scrolls everything, so landscape and the open keyboard leave room for
            // memories; the tabs stay pinned at the top.
            PullToRefreshBox(
                isRefreshing = uiState.isLoading && (saved.isNotEmpty() || toReview.isNotEmpty()),
                onRefresh = { viewModel.loadMemories() },
                modifier = Modifier.fillMaxSize()
            ) {
                LazyColumn(
                    modifier = Modifier.fillMaxSize(),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    contentPadding = PaddingValues(bottom = Spacing.lg),
                    verticalArrangement = Arrangement.spacedBy(Spacing.sm)
                ) {
                    item(key = "composer") {
                        // Teach Raghvi something: one line, like the chat box.
                        OutlinedTextField(
                            value = newMemoryText,
                            onValueChange = { newMemoryText = it },
                            placeholder = { Text("What should Raghvi remember?") },
                            supportingText = { Text("Birthdays, likes and dislikes, people close to you") },
                            trailingIcon = {
                                if (uiState.isSaving) {
                                    CircularProgressIndicator(modifier = Modifier.size(Sizes.iconMd), strokeWidth = Spacing.xxs)
                                } else {
                                    IconButton(onClick = ::save, enabled = newMemoryText.isNotBlank()) {
                                        Icon(
                                            Icons.AutoMirrored.Filled.Send,
                                            contentDescription = "Remember this",
                                            tint = if (newMemoryText.isNotBlank()) MaterialTheme.colorScheme.primary
                                            else MaterialTheme.colorScheme.outline
                                        )
                                    }
                                }
                            },
                            keyboardOptions = KeyboardOptions(
                                capitalization = KeyboardCapitalization.Sentences,
                                imeAction = ImeAction.Done
                            ),
                            keyboardActions = KeyboardActions(onDone = { if (newMemoryText.isNotBlank()) save() }),
                            maxLines = 3,
                            shape = MaterialTheme.shapes.large,
                            modifier = column.padding(top = Spacing.sm)
                        )
                    }
                    stickyHeader(key = "tabs") {
                        Surface(color = MaterialTheme.colorScheme.surface, modifier = Modifier.fillMaxWidth()) {
                            Box(contentAlignment = Alignment.Center) {
                                RaghviTabs(
                                    labels = listOf("Saved", "To review"),
                                    selected = uiState.selectedTab,
                                    onSelect = viewModel::selectTab,
                                    modifier = Modifier
                                        .widthIn(max = Sizes.contentMax)
                                        .fillMaxWidth(),
                                    badge = { index -> MemoryCountBadge(if (index == 0) saved.size else toReview.size, highlight = index == 1) }
                                )
                            }
                        }
                    }
                    if (onSavedTab && saved.size >= SEARCH_FROM) {
                        item(key = "search") {
                            OutlinedTextField(
                                value = searchQuery,
                                onValueChange = { searchQuery = it },
                                placeholder = { Text("Search memories") },
                                leadingIcon = { Icon(Icons.Default.Search, contentDescription = null) },
                                trailingIcon = {
                                    if (searchQuery.isNotBlank()) {
                                        IconButton(onClick = { searchQuery = "" }) {
                                            Icon(Icons.Default.Close, contentDescription = "Clear search")
                                        }
                                    }
                                },
                                singleLine = true,
                                shape = MaterialTheme.shapes.large,
                                modifier = column
                            )
                        }
                    }
                    when {
                        uiState.isLoading && fullList.isEmpty() -> item(key = "loading") {
                            Box(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(vertical = Spacing.xxxl),
                                contentAlignment = Alignment.Center
                            ) { CircularProgressIndicator() }
                        }
                        shown.isEmpty() -> item(key = "empty") {
                            val isError = uiState.errorMessage != null && fullList.isEmpty()
                            val isSearch = onSavedTab && fullList.isNotEmpty()
                            RaghviEmptyState(
                                icon = if (isError) Icons.Default.CloudOff else Icons.Default.Psychology,
                                title = when {
                                    isError -> "Can't load your memories"
                                    isSearch -> "Nothing matches \"$query\""
                                    onSavedTab -> "No memories yet"
                                    else -> "Nothing to review"
                                },
                                subtitle = when {
                                    isError -> "Check your connection and pull down to try again."
                                    isSearch -> "Try another word."
                                    onSavedTab -> "Raghvi picks up lasting things as you chat, like birthdays and what you like. You can also add one above."
                                    else -> "When Raghvi hears something private, it asks here before keeping it."
                                },
                                actionLabel = if (isError) "Try again" else null,
                                onAction = if (isError) ({ viewModel.loadMemories() }) else null,
                                modifier = Modifier.widthIn(max = Sizes.contentMax),
                                scrollable = false
                            )
                        }
                        else -> items(shown, key = { it.id }) { memory ->
                            Box(modifier = column) {
                                MemoryCard(
                                    memory = memory,
                                    isPending = !onSavedTab,
                                    onApprove = { viewModel.approveMemory(memory.id) },
                                    onReject = { viewModel.rejectMemory(memory.id) },
                                    onEdit = { editingMemory = memory },
                                    onDelete = { memoryToDelete = memory }
                                )
                            }
                        }
                    }
                }
            }
        }
    }

    editingMemory?.let { memory ->
        var editContent by remember(memory.id) { mutableStateOf(memory.content) }
        val changed = editContent.isNotBlank() && editContent.trim() != memory.content.trim()
        AlertDialog(
            onDismissRequest = { editingMemory = null },
            title = { Text("Edit memory") },
            text = {
                OutlinedTextField(
                    value = editContent,
                    onValueChange = { editContent = it },
                    modifier = Modifier.fillMaxWidth(),
                    maxLines = 5
                )
            },
            confirmButton = {
                Button(
                    onClick = {
                        viewModel.updateMemory(memory.id, editContent)
                        editingMemory = null
                    },
                    enabled = changed
                ) { Text("Save") }
            },
            dismissButton = {
                TextButton(onClick = { editingMemory = null }) { Text("Cancel") }
            }
        )
    }

    memoryToDelete?.let { memory ->
        val preview = memory.content.trim().let { if (it.length > 120) it.take(120).trimEnd() + "…" else it }
        AlertDialog(
            onDismissRequest = { memoryToDelete = null },
            title = { Text("Forget this?") },
            text = { Text("Raghvi will no longer remember:\n\n\u201C$preview\u201D") },
            confirmButton = {
                Button(
                    onClick = {
                        viewModel.deleteMemory(memory.id)
                        memoryToDelete = null
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error)
                ) { Text("Forget") }
            },
            dismissButton = {
                TextButton(onClick = { memoryToDelete = null }) { Text("Cancel") }
            }
        )
    }
}

@Composable
private fun MemoryCountBadge(count: Int, highlight: Boolean) {
    if (count <= 0) return
    Badge(
        containerColor = if (highlight) MaterialTheme.colorScheme.primary
        else MaterialTheme.colorScheme.surfaceContainerHighest,
        contentColor = if (highlight) MaterialTheme.colorScheme.onPrimary
        else MaterialTheme.colorScheme.onSurfaceVariant
    ) { Text(if (count > 99) "99+" else "$count") }
}

/** "Saved 20 Dec", with the year only when it isn't this year. */
internal fun savedOn(createdAt: String, zone: ZoneId = ZoneId.systemDefault(), today: LocalDate = LocalDate.now(zone)): String? {
    val day = dueDate(createdAt, zone) ?: return null
    val month = day.month.name.take(3).lowercase().replaceFirstChar { it.uppercase() }
    val year = if (day.year != today.year) " ${day.year}" else ""
    return when (day) {
        today -> "Today"
        today.minusDays(1) -> "Yesterday"
        else -> "${day.dayOfMonth} $month$year"
    }
}

@Composable
fun MemoryCard(
    memory: MemoryItem,
    isPending: Boolean,
    onApprove: () -> Unit,
    onReject: () -> Unit,
    onEdit: () -> Unit,
    onDelete: () -> Unit
) {
    var menuOpen by remember { mutableStateOf(false) }
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = MaterialTheme.shapes.medium,
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
        border = BorderStroke(Sizes.hairline, MaterialTheme.colorScheme.outlineVariant)
    ) {
        Row(
            modifier = Modifier.padding(start = Spacing.card, top = Spacing.md, bottom = Spacing.md, end = Spacing.xs),
            verticalAlignment = Alignment.Top
        ) {
            Column(modifier = Modifier.weight(1f).padding(top = Spacing.xs)) {
                Text(
                    memory.content,
                    style = MaterialTheme.typography.bodyLarge,
                    color = MaterialTheme.colorScheme.onSurface,
                    maxLines = 6,
                    overflow = TextOverflow.Ellipsis
                )
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier.padding(top = Spacing.sm)
                ) {
                    if (memory.is_sensitive) {
                        Icon(
                            Icons.Default.Lock,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.tertiary,
                            modifier = Modifier.size(Sizes.iconXs)
                        )
                        Spacer(Modifier.width(Spacing.xs))
                        Text(
                            "Private",
                            style = MaterialTheme.typography.labelMedium,
                            color = MaterialTheme.colorScheme.tertiary
                        )
                        Text(
                            " · ",
                            style = MaterialTheme.typography.labelMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                    Text(
                        listOfNotNull(
                            if (isPending) "Heard in chat" else "Saved",
                            savedOn(memory.created_at)
                        ).joinToString(" "),
                        style = MaterialTheme.typography.labelMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                if (isPending) {
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
                        modifier = Modifier.padding(top = Spacing.sm)
                    ) {
                        FilledTonalButton(onClick = onApprove) { Text("Keep") }
                        TextButton(onClick = onReject) { Text("Don't keep") }
                    }
                }
            }
            if (!isPending) {
                Box {
                    IconButton(onClick = { menuOpen = true }) {
                        Icon(
                            Icons.Default.MoreVert,
                            contentDescription = "More options",
                            tint = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                    DropdownMenu(expanded = menuOpen, onDismissRequest = { menuOpen = false }) {
                        DropdownMenuItem(
                            text = { Text("Edit") },
                            leadingIcon = { Icon(Icons.Default.Edit, contentDescription = null) },
                            onClick = {
                                menuOpen = false
                                onEdit()
                            }
                        )
                        DropdownMenuItem(
                            text = { Text("Forget", color = MaterialTheme.colorScheme.error) },
                            leadingIcon = {
                                Icon(Icons.Default.DeleteOutline, contentDescription = null, tint = MaterialTheme.colorScheme.error)
                            },
                            onClick = {
                                menuOpen = false
                                onDelete()
                            }
                        )
                    }
                }
            }
        }
    }
}
