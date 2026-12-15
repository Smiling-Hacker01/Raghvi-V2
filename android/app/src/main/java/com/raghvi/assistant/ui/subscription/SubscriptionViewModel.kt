package com.raghvi.assistant.ui.subscription

import android.util.Log
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.raghvi.assistant.network.ApiClient
import com.raghvi.assistant.network.CheckoutSessionRequest
import com.raghvi.assistant.network.SubscriptionPlan
import com.raghvi.assistant.network.friendlyError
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
    val statusMessage: String? = null,
    val errorMessage: String? = null
)

class SubscriptionViewModel : ViewModel() {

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
                _uiState.update {
                    it.copy(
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
     * Re-check the subscription after the user returns from the payment flow. If it
     * is now active we surface a success message; otherwise we stay quiet (they may
     * have cancelled).
     */
    fun onReturnFromCheckout() {
        viewModelScope.launch {
            val stats = runCatching { ApiClient.authApi.getSubscriptionStats() }.getOrNull() ?: return@launch
            if (stats.has_premium_access && !stats.in_trial) {
                _uiState.update {
                    it.copy(
                        isPremium = true,
                        isPaidSubscriber = true,
                        statusMessage = "You're all set — welcome to Raghvi Premium!"
                    )
                }
            }
            refresh()
        }
    }

    fun clearStatus() {
        _uiState.update { it.copy(statusMessage = null, errorMessage = null) }
    }

    private fun isPaid(plan: SubscriptionPlan): Boolean =
        plan.price_usd > 0.0 || (plan.price_inr ?: 0.0) > 0.0
}
