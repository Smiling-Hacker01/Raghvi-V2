package com.raghvi.assistant.ui.tasks

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.raghvi.assistant.network.ApiClient
import com.raghvi.assistant.network.TaskCreateRequest
import com.raghvi.assistant.network.TaskItem
import com.raghvi.assistant.network.TaskUpdateRequest
import com.raghvi.assistant.network.friendlyError
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class TasksUiState(
    val tasks: List<TaskItem> = emptyList(),
    val isLoading: Boolean = false,
    val errorMessage: String? = null,
    val selectedFilter: String? = null, // null = all, "pending" = pending, "completed" = completed
    val pendingCount: Int = 0,
    val completedCount: Int = 0
)

class TasksViewModel : ViewModel() {
    private val _uiState = MutableStateFlow(TasksUiState())
    val uiState: StateFlow<TasksUiState> = _uiState.asStateFlow()

    init {
        loadTasks()
    }

    fun setFilter(filter: String?) {
        _uiState.update { it.copy(selectedFilter = filter) }
        loadTasks(filter)
    }

    fun loadTasks(filter: String? = _uiState.value.selectedFilter) {
        viewModelScope.launch {
            _uiState.update { it.copy(isLoading = true, errorMessage = null) }
            try {
                val response = ApiClient.authApi.getTasks(status = filter)
                _uiState.update {
                    it.copy(
                        tasks = response.tasks,
                        pendingCount = response.pending_count,
                        completedCount = response.completed_count,
                        isLoading = false
                    )
                }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        isLoading = false,
                        errorMessage = friendlyError(e, "We couldn't load your tasks.")
                    )
                }
            }
        }
    }

    fun createTask(
        title: String,
        description: String? = null,
        priority: String = "medium",
        dueDate: String? = null
    ) {
        if (title.isBlank()) return
        viewModelScope.launch {
            try {
                ApiClient.authApi.createTask(
                    TaskCreateRequest(
                        title = title.trim(),
                        description = description?.takeIf { it.isNotBlank() }?.trim(),
                        priority = priority,
                        due_date = dueDate?.takeIf { it.isNotBlank() }
                    )
                )
                loadTasks()
            } catch (e: Exception) {
                _uiState.update { it.copy(errorMessage = friendlyError(e, "We couldn't create that task. Please try again.")) }
            }
        }
    }

    fun updateTask(
        id: String,
        title: String? = null,
        description: String? = null,
        status: String? = null,
        priority: String? = null,
        dueDate: String? = null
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
                        due_date = dueDate?.trim()
                    )
                )
                loadTasks()
            } catch (e: Exception) {
                _uiState.update { it.copy(errorMessage = friendlyError(e, "We couldn't update that task. Please try again.")) }
            }
        }
    }

    fun completeTask(id: String) {
        viewModelScope.launch {
            try {
                ApiClient.authApi.completeTask(id)
                loadTasks()
            } catch (e: Exception) {
                _uiState.update { it.copy(errorMessage = friendlyError(e, "We couldn't update that task. Please try again.")) }
            }
        }
    }

    fun deleteTask(id: String) {
        viewModelScope.launch {
            try {
                ApiClient.authApi.deleteTask(id)
                loadTasks()
            } catch (e: Exception) {
                _uiState.update { it.copy(errorMessage = friendlyError(e, "We couldn't delete that task. Please try again.")) }
            }
        }
    }

    fun dismissError() {
        _uiState.update { it.copy(errorMessage = null) }
    }
}
