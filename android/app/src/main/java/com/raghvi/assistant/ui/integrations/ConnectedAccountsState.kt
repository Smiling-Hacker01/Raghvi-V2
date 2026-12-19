package com.raghvi.assistant.ui.integrations

import com.raghvi.assistant.network.ConnectedAccount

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
}

fun googleRowState(state: AccountsState): GoogleRowState = when (state) {
    AccountsState.Loading -> GoogleRowState.Checking
    is AccountsState.Failed -> GoogleRowState.CouldNotCheck
    is AccountsState.Loaded -> {
        val gmail = state.accounts.filter { it.provider.equals("gmail", ignoreCase = true) }
        if (gmail.isEmpty()) GoogleRowState.NotConnected
        else GoogleRowState.Connected(gmail.map { it.identifier })
    }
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
