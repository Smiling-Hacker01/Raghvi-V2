package com.raghvi.assistant.ui

import com.raghvi.assistant.network.SubscriptionPlan
import com.raghvi.assistant.ui.subscription.annualSaving
import com.raghvi.assistant.ui.subscription.monthlyEquivalent
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PlanPricingTest {
    private fun plan(id: String, inr: Double?, cycle: String) =
        SubscriptionPlan(id = id, name = id, price_inr = inr, billing_cycle = cycle)

    private val free = plan("free", 0.0, "monthly")
    private val monthly = plan("premium_monthly", 299.0, "monthly")
    private val annual = plan("premium_annual", 2999.0, "yearly")

    @Test
    fun `saving and monthly price come from the plan prices`() {
        assertEquals(589L, annualSaving(annual, listOf(free, monthly, annual)))
        assertEquals(250L, monthlyEquivalent(annual))
    }

    @Test
    fun `monthly plans show neither line`() {
        assertNull(annualSaving(monthly, listOf(monthly, annual)))
        assertNull(monthlyEquivalent(monthly))
    }

    @Test
    fun `no saving is claimed when there is none or it cannot be worked out`() {
        assertNull(annualSaving(annual, listOf(free, annual)))
        assertNull(annualSaving(plan("a", 3588.0, "yearly"), listOf(monthly)))
        assertNull(annualSaving(plan("a", null, "yearly"), listOf(monthly)))
        assertNull(monthlyEquivalent(plan("a", null, "yearly")))
    }
}
