package com.raghvi.assistant.ui.subscription

import android.util.Log
import androidx.lifecycle.SavedStateHandle
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.raghvi.assistant.network.ApiClient
import com.raghvi.assistant.network.CheckoutSessionRequest
import com.raghvi.assistant.network.ConfirmCheckoutRequest
import com.raghvi.assistant.network.SubscriptionPlan
import com.raghvi.assistant.network.friendlyError
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import retrofit2.HttpException

/**
 * Deep-link callbacks handed to the payment provider. Razorpay (and later any
 * web checkout) redirects here after the user finishes or abandons payment, so
 * the Custom Tab can bounce straight back into the app.
 */
object BillingLinks {
    const val SCHEME = "raghvi"
    const val SUCCESS_URL = "$SCHEME://billing/success"
    const val CANCEL_URL = "$SCHEME://billing/cancel"
}

data class SubscriptionUiState(
    val isLoading: Boolean = false,
    val plans: List<SubscriptionPlan> = emptyList(),
    val currentPlanId: String? = null,
    val isPremium: Boolean = false,
    // A real paying subscriber (not merely on the free trial). Trial users still
    // see enabled plan buttons so they can subscribe before the trial ends.
    val isPaidSubscriber: Boolean = false,
    val inTrial: Boolean = false,
    val trialDaysRemaining: Int = 0,
    val submittingPlanId: String? = null,
    /** Where the payment the user just made stands; null when there is none to show. */
    val checkoutState: CheckoutState? = null,
    val statusMessage: String? = null,
    val errorMessage: String? = null
)

class SubscriptionViewModel(private val saved: SavedStateHandle) : ViewModel() {

    // The checkout the user is paying for (and its plan, to try again), kept across the
    // app being closed while the payment page is open. Cleared once it is settled.
    private var pendingCheckout: String?
        get() = saved[PENDING_CHECKOUT]
        set(value) { saved[PENDING_CHECKOUT] = value }
    private var pendingPlan: String?
        get() = saved[PENDING_PLAN]
        set(value) { saved[PENDING_PLAN] = value }
    private var pendingSince: Long
        get() = saved[PENDING_SINCE] ?: 0L
        set(value) { saved[PENDING_SINCE] = value }

    private var following: Job? = null

    private val _uiState = MutableStateFlow(SubscriptionUiState())
    val uiState: StateFlow<SubscriptionUiState> = _uiState.asStateFlow()

    // One-shot URL for the screen to open in a Custom Tab. Cleared once consumed.
    private val _checkoutUrl = MutableStateFlow<String?>(null)
    val checkoutUrl: StateFlow<String?> = _checkoutUrl.asStateFlow()

    init {
        refresh()
    }

    fun refresh() {
        viewModelScope.launch {
            _uiState.update { it.copy(isLoading = true, errorMessage = null) }
            try {
                val planList = ApiClient.authApi.getSubscriptionPlans()
                // Stats carries trial / premium state; it never fails for a valid user.
                val stats = runCatching { ApiClient.authApi.getSubscriptionStats() }.getOrNull()
                val paid = (stats?.has_premium_access ?: false) && !(stats?.in_trial ?: false)
                if (paid && pendingCheckout != null) {
                    // The webhook got there first: the payment card shows the good news.
                    following?.cancel()
                    forgetCheckout()
                }
                _uiState.update {
                    it.copy(
                        checkoutState = if (paid && it.checkoutState != null) CheckoutState.ACTIVE else it.checkoutState,
                        isLoading = false,
                        // Only paid plans belong on the paywall; the free tier is implicit.
                        plans = planList.plans.filter { p -> p.id != "free" && isPaid(p) },
                        currentPlanId = planList.user_current_plan,
                        isPremium = stats?.has_premium_access ?: false,
                        isPaidSubscriber = (stats?.has_premium_access ?: false) && !(stats?.in_trial ?: false),
                        inTrial = stats?.in_trial ?: false,
                        trialDaysRemaining = stats?.trial_days_remaining ?: 0
                    )
                }
            } catch (e: Exception) {
                Log.e("SubscriptionViewModel", "Failed to load plans", e)
                _uiState.update {
                    it.copy(
                        isLoading = false,
                        errorMessage = friendlyError(e, "We couldn't load the plans. Please try again.")
                    )
                }
            }
        }
    }

