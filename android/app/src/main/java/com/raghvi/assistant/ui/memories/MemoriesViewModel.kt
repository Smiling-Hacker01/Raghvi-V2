package com.raghvi.assistant.ui.memories

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.raghvi.assistant.network.ApiClient
import com.raghvi.assistant.network.MemoryApprovalRequest
import com.raghvi.assistant.network.MemoryCreateRequest
import com.raghvi.assistant.network.MemoryItem
import com.raghvi.assistant.network.friendlyError
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

data class MemoriesUiState(
    val approvedMemories: List<MemoryItem> = emptyList(),
    val pendingMemories: List<MemoryItem> = emptyList(),
    val isLoading: Boolean = false,
    val errorMessage: String? = null,
    val selectedTab: Int = 0 // 0 = Approved, 1 = Pending Review
)

class MemoriesViewModel : ViewModel() {
    private val _uiState = MutableStateFlow(MemoriesUiState())
    val uiState: StateFlow<MemoriesUiState> = _uiState.asStateFlow()

    init {
        loadMemories()
    }

    fun selectTab(tabIndex: Int) {
        _uiState.update { it.copy(selectedTab = tabIndex) }
    }

    fun loadMemories() {
        viewModelScope.launch {
            _uiState.update { it.copy(isLoading = true, errorMessage = null) }
            try {
                val approved = ApiClient.authApi.getApprovedMemories(limit = 100)
                val pending = ApiClient.authApi.getPendingMemories()
                _uiState.update {
                    it.copy(
                        approvedMemories = approved.memories,
                        pendingMemories = pending.memories,
                        isLoading = false
                    )
                }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        isLoading = false,
                        errorMessage = friendlyError(e, "We couldn't load your memories.")
                    )
                }
            }
        }
    }

    fun approveMemory(id: String) {
        viewModelScope.launch {
            try {
                ApiClient.authApi.approveMemory(id, MemoryApprovalRequest(approved = true))
                loadMemories()
            } catch (e: Exception) {
                _uiState.update { it.copy(errorMessage = friendlyError(e, "We couldn't approve that memory. Please try again.")) }
            }
        }
    }

    fun rejectMemory(id: String) {
        viewModelScope.launch {
            try {
                ApiClient.authApi.approveMemory(id, MemoryApprovalRequest(approved = false))
                loadMemories()
            } catch (e: Exception) {
                _uiState.update { it.copy(errorMessage = friendlyError(e, "We couldn't reject that memory. Please try again.")) }
            }
        }
    }

    fun deleteMemory(id: String) {
        viewModelScope.launch {
            try {
                ApiClient.authApi.deleteMemory(id)
                loadMemories()
            } catch (e: Exception) {
                _uiState.update { it.copy(errorMessage = friendlyError(e, "We couldn't delete that memory. Please try again.")) }
            }
        }
    }

    fun createMemory(content: String) {
        if (content.isBlank()) return
        viewModelScope.launch {
            try {
                ApiClient.authApi.createMemory(MemoryCreateRequest(content = content.trim()))
                loadMemories()
            } catch (e: Exception) {
                _uiState.update { it.copy(errorMessage = friendlyError(e, "We couldn't save that memory. Please try again.")) }
            }
        }
    }

    fun updateMemory(id: String, newContent: String) {
        val trimmed = newContent.trim()
        if (trimmed.isBlank()) return
        viewModelScope.launch {
            try {
                ApiClient.authApi.deleteMemory(id)
                ApiClient.authApi.createMemory(MemoryCreateRequest(content = trimmed))
                loadMemories()
            } catch (e: Exception) {
                _uiState.update { it.copy(errorMessage = friendlyError(e, "We couldn't update that memory. Please try again.")) }
            }
        }
    }

    fun dismissError() {
        _uiState.update { it.copy(errorMessage = null) }
    }
}
