package com.raghvi.assistant.ui.integrations

import com.raghvi.assistant.network.ConnectedAccount
import com.raghvi.assistant.network.SyncAccountResult

/** What the screen knows about the user's connected accounts. The backend is the only source. */
sealed interface AccountsState {
    data object Loading : AccountsState
    data class Loaded(val accounts: List<ConnectedAccount>) : AccountsState
    data class Failed(val message: String) : AccountsState
}

/** What the Google row offers. It never says "Connect" unless the backend says nothing is connected. */
sealed interface GoogleRowState {
    data object Checking : GoogleRowState
    data object CouldNotCheck : GoogleRowState
    data object NotConnected : GoogleRowState
    data class Connected(val emails: List<String>) : GoogleRowState
    /** Google ended Raghvi's access to these addresses. */
    data class NeedsReconnect(val emails: List<String>) : GoogleRowState
}

fun googleRowState(state: AccountsState): GoogleRowState = when (state) {
    AccountsState.Loading -> GoogleRowState.Checking
    is AccountsState.Failed -> GoogleRowState.CouldNotCheck
    is AccountsState.Loaded -> {
        val gmail = state.accounts.filter { it.provider.equals("gmail", ignoreCase = true) }
        val lost = gmail.filter { it.needs_reauth }
        when {
            gmail.isEmpty() -> GoogleRowState.NotConnected
            lost.isNotEmpty() -> GoogleRowState.NeedsReconnect(lost.map { it.identifier })
            else -> GoogleRowState.Connected(gmail.map { it.identifier })
        }
    }
}

fun accountStatusLabel(account: ConnectedAccount): String = when {
    !account.is_active -> "Inactive"
    account.needs_reauth -> "Reconnect needed"
    else -> "Connected"
}

/** What "Sync now" reports. A failed account is always named, never counted as a success. */
fun syncSummary(results: List<SyncAccountResult>): String {
    val synced = results.filter { it.status == "success" }
    val reconnect = results.filter { it.status == "needs_reauth" }.map { it.account_label }
    val failed = results.filter { it.status == "error" }.map { it.account_label }
    val parts = mutableListOf<String>()
    if (synced.isNotEmpty()) {
        val total = synced.sumOf { it.synced_count }
        parts += "Sync complete — $total new ${if (total == 1) "message" else "messages"}."
    }
    if (reconnect.isNotEmpty()) {
        parts += "Reconnect ${reconnect.joinToString(", ")} to keep syncing its email."
    }
    if (failed.isNotEmpty()) {
        parts += "We couldn't sync ${failed.joinToString(", ")}. Please try again."
    }
    return parts.joinToString(" ").ifEmpty { "There's no email account to sync yet." }
}

/**
 * Result of re-fetching. A failed refresh keeps a list we already loaded (it is still the
 * last known truth) rather than falling back to an empty "nothing connected" state.
 */
fun accountsAfterRefresh(
    previous: AccountsState,
    result: Result<List<ConnectedAccount>>,
    errorMessage: (Throwable) -> String
): AccountsState = result.fold(
    onSuccess = { AccountsState.Loaded(it) },
    onFailure = { error ->
        if (previous is AccountsState.Loaded) previous else AccountsState.Failed(errorMessage(error))
    }
)