    /**
     * Start a web (Razorpay) checkout for [plan]. On success the backend returns a
     * hosted checkout URL which the screen opens in a Custom Tab.
     */
    fun startCheckout(plan: SubscriptionPlan) {
        if (_uiState.value.submittingPlanId != null) return
        viewModelScope.launch {
            _uiState.update { it.copy(submittingPlanId = plan.id, errorMessage = null) }
            try {
                val session = ApiClient.authApi.upgradeSubscription(
                    CheckoutSessionRequest(
                        plan_id = plan.id,
                        success_url = BillingLinks.SUCCESS_URL,
                        cancel_url = BillingLinks.CANCEL_URL
                    )
                )
                pendingCheckout = session.session_id
                pendingPlan = plan.id
                pendingSince = System.currentTimeMillis()
                _uiState.update { it.copy(checkoutState = null, statusMessage = null) }
                _checkoutUrl.value = session.checkout_url
                _uiState.update { it.copy(submittingPlanId = null) }
            } catch (e: Exception) {
                Log.e("SubscriptionViewModel", "Checkout failed", e)
                val message = if (e is HttpException && e.code() == 409) {
                    "You already have an active subscription."
                } else {
                    friendlyError(e, "We couldn't start the payment. Please try again.")
                }
                _uiState.update { it.copy(submittingPlanId = null, errorMessage = message) }
            }
        }
    }

    /** Called once the screen has launched the Custom Tab. */
    fun checkoutUrlConsumed() {
        _checkoutUrl.value = null
    }

    /**
     * The user is back on this screen. After a checkout, follow it with the backend
     * (which asks the payment provider) and show what really happened: Premium on, still
     * confirming, not paid or cancelled. Otherwise just refresh.
     */
    fun onReturnFromCheckout() {
        val sessionId = pendingCheckout
        if (sessionId == null || System.currentTimeMillis() - pendingSince > PENDING_FOR_MS) {
            forgetCheckout()
            return refresh()
        }
        if (following?.isActive == true) return
        following = viewModelScope.launch {
            val final = CheckoutConfirmation.follow(
                check = { ApiClient.authApi.confirmCheckout(ConfirmCheckoutRequest(sessionId)).status },
                onState = { state -> _uiState.update { it.copy(checkoutState = state) } }
            )
            // A settled payment is not followed again; one still pending is, next time.
            if (final != CheckoutState.TAKING_LONG && final != CheckoutState.UNREACHABLE &&
                final != CheckoutState.NOT_PAID
            ) {
                forgetCheckout()
            }
            _uiState.update {
                if (final == CheckoutState.ACTIVE) {
                    it.copy(checkoutState = final, isPremium = true, isPaidSubscriber = true)
                } else {
                    it.copy(checkoutState = final)
                }
            }
            refresh()
        }
    }

    /** "Check again": the user says they paid, or the last check couldn't get through. */
    fun checkAgain() {
        following?.cancel()
        onReturnFromCheckout()
    }

    /** "Try again": a new checkout for the same plan. */
    fun tryAgain() {
        val plan = _uiState.value.plans.firstOrNull { it.id == pendingPlan }
            ?: _uiState.value.plans.firstOrNull()
        following?.cancel()
        forgetCheckout()
        _uiState.update { it.copy(checkoutState = null) }
        plan?.let { startCheckout(it) }
    }

    /**
     * Close the payment card. The checkout is not followed again; if it was paid after
     * all, the provider's webhook still turns Premium on.
     */
    fun dismissCheckout() {
        following?.cancel()
        forgetCheckout()
        _uiState.update { it.copy(checkoutState = null) }
    }

    private fun forgetCheckout() {
        pendingCheckout = null
        pendingPlan = null
        pendingSince = 0L
    }

    fun clearStatus() {
        _uiState.update { it.copy(statusMessage = null, errorMessage = null) }
    }

    private companion object {
        const val PENDING_CHECKOUT = "pending_checkout"
        const val PENDING_PLAN = "pending_plan"
        const val PENDING_SINCE = "pending_since"
        // After this a checkout is old news: a payment made then has long been confirmed.
        const val PENDING_FOR_MS = 30 * 60_000L
    }

    private fun isPaid(plan: SubscriptionPlan): Boolean =
        plan.price_usd > 0.0 || (plan.price_inr ?: 0.0) > 0.0
}
