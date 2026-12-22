package com.raghvi.assistant.ui.tasks

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.raghvi.assistant.network.ApiClient
import com.raghvi.assistant.network.TaskCreateRequest
import com.raghvi.assistant.network.TaskItem
import com.raghvi.assistant.network.TaskUpdateRequest
import com.raghvi.assistant.network.friendlyError
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class TasksUiState(
    val tasks: List<TaskItem> = emptyList(),
    val isLoading: Boolean = false,
    val errorMessage: String? = null,
    val section: TaskSection = TaskSection.TODAY,
    val counts: Map<TaskSection, Int> = emptyMap(),
    /** A new task is being saved; the Save button waits so a double tap can't add it twice. */
    val isSaving: Boolean = false
) {
    fun visible(today: LocalDate, zone: ZoneId): List<TaskItem> = TaskSections.of(tasks, section, today, zone)
}

class TasksViewModel : ViewModel() {
    // Loading from the start, so the empty state never flashes before the first load.
    private val _uiState = MutableStateFlow(TasksUiState(isLoading = true))
    val uiState: StateFlow<TasksUiState> = _uiState.asStateFlow()

    private val zone: ZoneId get() = ZoneId.systemDefault()
    private val today: LocalDate get() = LocalDate.now(zone)

    fun setSection(section: TaskSection) {
        _uiState.update { it.copy(section = section) }
    }

    fun loadTasks() {
        viewModelScope.launch { reload() }
    }

    /**
     * Fetches the list again. [error] is a failed change to show once the list is fresh, so a
     * task that was already gone (deleted elsewhere) disappears instead of lingering.
     */
    private suspend fun reload(error: String? = null) {
        _uiState.update { it.copy(isLoading = true, errorMessage = error) }
        try {
            val response = ApiClient.authApi.getTasks()
            _uiState.update {
                it.copy(
                    tasks = response.tasks,
                    counts = TaskSections.counts(response.tasks, today, zone),
                    isLoading = false
                )
            }
        } catch (e: Exception) {
            _uiState.update {
                it.copy(
                    isLoading = false,
                    errorMessage = error ?: friendlyError(e, "We couldn't load your tasks.")
                )
            }
        }
    }

    /**
     * [kind]: "task", "habit" or "goal". [day]: the task's day or the goal's deadline (null:
     * today for a task, a week for a goal). [remindTime]: a habit's daily "HH:MM".
     */
    fun createTask(
        title: String,
        description: String? = null,
        priority: String = "medium",
        kind: String = "task",
        day: LocalDate? = null,
        remindTime: String? = null,
        onSaved: () -> Unit = {}
    ) {
        if (title.isBlank() || _uiState.value.isSaving) return
        _uiState.update { it.copy(isSaving = true) }
        viewModelScope.launch {
            try {
                ApiClient.authApi.createTask(
                    TaskCreateRequest(
                        title = title.trim(),
                        description = description?.takeIf { it.isNotBlank() }?.trim(),
                        priority = priority,
                        due_date = if (kind == "habit") null else day?.let { deadline(it) },
                        kind = kind,
                        remind_time = if (kind == "habit") remindTime else null
                    )
                )
                // Show the tab the new task lands in, and clear the form only once it's saved.
                _uiState.update { it.copy(isSaving = false, section = TaskSections.sectionFor(kind, day, today)) }
                onSaved()
                reload()
            } catch (e: Exception) {
                _uiState.update { it.copy(isSaving = false) }
                reload(friendlyError(e, "We couldn't create that task. Please try again."))
            }
        }
    }

    fun updateTask(
        id: String,
        title: String? = null,
        description: String? = null,
        status: String? = null,
        priority: String? = null,
        day: LocalDate? = null
    ) {
        viewModelScope.launch {
            try {
                ApiClient.authApi.updateTask(
                    id = id,
                    request = TaskUpdateRequest(
                        title = title?.trim()?.takeIf { it.isNotBlank() },
                        description = description?.trim(),
                        status = status,
                        priority = priority,
                        due_date = day?.let { deadline(it) }
                    )
                )
                loadTasks()
            } catch (e: Exception) {
                reload(friendlyError(e, "We couldn't update that task. Please try again."))
            }
        }
    }

    /** Done: a task or goal is closed; a habit is checked off for today. */
    fun completeTask(id: String) {
        viewModelScope.launch {
            try {
                ApiClient.authApi.completeTask(id)
                loadTasks()
            } catch (e: Exception) {
                reload(friendlyError(e, "We couldn't update that task. Please try again."))
            }
        }
    }

    /** A task that wasn't done, given today again. */
    fun tryAgainToday(id: String) = updateTask(id = id, status = "pending", day = today)

    fun deleteTask(id: String) {
        viewModelScope.launch {
            try {
                ApiClient.authApi.deleteTask(id)
                loadTasks()
            } catch (e: Exception) {
                reload(friendlyError(e, "We couldn't delete that task. Please try again."))
            }
        }
    }

    fun dismissError() {
        _uiState.update { it.copy(errorMessage = null) }
    }

    /** 9 AM of [day] in the phone's timezone, with its offset, as the server reads it. */
    private fun deadline(day: LocalDate): String =
        day.atTime(LocalTime.of(9, 0)).atZone(zone).toOffsetDateTime().toString()
}
