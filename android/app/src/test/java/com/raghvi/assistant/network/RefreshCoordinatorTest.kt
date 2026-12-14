package com.raghvi.assistant.network

import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * Locks in the single-flight refresh decision that stops concurrent 401s from each
 * refreshing the (rotating) refresh token and wiping a freshly-saved session.
 */
class RefreshCoordinatorTest {

    @Test
    fun refreshesWhenStoredTokenUnchanged() {
        // We 401'd on "A" and "A" is still the stored token — we are the first responder.
        assertEquals(
            RefreshAction.REFRESH,
            RefreshCoordinator.decide(attachedToken = "A", currentToken = "A"),
        )
    }

    @Test
    fun reusesWhenAnotherRequestAlreadyRotated() {
        // We 401'd on "A" but the store now holds "B" — a concurrent request refreshed.
        assertEquals(
            RefreshAction.REUSE_CURRENT,
            RefreshCoordinator.decide(attachedToken = "A", currentToken = "B"),
        )
    }

    @Test
    fun refreshesWhenStoredTokenIsNull() {
        assertEquals(
            RefreshAction.REFRESH,
            RefreshCoordinator.decide(attachedToken = "A", currentToken = null),
        )
    }

    @Test
    fun refreshesWhenStoredTokenIsBlank() {
        assertEquals(
            RefreshAction.REFRESH,
            RefreshCoordinator.decide(attachedToken = "A", currentToken = "   "),
        )
    }
}
