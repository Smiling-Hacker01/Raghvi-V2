package com.raghvi.assistant.ui.tasks

import com.raghvi.assistant.ui.theme.Sizes
import com.raghvi.assistant.ui.theme.Spacing
import com.raghvi.assistant.ui.theme.RaghviTheme
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.CalendarToday
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.CloudOff
import androidx.compose.material.icons.filled.DeleteOutline
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material.icons.filled.Flag
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.KeyboardArrowUp
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.LocalFireDepartment
import androidx.compose.material.icons.filled.Replay
import androidx.compose.material.icons.filled.Schedule
import androidx.compose.material.icons.filled.TaskAlt
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Tab
import androidx.compose.material3.TabRow
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import androidx.compose.ui.unit.dp
import androidx.lifecycle.viewmodel.compose.viewModel
import android.app.DatePickerDialog
import android.app.TimePickerDialog
import android.text.format.DateFormat
import com.raghvi.assistant.network.TaskItem
import java.time.LocalDate
import java.time.ZoneId
import com.raghvi.assistant.ui.components.RaghviEmptyState

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TasksScreen(
    onNavigateBack: () -> Unit = {},
    onNavigateToTab: ((String) -> Unit)? = null,
    viewModel: TasksViewModel = viewModel()
) {
    val uiState by viewModel.uiState.collectAsState()

    // Load whenever the screen comes into view, so changes made in chat show up.
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) { viewModel.loadTasks() }

    // Create Task state
    var isCreateExpanded by remember { mutableStateOf(false) }
    var newTitle by remember { mutableStateOf("") }
    var newDescription by remember { mutableStateOf("") }
    var newPriority by remember { mutableStateOf("medium") }
    var newKind by remember { mutableStateOf("task") }
    var newDay by remember { mutableStateOf<LocalDate?>(null) }
    var newTime by remember { mutableStateOf<String?>(null) }
    val context = LocalContext.current
    val zone = ZoneId.systemDefault()
    val today = LocalDate.now(zone)

    fun resetForm() {
        newTitle = ""
        newDescription = ""
        newDay = null
        newTime = null
        newKind = "task"
        newPriority = "medium"
        isCreateExpanded = false
    }

    fun pickDay(start: LocalDate?, onPicked: (LocalDate) -> Unit) {
        val from = start ?: today
        DatePickerDialog(
            context,
            { _, y, mo, d -> onPicked(LocalDate.of(y, mo + 1, d)) },
            from.year, from.monthValue - 1, from.dayOfMonth
        ).apply { datePicker.minDate = System.currentTimeMillis() - 1000 }.show()
    }

    // Edit Task Dialog state
    var editingTask by remember { mutableStateOf<TaskItem?>(null) }

    // Delete Task Confirmation state
    var taskToDelete by remember { mutableStateOf<TaskItem?>(null) }

    Scaffold(
        topBar = {
            TopAppBar(
                title = {
                    Column {
                        Text("Tasks", style = MaterialTheme.typography.titleLarge)
                        val left = uiState.counts[TaskSection.TODAY] ?: 0
                        val habitsLeft = uiState.tasks.count { it.kind == "habit" && TaskSections.isOpen(it) && !it.done_today }
                        Text(
                            when {
                                uiState.tasks.isEmpty() && uiState.isLoading -> "Loading…"
                                uiState.tasks.isEmpty() -> "Plan your day with Raghvi"
                                left == 0 && habitsLeft == 0 -> "All done for today"
                                else -> listOfNotNull(
                                    if (left > 0) "$left left today" else null,
                                    if (habitsLeft > 0) "$habitsLeft habit${if (habitsLeft == 1) "" else "s"} to tick" else null
                                ).joinToString(" · ")
                            },
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                },
                navigationIcon = {
                    IconButton(onClick = onNavigateBack) {
                        Icon(
                            imageVector = Icons.AutoMirrored.Filled.ArrowBack,
                            contentDescription = "Back"
                        )
                    }
                },
                actions = {
                    if (uiState.isLoading) {
                        CircularProgressIndicator(
                            modifier = Modifier
                                .padding(end = Spacing.lg)
                                .size(Sizes.iconMd),
                            strokeWidth = Spacing.xxs
                        )
                    } else {
                        IconButton(onClick = { viewModel.loadTasks() }) {
                            Icon(Icons.Default.Refresh, contentDescription = "Refresh")
                        }
                    }
                }
            )
        },
        bottomBar = {
            if (onNavigateToTab != null) {
                com.raghvi.assistant.ui.components.RaghviBottomBar(
                    currentDestination = "tasks",
                    onNavigate = onNavigateToTab
                )
            }
        }
    ) { paddingValues ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(paddingValues)
        ) {
            // Error banner
            if (uiState.errorMessage != null) {
                Surface(
                    color = MaterialTheme.colorScheme.errorContainer,
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.md),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Text(
                            uiState.errorMessage ?: "",
                            color = MaterialTheme.colorScheme.onErrorContainer,
                            style = MaterialTheme.typography.bodySmall,
                            modifier = Modifier.weight(1f)
                        )
                        IconButton(onClick = { viewModel.dismissError() }) {
                            Icon(Icons.Default.Close, contentDescription = "Dismiss", tint = MaterialTheme.colorScheme.onErrorContainer)
                        }
                    }
                }
            }

            // Quick Create Task Card (Expandable)
            Card(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                shape = MaterialTheme.shapes.large,
                colors = CardDefaults.cardColors(
                    containerColor = MaterialTheme.colorScheme.surfaceContainerLow
                ),
                border = BorderStroke(Sizes.hairline, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f))
            ) {
                Column(modifier = Modifier.padding(Spacing.lg)) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable { isCreateExpanded = !isCreateExpanded },
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(
                                imageVector = Icons.Default.Add,
                                contentDescription = null,
                                tint = MaterialTheme.colorScheme.primary,
                                modifier = Modifier.size(Sizes.iconMd)
                            )
                            Spacer(modifier = Modifier.width(Spacing.sm))
                            Text(
                                "Add a task, habit or goal",
                                style = MaterialTheme.typography.titleMedium,
                                fontWeight = FontWeight.SemiBold
                            )
                        }
                        Icon(
                            imageVector = if (isCreateExpanded) Icons.Default.KeyboardArrowUp else Icons.Default.KeyboardArrowDown,
                            contentDescription = if (isCreateExpanded) "Close form" else "Open form",
                            tint = MaterialTheme.colorScheme.primary
                        )
                    }

                    AnimatedVisibility(visible = isCreateExpanded) {
                        Column(modifier = Modifier.padding(top = Spacing.md)) {
                            OutlinedTextField(
                                value = newTitle,
                                onValueChange = { newTitle = it },
                                label = { Text("Title") },
                                placeholder = {
                                    Text(
                                        when (newKind) {
                                            "habit" -> "e.g. Gym, 20 min reading"
                                            "goal" -> "e.g. Finish the Python course"
                                            else -> "e.g. Call the bank"
                                        }
                                    )
                                },
                                modifier = Modifier.fillMaxWidth(),
                                singleLine = true
                            )
                            Spacer(modifier = Modifier.height(Spacing.sm))
                            OutlinedTextField(
                                value = newDescription,
                                onValueChange = { newDescription = it },
                                label = { Text("Notes (optional)") },
                                modifier = Modifier.fillMaxWidth(),
                                maxLines = 3
                            )
                            Spacer(modifier = Modifier.height(Spacing.sm))

                            // What kind of task
                            Text("Type", style = MaterialTheme.typography.labelSmall)
                            Row(
                                horizontalArrangement = Arrangement.spacedBy(Spacing.xs),
                                modifier = Modifier.padding(top = Spacing.xs)
                            ) {
                                listOf("task" to "One-time", "habit" to "Daily habit", "goal" to "Goal").forEach { (k, label) ->
                                    FilterChip(
                                        selected = newKind == k,
                                        onClick = { newKind = k },
                                        label = { Text(label, style = MaterialTheme.typography.labelSmall) }
                                    )
                                }
                            }
                            Text(
                                when (newKind) {
                                    "habit" -> "Repeats every day. Tick it daily to build a streak."
                                    "goal" -> "A bigger aim with a deadline. Raghvi checks in if it slips."
                                    else -> "Done once. If it isn't done by the end of its day, it's marked missed."
                                },
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                modifier = Modifier.padding(top = Spacing.xs)
                            )
                            Spacer(modifier = Modifier.height(Spacing.sm))

                            // When: a day for a task, a deadline for a goal, a daily time for a habit
                            if (newKind == "habit") {
                                OutlinedButton(onClick = {
                                    val (h, m) = (newTime ?: "07:00").split(":").map { it.toInt() }
                                    TimePickerDialog(
                                        context,
                                        { _, hour, minute -> newTime = "%02d:%02d".format(hour, minute) },
                                        h, m, DateFormat.is24HourFormat(context)
                                    ).show()
                                }) {
                                    Icon(Icons.Default.Schedule, contentDescription = null, modifier = Modifier.size(Sizes.iconSm))
                                    Spacer(modifier = Modifier.width(Spacing.xs))
                                    Text(newTime?.let { "Remind daily at ${TaskSections.clock(it)}" } ?: "Daily reminder (optional)")
                                }
                            } else {
                                OutlinedButton(onClick = { pickDay(newDay) { newDay = it } }) {
                                    Icon(Icons.Default.CalendarToday, contentDescription = null, modifier = Modifier.size(Sizes.iconSm))
                                    Spacer(modifier = Modifier.width(Spacing.xs))
                                    Text(
                                        when {
                                            newDay != null -> (if (newKind == "goal") "Deadline: " else "Day: ") + TaskSections.dayLabel(newDay!!, today)
                                            newKind == "goal" -> "Deadline (default: 7 days)"
                                            else -> "Day (default: today)"
                                        }
                                    )
                                }
                            }
                            Spacer(modifier = Modifier.height(Spacing.sm))

                            Text("Priority", style = MaterialTheme.typography.labelSmall)
                            Row(
                                horizontalArrangement = Arrangement.spacedBy(Spacing.xs),
                                modifier = Modifier.padding(top = Spacing.xs)
                            ) {
                                listOf("low", "medium", "high").forEach { p ->
                                    FilterChip(
                                        selected = newPriority.equals(p, ignoreCase = true),
                                        onClick = { newPriority = p },
                                        label = {
                                            Text(
                                                p.replaceFirstChar { it.uppercase() },
                                                style = MaterialTheme.typography.labelSmall
                                            )
                                        }
                                    )
                                }
                            }

                            Spacer(modifier = Modifier.height(Spacing.md))
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.End
                            ) {
                                TextButton(onClick = { resetForm() }) {
                                    Text("Cancel")
                                }
                                Spacer(modifier = Modifier.width(Spacing.sm))
                                Button(
                                    onClick = {
                                        viewModel.createTask(
                                            title = newTitle,
                                            description = newDescription,
                                            priority = newPriority,
                                            kind = newKind,
                                            day = newDay,
                                            remindTime = newTime,
                                            onSaved = { resetForm() }
                                        )
                                    },
                                    enabled = newTitle.isNotBlank() && !uiState.isSaving
                                ) {
                                    Text("Save")
                                }
                            }
                        }
                    }
                }
            }

            // Sections: today's tasks, daily habits, goals (and later days), history
            TabRow(selectedTabIndex = uiState.section.ordinal) {
                TaskSection.entries.forEach { section ->
                    val count = uiState.counts[section] ?: 0
                    val selected = uiState.section == section
                    Tab(
                        selected = selected,
                        onClick = { viewModel.setSection(section) },
                        text = {
                            BadgedBox(
                                badge = {
                                    // History only grows; a count there is noise.
                                    if (count > 0 && section != TaskSection.HISTORY) {
                                        Badge(
                                            containerColor = MaterialTheme.colorScheme.primary,
                                            contentColor = MaterialTheme.colorScheme.onPrimary
                                        ) { Text(if (count > 99) "99+" else "$count") }
                                    }
                                }
                            ) {
                                Text(
                                    section.label,
                                    maxLines = 1,
                                    fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Normal
                                )
                            }
                        }
                    )
                }
            }
            Spacer(modifier = Modifier.height(Spacing.sm))

            // Task List
            val visible = uiState.visible(today, zone)
            if (uiState.isLoading && uiState.tasks.isEmpty()) {
                Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator()
                }
            } else {
                PullToRefreshBox(
                    isRefreshing = uiState.isLoading,
                    onRefresh = { viewModel.loadTasks() },
                    modifier = Modifier.fillMaxSize()
                ) {
                    if (visible.isEmpty()) {
                        val isError = uiState.errorMessage != null
                        RaghviEmptyState(
                            icon = if (isError) Icons.Default.CloudOff else Icons.Default.TaskAlt,
                            title = if (isError) "Can't load your tasks" else when (uiState.section) {
                                TaskSection.TODAY -> "Nothing left for today"
                                TaskSection.HABITS -> "No daily habits yet"
                                TaskSection.GOALS -> "No goals or plans for later"
                                TaskSection.HISTORY -> "Nothing finished yet"
                            },
                            subtitle = if (isError)
                                "Check your connection and pull down to try again."
                            else when (uiState.section) {
                                TaskSection.HABITS -> "Tell Raghvi \"roz subah gym track karna\", or add one above."
                                TaskSection.GOALS -> "Goals with a deadline and tasks for later days show here."
                                TaskSection.HISTORY -> "Done and missed tasks show up here."
                                TaskSection.TODAY -> "Add one above, or just tell Raghvi."
                            },
                            actionLabel = if (isError) "Try again" else null,
                            onAction = if (isError) ({ viewModel.loadTasks() }) else null
                        )
                    } else {
                        LazyColumn(
                            modifier = Modifier
                                .fillMaxSize()
                                .padding(horizontal = Spacing.lg, vertical = Spacing.xs),
                            verticalArrangement = Arrangement.spacedBy(Spacing.sm)
                        ) {
                            items(visible, key = { it.id }) { task ->
                                TaskCard(
                                    task = task,
                                    today = today,
                                    zone = zone,
                                    onToggleComplete = {
                                        val isCurrentlyCompleted = task.status.equals("completed", ignoreCase = true)
                                        if (isCurrentlyCompleted) {
                                            viewModel.updateTask(id = task.id, status = "pending")
                                        } else {
                                            viewModel.completeTask(task.id)
                                        }
                                    },
                                    onTryAgain = { viewModel.tryAgainToday(task.id) },
                                    onEdit = { editingTask = task },
                                    onDelete = { taskToDelete = task }
                                )
                            }
                        }
                    }
                }
            }
        }
    }

    // -------------------------------------------------------------------------
    // Edit Task Dialog
    // -------------------------------------------------------------------------
    if (editingTask != null) {
        val task = editingTask!!
        var editTitle by remember { mutableStateOf(task.title) }
        var editDesc by remember { mutableStateOf(task.description ?: "") }
        var editPriority by remember { mutableStateOf(task.priority) }
        var editStatus by remember { mutableStateOf(task.status) }
        var editDay by remember { mutableStateOf(TaskSections.dueDay(task, zone)) }

        AlertDialog(
            onDismissRequest = { editingTask = null },
            title = { Text("Edit Task", fontWeight = FontWeight.Bold) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(Spacing.sm)) {
                    OutlinedTextField(
                        value = editTitle,
                        onValueChange = { editTitle = it },
                        label = { Text("Title") },
                        modifier = Modifier.fillMaxWidth(),
                        singleLine = true
                    )
                    OutlinedTextField(
                        value = editDesc,
                        onValueChange = { editDesc = it },
                        label = { Text("Description") },
                        modifier = Modifier.fillMaxWidth(),
                        maxLines = 3
                    )
                    if (task.kind != "habit") {
                        OutlinedButton(
                            onClick = { pickDay(editDay?.takeIf { !it.isBefore(today) }) { editDay = it } },
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Icon(Icons.Default.CalendarToday, contentDescription = null, modifier = Modifier.size(Sizes.iconSm))
                            Spacer(modifier = Modifier.width(Spacing.xs))
                            Text(
                                (if (task.kind == "goal") "Deadline: " else "Day: ") +
                                    (editDay?.let { TaskSections.dayLabel(it, today) } ?: "Not set")
                            )
                        }
                    }

                    // Priority row
                    Text("Priority", style = MaterialTheme.typography.labelSmall)
                    Row(horizontalArrangement = Arrangement.spacedBy(Spacing.sm)) {
                        listOf("low", "medium", "high").forEach { p ->
                            FilterChip(
                                selected = editPriority.equals(p, ignoreCase = true),
                                onClick = { editPriority = p },
                                label = { Text(p.replaceFirstChar { it.uppercase() }, style = MaterialTheme.typography.labelMedium) }
                            )
                        }
                    }

                    // Status row (a habit stays open; it is ticked off day by day)
                    if (task.kind != "habit") {
                        Text("Status", style = MaterialTheme.typography.labelSmall)
                        Row(horizontalArrangement = Arrangement.spacedBy(Spacing.sm)) {
                            listOf("pending" to "To do", "in_progress" to "In progress", "completed" to "Done").forEach { (st, label) ->
                                FilterChip(
                                    selected = editStatus.equals(st, ignoreCase = true),
                                    onClick = { editStatus = st },
                                    label = { Text(label, style = MaterialTheme.typography.labelSmall) }
                                )
                            }
                        }
                    }
                }
            },
            confirmButton = {
                Button(
                    onClick = {
                        viewModel.updateTask(
                            id = task.id,
                            title = editTitle,
                            description = editDesc,
                            // A failed task given a new day is open again; otherwise send only a picked change.
                            status = if (task.status == "failed" && editDay != TaskSections.dueDay(task, zone)) "pending"
                            else editStatus.takeIf { it != task.status },
                            priority = editPriority,
                            day = editDay
                        )
                        editingTask = null
                    },
                    enabled = editTitle.isNotBlank()
                ) {
                    Text("Save Changes")
                }
            },
            dismissButton = {
                OutlinedButton(onClick = { editingTask = null }) {
                    Text("Cancel")
                }
            }
        )
    }

    // -------------------------------------------------------------------------
    // Delete Confirmation Dialog
    // -------------------------------------------------------------------------
    if (taskToDelete != null) {
        val task = taskToDelete!!
        AlertDialog(
            onDismissRequest = { taskToDelete = null },
            title = { Text("Delete Task?") },
            text = { Text("Are you sure you want to delete '${task.title}'? This action cannot be undone.") },
            confirmButton = {
                Button(
                    onClick = {
                        viewModel.deleteTask(task.id)
                        taskToDelete = null
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error)
                ) {
                    Text("Delete")
                }
            },
            dismissButton = {
                OutlinedButton(onClick = { taskToDelete = null }) {
                    Text("Cancel")
                }
            }
        )
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun TaskCard(
    task: TaskItem,
    today: LocalDate,
    zone: ZoneId,
    onToggleComplete: () -> Unit,
    onTryAgain: () -> Unit,
    onEdit: () -> Unit,
    onDelete: () -> Unit
) {
    val isHabit = task.kind == "habit"
    val isFailed = task.status == "failed"
    // A habit looks done once today is checked off; it stays open for tomorrow.
    val isCompleted = task.status.equals("completed", ignoreCase = true) || (isHabit && task.done_today)
    val isLate = TaskSections.isLate(task, today, zone)

    Card(
        modifier = Modifier
            .fillMaxWidth()
            .clip(MaterialTheme.shapes.medium),
        shape = MaterialTheme.shapes.medium,
        colors = CardDefaults.cardColors(
            containerColor = if (isCompleted) MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.45f)
            else MaterialTheme.colorScheme.surface
        ),
        border = BorderStroke(
            1.dp,
            if (isCompleted) MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.3f)
            else MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.6f)
        ),
        elevation = CardDefaults.cardElevation(defaultElevation = if (isCompleted) 0.dp else 1.dp)
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(Spacing.md),
            verticalAlignment = Alignment.CenterVertically
        ) {
            if (isFailed) {
                IconButton(onClick = onTryAgain) {
                    Icon(
                        Icons.Default.Replay,
                        contentDescription = "Try again today",
                        tint = MaterialTheme.colorScheme.primary
                    )
                }
            } else {
                Checkbox(
                    checked = isCompleted,
                    // A habit is checked off for today only; it can't be un-checked here.
                    enabled = !(isHabit && task.done_today) && task.status != "archived",
                    onCheckedChange = { onToggleComplete() },
                    colors = CheckboxDefaults.colors(
                        checkedColor = MaterialTheme.colorScheme.primary
                    )
                )
            }

            Column(
                modifier = Modifier
                    .weight(1f)
                    .clickable { onEdit() }
                    .padding(horizontal = Spacing.sm)
            ) {
                Text(
                    text = task.title,
                    style = MaterialTheme.typography.bodyLarge,
                    maxLines = 3,
                    overflow = TextOverflow.Ellipsis,
                    fontWeight = if (isCompleted) FontWeight.Normal else FontWeight.SemiBold,
                    textDecoration = if (isCompleted) TextDecoration.LineThrough else null,
                    color = if (isCompleted) MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.7f)
                    else MaterialTheme.colorScheme.onSurface
                )

                if (!task.description.isNullOrBlank()) {
                    Spacer(modifier = Modifier.height(Spacing.xxs))
                    Text(
                        text = task.description,
                        style = MaterialTheme.typography.bodySmall,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }

                Spacer(modifier = Modifier.height(Spacing.sm))

                // Metadata badges (priority, deadline, streak) wrap on narrow screens
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
                    verticalArrangement = Arrangement.spacedBy(Spacing.xs)
                ) {
                    val priorityColor = when (task.priority.lowercase()) {
                        "high" -> MaterialTheme.colorScheme.error
                        "medium" -> RaghviTheme.colors.warning
                        else -> MaterialTheme.colorScheme.tertiary
                    }

                    Surface(
                        shape = MaterialTheme.shapes.small,
                        color = priorityColor.copy(alpha = 0.12f)
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.padding(horizontal = Spacing.sm, vertical = Spacing.xxs)
                        ) {
                            Icon(
                                imageVector = Icons.Default.Flag,
                                contentDescription = null,
                                tint = priorityColor,
                                modifier = Modifier.size(Sizes.iconXs)
                            )
                            Spacer(modifier = Modifier.width(Spacing.xs))
                            Text(
                                task.priority.uppercase(),
                                style = MaterialTheme.typography.labelSmall,
                                fontWeight = FontWeight.Bold,
                                color = priorityColor
                            )
                        }
                    }

                    TaskSections.deadlineLabel(task, today, zone)?.let { label ->
                        val warn = isFailed || isLate
                        val tint = if (warn) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.primary
                        Surface(
                            shape = MaterialTheme.shapes.small,
                            color = tint.copy(alpha = 0.1f)
                        ) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                modifier = Modifier.padding(horizontal = Spacing.sm, vertical = Spacing.xxs)
                            ) {
                                Icon(
                                    imageVector = if (isHabit) Icons.Default.Schedule else Icons.Default.CalendarToday,
                                    contentDescription = null,
                                    tint = tint,
                                    modifier = Modifier.size(Sizes.iconXs)
                                )
                                Spacer(modifier = Modifier.width(Spacing.xs))
                                Text(
                                    label,
                                    style = MaterialTheme.typography.labelSmall,
                                    fontWeight = FontWeight.Medium,
                                    color = tint,
                                    maxLines = 1
                                )
                            }
                        }
                    }

                    if (isHabit && task.streak > 0) {
                        Surface(
                            shape = MaterialTheme.shapes.small,
                            color = RaghviTheme.colors.warning.copy(alpha = 0.12f)
                        ) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                modifier = Modifier.padding(horizontal = Spacing.sm, vertical = Spacing.xxs)
                            ) {
                                Icon(
                                    imageVector = Icons.Default.LocalFireDepartment,
                                    contentDescription = null,
                                    tint = RaghviTheme.colors.warning,
                                    modifier = Modifier.size(Sizes.iconXs)
                                )
                                Spacer(modifier = Modifier.width(Spacing.xs))
                                Text(
                                    "${task.streak}-day streak",
                                    style = MaterialTheme.typography.labelSmall,
                                    fontWeight = FontWeight.Bold,
                                    color = RaghviTheme.colors.warning
                                )
                            }
                        }
                    }
                }
            }

            // Action Buttons
            Row {
                IconButton(onClick = onEdit) {
                    Icon(
                        imageVector = Icons.Default.Edit,
                        contentDescription = "Edit Task",
                        modifier = Modifier.size(Sizes.iconMd),
                        tint = MaterialTheme.colorScheme.outline
                    )
                }
                IconButton(onClick = onDelete) {
                    Icon(
                        imageVector = Icons.Default.DeleteOutline,
                        contentDescription = "Delete Task",
                        modifier = Modifier.size(Sizes.iconMd),
                        tint = MaterialTheme.colorScheme.error.copy(alpha = 0.8f)
                    )
                }
            }
        }
    }
}
