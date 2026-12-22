package com.raghvi.assistant.ui.today

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.raghvi.assistant.network.ApiClient
import com.raghvi.assistant.network.friendlyError
import kotlinx.coroutines.async
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.time.LocalDate
import java.time.ZoneId

sealed interface TasksSection {
    data object Loading : TasksSection
    data class Loaded(val tasks: TodayTasks) : TasksSection
    data class Failed(val message: String) : TasksSection
}

data class TodayUiState(
    val calendar: CalendarSection = CalendarSection.Loading,
    val tasks: TasksSection = TasksSection.Loading,
    val isRefreshing: Boolean = false,
    val actionError: String? = null
)

class TodayViewModel : ViewModel() {
    private val _uiState = MutableStateFlow(TodayUiState())
    val uiState: StateFlow<TodayUiState> = _uiState.asStateFlow()

    /** Called whenever the screen comes into view, so tasks changed elsewhere show up. */
    fun refresh() {
        if (_uiState.value.isRefreshing) return
        viewModelScope.launch {
            _uiState.update { it.copy(isRefreshing = true) }
            val calendar = async { loadCalendar() }
            val tasks = async { loadTasks() }
            _uiState.update {
                it.copy(calendar = calendar.await(), tasks = tasks.await(), isRefreshing = false)
            }
        }
    }

    fun completeTask(id: String) {
        viewModelScope.launch {
            try {
                ApiClient.authApi.completeTask(id)
                _uiState.update { it.copy(tasks = loadTasks()) }
            } catch (e: Exception) {
                // Reload too: the task may have been deleted or changed elsewhere.
                val message = friendlyError(e, "We couldn't complete that task. Please try again.")
                val fresh = loadTasks()
                _uiState.update { it.copy(actionError = message, tasks = fresh) }
            }
        }
    }

    fun dismissActionError() = _uiState.update { it.copy(actionError = null) }

    private suspend fun loadCalendar(): CalendarSection = try {
        calendarSection(ApiClient.authApi.getCalendarEvents(days = 1))
    } catch (e: Exception) {
        CalendarSection.Unavailable(friendlyError(e, "We couldn't load your calendar."))
    }

    private suspend fun loadTasks(): TasksSection = try {
        val zone = ZoneId.systemDefault()
        val response = ApiClient.authApi.getTasks(status = null)
        TasksSection.Loaded(todayTasks(response.tasks, LocalDate.now(zone), zone))
    } catch (e: Exception) {
        TasksSection.Failed(friendlyError(e, "We couldn't load your tasks."))
    }
}
