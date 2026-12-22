package com.raghvi.assistant.ui.subscription

import kotlinx.coroutines.delay

/** Where the payment the user just made stands, as the paywall shows it. */
enum class CheckoutState {
    /** Asking the backend; nothing known yet. */
    CHECKING,

    /** Paid, and the provider is still confirming it. */
    CONFIRMING,

    /** Premium is on. */
    ACTIVE,

    /** The payment page was left without paying. */
    NOT_PAID,

    /** The payment was cancelled or failed. */
    CANCELLED,

    /** Paid, but still not confirmed after [CheckoutConfirmation.MAX_WAIT_MS]. */
    TAKING_LONG,

    /** The backend or provider couldn't be reached. */
    UNREACHABLE
}

/**
 * After the user comes back from the payment page, follow the checkout with the backend
 * (which asks the payment provider) until it is settled, so the screen says what really
 * happened: Premium on, still confirming, not paid, or cancelled. The provider's webhook
 * turns Premium on as well; whichever is first, the next check sees it.
 */
object CheckoutConfirmation {

    /** Quick checks first, while a just-made payment settles. */
    const val FAST_INTERVAL_MS = 3_000L
    const val FAST_CHECKS = 15

    /** Then slower, for as long as a confirming payment may reasonably take. */
    const val SLOW_INTERVAL_MS = 15_000L
    const val MAX_WAIT_MS = 10 * 60_000L

    /**
     * A UPI payment can take a few seconds to reach the provider after the user returns,
     * so "not paid" is only believed once it has been seen this many times in a row.
     */
    const val NOT_PAID_CHECKS = 4
    const val FAILED_CHECKS = 5

    fun stateFor(status: String?): CheckoutState? = when (status) {
        "active" -> CheckoutState.ACTIVE
        "processing" -> CheckoutState.CONFIRMING
        "not_paid" -> CheckoutState.NOT_PAID
        "cancelled" -> CheckoutState.CANCELLED
        else -> null
    }

    fun interval(check: Int): Long = if (check < FAST_CHECKS) FAST_INTERVAL_MS else SLOW_INTERVAL_MS

    /**
     * Check until the checkout is settled and return the final state. [onState] gets the
     * state to show meanwhile (CHECKING, then CONFIRMING once the payment is seen).
     */
    suspend fun follow(
        check: suspend () -> String?,
        onState: (CheckoutState) -> Unit = {},
        wait: suspend (Long) -> Unit = { delay(it) }
    ): CheckoutState {
        var waited = 0L
        var notPaid = 0
        var failed = 0
        var checkNo = 0
        onState(CheckoutState.CHECKING)
        while (true) {
            val state = stateFor(runCatching { check() }.getOrNull())
            failed = if (state == null) failed + 1 else 0
            notPaid = if (state == CheckoutState.NOT_PAID) notPaid + 1 else 0
            when {
                state == CheckoutState.ACTIVE || state == CheckoutState.CANCELLED -> return state
                notPaid >= NOT_PAID_CHECKS -> return CheckoutState.NOT_PAID
                failed >= FAILED_CHECKS -> return CheckoutState.UNREACHABLE
                state == CheckoutState.CONFIRMING -> onState(CheckoutState.CONFIRMING)
            }
            if (waited >= MAX_WAIT_MS) return CheckoutState.TAKING_LONG
            val pause = interval(checkNo++)
            wait(pause)
            waited += pause
        }
    }

    /** What the screen says for [state]: a title and a line under it. */
    fun message(state: CheckoutState): Pair<String, String> = when (state) {
        CheckoutState.CHECKING -> "Checking your payment…" to "This only takes a moment."
        CheckoutState.CONFIRMING ->
            "Confirming your payment…" to
                "We've got your payment and are confirming it. This can take a few minutes — Premium turns on here as soon as it's done."
        CheckoutState.ACTIVE -> "You're all set!" to "Welcome to Raghvi Premium."
        CheckoutState.NOT_PAID ->
            "Payment not completed" to
                "We didn't receive a payment, so you haven't been subscribed. If money left your account, tap Check again in a few minutes."
        CheckoutState.CANCELLED ->
            "Payment didn't go through" to
                "This payment was cancelled or declined, so you haven't been subscribed."
        CheckoutState.TAKING_LONG ->
            "Still confirming your payment" to
                "This is taking longer than usual. Premium will turn on as soon as it's confirmed — tap Check again any time."
        CheckoutState.UNREACHABLE ->
            "Couldn't check your payment" to
                "We couldn't reach our servers. Check your connection and tap Check again."
    }

    /** States the user can act on: try paying again and/or check again. */
    fun canTryAgain(state: CheckoutState) =
        state == CheckoutState.NOT_PAID || state == CheckoutState.CANCELLED

    fun canCheckAgain(state: CheckoutState) = state == CheckoutState.NOT_PAID ||
        state == CheckoutState.TAKING_LONG || state == CheckoutState.UNREACHABLE
}
