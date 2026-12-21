package com.raghvi.assistant.ui.subscription

import com.raghvi.assistant.network.SubscriptionPlan
import kotlin.math.roundToLong

private val ANNUAL_CYCLES = setOf("yearly", "annually", "annual", "year")

internal val SubscriptionPlan.isAnnual: Boolean
    get() = billing_cycle.lowercase() in ANNUAL_CYCLES

private val SubscriptionPlan.paidInr: Double?
    get() = price_inr?.takeIf { it > 0.0 }

/** Rupees saved by paying yearly instead of twelve monthly payments; null if there is no saving. */
internal fun annualSaving(plan: SubscriptionPlan, plans: List<SubscriptionPlan>): Long? {
    if (!plan.isAnnual) return null
    val yearly = plan.paidInr ?: return null
    val monthly = plans.firstOrNull { !it.isAnnual && it.paidInr != null }?.paidInr ?: return null
    // Rounded down, so the badge never promises more than the real saving.
    return (monthly * 12 - yearly).toLong().takeIf { it > 0 }
}

/** An annual plan's price per month, to the nearest rupee; null for other plans. */
internal fun monthlyEquivalent(plan: SubscriptionPlan): Long? =
    if (plan.isAnnual) plan.paidInr?.let { (it / 12).roundToLong() } else null
