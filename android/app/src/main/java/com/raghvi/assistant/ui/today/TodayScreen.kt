package com.raghvi.assistant.ui.today

import android.content.ActivityNotFoundException
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.Description
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import androidx.lifecycle.viewmodel.compose.viewModel
import com.raghvi.assistant.ui.tasks.TaskSections
import com.raghvi.assistant.network.TaskItem
import com.raghvi.assistant.ui.components.RaghviBottomBar
import com.raghvi.assistant.ui.components.RaghviCard
import com.raghvi.assistant.ui.components.RaghviListRow
import com.raghvi.assistant.ui.components.RaghviTab
import com.raghvi.assistant.ui.components.StatusBanner
import com.raghvi.assistant.ui.theme.Sizes
import com.raghvi.assistant.ui.theme.Spacing
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TodayScreen(
    onNavigateToTab: (String) -> Unit,
    onOpenTasks: () -> Unit,
    onOpenMeetings: () -> Unit,
    onOpenConnectedAccounts: () -> Unit,
    onOpenPremium: () -> Unit,
    viewModel: TodayViewModel = viewModel()
) {
    val state by viewModel.uiState.collectAsState()
    // Reload on every return (e.g. from the Tasks screen or chat), not only the first visit.
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) { viewModel.refresh() }
    val dateLine = LocalDate.now().format(DateTimeFormatter.ofPattern("EEEE, d MMMM", Locale.ENGLISH))

    Scaffold(
        topBar = {
            TopAppBar(
                title = {
                    Column {
                        Text("Today", style = MaterialTheme.typography.titleLarge)
                        Text(
                            dateLine,
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                },
                actions = {
                    if (state.isRefreshing) {
                        CircularProgressIndicator(
                            modifier = Modifier
                                .padding(end = Spacing.lg)
                                .size(Sizes.iconMd),
                            strokeWidth = Spacing.xxs
                        )
                    } else {
                        IconButton(onClick = viewModel::refresh) {
                            Icon(Icons.Filled.Refresh, contentDescription = "Refresh")
                        }
                    }
                }
            )
        },
        bottomBar = {
            RaghviBottomBar(currentDestination = RaghviTab.TODAY.destination, onNavigate = onNavigateToTab)
        }
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
        ) {
            state.actionError?.let {
                StatusBanner(message = it, onDismiss = viewModel::dismissActionError)
            }
            LazyColumn(
                contentPadding = PaddingValues(Spacing.screen),
                verticalArrangement = Arrangement.spacedBy(Spacing.lg)
            ) {
                item(key = "calendar") {
                    CalendarCard(
                        section = state.calendar,
                        onConnect = onOpenConnectedAccounts,
                        onPremium = onOpenPremium,
                        onRetry = viewModel::refresh
                    )
                }
                item(key = "tasks") {
                    TasksCard(
                        section = state.tasks,
                        onComplete = viewModel::completeTask,
                        onSeeAll = onOpenTasks,
                        onRetry = viewModel::refresh
                    )
                }
                item(key = "meetings") {
                    RaghviCard(padded = false) {
                        RaghviListRow(
                            title = "Meeting notes",
                            supporting = "Summaries and action items from your meetings",
                            icon = Icons.Filled.Description,
                            onClick = onOpenMeetings,
                            trailing = {
                                Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, contentDescription = null)
                            }
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun CardTitle(text: String) {
    Text(
        text,
        style = MaterialTheme.typography.titleMedium,
        modifier = Modifier.semantics { heading() }
    )
}

@Composable
private fun CalendarCard(
    section: CalendarSection,
    onConnect: () -> Unit,
    onPremium: () -> Unit,
    onRetry: () -> Unit
) {
    val context = LocalContext.current
    RaghviCard {
        CardTitle("Calendar")
        when (section) {
            CalendarSection.Loading -> LoadingLine("Checking your calendar…")
            is CalendarSection.PremiumRequired -> Explained(section.detail) {
                Button(onClick = onPremium) { Text("See Premium") }
            }
            is CalendarSection.NotConnected -> Explained(section.detail) {
                Button(onClick = onConnect) { Text("Connect Google") }
            }
            is CalendarSection.NeedsReauth -> Explained(section.detail) {
                Button(onClick = onConnect) { Text("Reconnect Google") }
            }
            is CalendarSection.Unavailable -> Explained(section.detail) {
                OutlinedButton(onClick = onRetry) { Text("Try again") }
            }
            is CalendarSection.Events -> if (section.events.isEmpty()) {
                MutedText("Nothing on your calendar today.")
            } else {
                section.events.forEachIndexed { index, event ->
                    if (index > 0) HorizontalDivider()
                    EventRow(event) { link ->
                        try {
                            context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(link)))
                        } catch (e: ActivityNotFoundException) {
                            Toast.makeText(context, "No app can open this meeting link.", Toast.LENGTH_SHORT).show()
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun EventRow(event: TodayEvent, onJoin: (String) -> Unit) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Column(modifier = Modifier.weight(1f)) {
            Text(
                event.timeRange,
                style = MaterialTheme.typography.labelLarge,
                color = MaterialTheme.colorScheme.primary
            )
            Text(event.title, style = MaterialTheme.typography.bodyLarge, maxLines = 2, overflow = TextOverflow.Ellipsis)
            if (event.attendeeCount > 0) {
                MutedText(if (event.attendeeCount == 1) "1 guest" else "${event.attendeeCount} guests")
            }
        }
        event.meetLink?.let { link ->
            TextButton(onClick = { onJoin(link) }) { Text("Join") }
        }
    }
}

@Composable
private fun TasksCard(
    section: TasksSection,
    onComplete: (String) -> Unit,
    onSeeAll: () -> Unit,
    onRetry: () -> Unit
) {
    RaghviCard {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(modifier = Modifier.weight(1f)) { CardTitle("Tasks") }
            TextButton(onClick = onSeeAll) { Text("All tasks") }
        }
        when (section) {
            TasksSection.Loading -> LoadingLine("Loading your tasks…")
            is TasksSection.Failed -> Explained(section.message) {
                OutlinedButton(onClick = onRetry) { Text("Try again") }
            }
            is TasksSection.Loaded -> {
                val tasks = section.tasks
                if (tasks.isEmpty) {
                    MutedText("No open tasks. Ask Raghvi to add one.")
                } else {
                    TaskGroup("Overdue", tasks.overdue, onComplete, urgent = true)
                    TaskGroup("Due today", tasks.dueToday, onComplete)
                    TaskGroup("Daily habits", tasks.habits, onComplete)
                    TaskGroup("Goals & coming up", tasks.later, onComplete)
                }
            }
        }
    }
}

@Composable
private fun TaskGroup(label: String, tasks: List<TaskItem>, onComplete: (String) -> Unit, urgent: Boolean = false) {
    if (tasks.isEmpty()) return
    Text(
        label,
        style = MaterialTheme.typography.labelLarge,
        color = if (urgent) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant
    )
    val zone = ZoneId.systemDefault()
    val today = LocalDate.now(zone)
    tasks.forEach { task ->
        Row(verticalAlignment = Alignment.CenterVertically) {
            Checkbox(checked = false, onCheckedChange = { onComplete(task.id) })
            Column(modifier = Modifier.weight(1f)) {
                Text(task.title, style = MaterialTheme.typography.bodyLarge, maxLines = 2, overflow = TextOverflow.Ellipsis)
                // Same words as the Tasks screen; "Today" is already said by the group.
                TaskSections.deadlineLabel(task, today, zone)
                    ?.takeIf { it != "Today" }
                    ?.let { MutedText(it) }
            }
        }
    }
}

@Composable
private fun LoadingLine(text: String) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(Spacing.md)) {
        CircularProgressIndicator(modifier = Modifier.size(Sizes.progressSm), strokeWidth = Spacing.xxs)
        MutedText(text)
    }
}

@Composable
private fun Explained(text: String, action: @Composable () -> Unit) {
    Column(
        modifier = Modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(Spacing.md)
    ) {
        MutedText(text)
        action()
    }
}

@Composable
private fun MutedText(text: String) {
    Text(text, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
}
