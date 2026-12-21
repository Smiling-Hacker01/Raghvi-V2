package com.raghvi.assistant.ui

import com.raghvi.assistant.network.ConnectedAccount
import com.raghvi.assistant.network.DisconnectAccountResponse
import com.raghvi.assistant.network.SyncAccountResult
import com.raghvi.assistant.ui.integrations.AccountsState
import com.raghvi.assistant.ui.integrations.GoogleRowState
import com.raghvi.assistant.ui.integrations.accountStatusLabel
import com.raghvi.assistant.ui.integrations.accountsAfterRefresh
import com.raghvi.assistant.ui.integrations.googleRowState
import com.raghvi.assistant.ui.integrations.syncSummary
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Test

class ConnectedAccountsStateTest {

    private val json = Json { ignoreUnknownKeys = true }

    private fun gmail(email: String) = ConnectedAccount(
        id = "a-$email",
        account_type = "email",
        account_label = "Personal Gmail",
        provider = "gmail",
        identifier = email
    )

    @Test
    fun `backend account payload exposes the connected address`() {
        // Exactly what GET /connected-accounts returns. The address used to be read from
        // a field the backend never sends, so it was always missing on screen.
        val payload = """[{"id":"1","account_type":"email","provider":"gmail",
            "account_label":"Personal Gmail","identifier":"me@gmail.com","is_primary":true,
            "is_active":true,"sync_interval_minutes":15,"last_synced_at":null,
            "created_at":"2026-12-16T10:00:00","updated_at":"2026-12-16T10:00:00"}]"""
        val accounts = json.decodeFromString(ListSerializer(ConnectedAccount.serializer()), payload)

        assertEquals("me@gmail.com", accounts.single().identifier)
        assertEquals(
            GoogleRowState.Connected(listOf("me@gmail.com")),
            googleRowState(AccountsState.Loaded(accounts))
        )
    }

    @Test
    fun `disconnect response parses`() {
        val parsed = json.decodeFromString(
            DisconnectAccountResponse.serializer(),
            """{"status":"deleted","account_id":"1"}"""
        )
        assertEquals("deleted", parsed.status)
    }

    @Test
    fun `connect is offered only when the backend says nothing is connected`() {
        assertEquals(GoogleRowState.Checking, googleRowState(AccountsState.Loading))
        assertEquals(GoogleRowState.CouldNotCheck, googleRowState(AccountsState.Failed("offline")))
        assertEquals(GoogleRowState.NotConnected, googleRowState(AccountsState.Loaded(emptyList())))
    }

    @Test
    fun `non gmail accounts do not count as a google connection`() {
        val imap = gmail("me@outlook.com").copy(provider = "outlook")
        assertEquals(GoogleRowState.NotConnected, googleRowState(AccountsState.Loaded(listOf(imap))))
    }

    @Test
    fun `every connected gmail address is shown`() {
        val state = AccountsState.Loaded(listOf(gmail("me@gmail.com"), gmail("work@gmail.com")))
        assertEquals(
            GoogleRowState.Connected(listOf("me@gmail.com", "work@gmail.com")),
            googleRowState(state)
        )
    }

    @Test
    fun `a failed refresh keeps the last list the backend gave`() {
        val loaded = AccountsState.Loaded(listOf(gmail("me@gmail.com")))
        val after = accountsAfterRefresh(loaded, Result.failure(RuntimeException("offline"))) { "x" }
        assertEquals(loaded, after)
    }

    @Test
    fun `a failed first load is a failure, not an empty list`() {
        val after = accountsAfterRefresh(
            AccountsState.Loading,
            Result.failure(RuntimeException("offline"))
        ) { "No internet connection." }
        assertEquals(AccountsState.Failed("No internet connection."), after)
    }

    @Test
    fun `a successful refresh replaces the list`() {
        val after = accountsAfterRefresh(
            AccountsState.Loaded(emptyList()),
            Result.success(listOf(gmail("me@gmail.com")))
        ) { "x" }
        assertEquals(AccountsState.Loaded(listOf(gmail("me@gmail.com"))), after)
    }

    @Test
    fun `an account google cut off asks to reconnect`() {
        val lost = gmail("me@gmail.com").copy(needs_reauth = true)
        val state = AccountsState.Loaded(listOf(gmail("work@gmail.com"), lost))
        assertEquals(GoogleRowState.NeedsReconnect(listOf("me@gmail.com")), googleRowState(state))
        assertEquals("Reconnect needed", accountStatusLabel(lost))
        assertEquals("Connected", accountStatusLabel(gmail("work@gmail.com")))
        assertEquals("Inactive", accountStatusLabel(lost.copy(is_active = false)))
    }

    @Test
    fun `sync reports what the backend really returned`() {
        // Exactly what POST /connected-accounts/sync-all returns. The app used to read
        // fields the backend never sends, so every sync showed 0 new messages.
        val payload = """[
            {"account_id":"1","account_label":"Work","synced_count":3,"status":"success","message":"ok"},
            {"account_id":"2","account_label":"Personal","synced_count":0,"status":"needs_reauth","message":"x"},
            {"account_id":"3","account_label":"Yahoo","synced_count":0,"status":"error","message":"x"}]"""
        val results = json.decodeFromString(ListSerializer(SyncAccountResult.serializer()), payload)
        assertEquals(
            "Sync complete — 3 new messages. Reconnect Personal to keep syncing its email. " +
                "We couldn't sync Yahoo. Please try again.",
            syncSummary(results)
        )
        assertEquals("We couldn't sync Yahoo. Please try again.", syncSummary(results.takeLast(1)))
        assertEquals("There's no email account to sync yet.", syncSummary(emptyList()))
    }
}
