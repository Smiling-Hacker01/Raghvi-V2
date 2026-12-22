package com.raghvi.assistant.ui.subscription

import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CheckoutConfirmationTest {

    private val waits = mutableListOf<Long>()
    private val shown = mutableListOf<CheckoutState>()

    private fun follow(vararg answers: String?): CheckoutState = runBlocking {
        val queue = ArrayDeque(answers.toList())
        CheckoutConfirmation.follow(
            check = {
                val next = if (queue.size > 1) queue.removeFirst() else queue.first()
                next ?: throw RuntimeException("503")
            },
            onState = { shown += it },
            wait = { waits += it }
        )
    }

    @Test
    fun paidPaymentEndsActiveAndShowsConfirmingMeanwhile() {
        assertEquals(CheckoutState.ACTIVE, follow("processing", "processing", "active"))
        assertEquals(
            listOf(CheckoutState.CHECKING, CheckoutState.CONFIRMING, CheckoutState.CONFIRMING),
            shown
        )
        assertEquals(listOf(3_000L, 3_000L), waits)
    }

    @Test
    fun leavingThePaymentPageIsNotCompletedAfterAShortGrace() {
        assertEquals(CheckoutState.NOT_PAID, follow("not_paid"))
        // Seen four times in a row (UPI can lag a few seconds), not on the first answer.
        assertEquals(CheckoutConfirmation.NOT_PAID_CHECKS - 1, waits.size)
    }

    @Test
    fun aUpiPaymentThatArrivesLateIsStillCaught() {
        assertEquals(CheckoutState.ACTIVE, follow("not_paid", "not_paid", "processing", "active"))
    }

    @Test
    fun cancelledIsReportedAtOnce() {
        assertEquals(CheckoutState.CANCELLED, follow("cancelled"))
        assertTrue(waits.isEmpty())
    }

    @Test
    fun failedChecksAreRetriedThenReported() {
        assertEquals(CheckoutState.ACTIVE, follow(null, null, "active"))
        waits.clear()
        assertEquals(CheckoutState.UNREACHABLE, follow(null))
        assertEquals(CheckoutConfirmation.FAILED_CHECKS - 1, waits.size)
    }

    @Test
    fun aPaymentStillConfirmingAfterTenMinutesIsTakingLong() {
        assertEquals(CheckoutState.TAKING_LONG, follow("processing"))
        assertTrue(waits.sum() >= CheckoutConfirmation.MAX_WAIT_MS)
        // Quick checks first, then slower ones.
        assertEquals(CheckoutConfirmation.FAST_INTERVAL_MS, waits.first())
        assertEquals(CheckoutConfirmation.SLOW_INTERVAL_MS, waits.last())
    }

    @Test
    fun everyEndStateTellsTheUserWhatTheyCanDo() {
        assertTrue(CheckoutConfirmation.canTryAgain(CheckoutState.NOT_PAID))
        assertTrue(CheckoutConfirmation.canCheckAgain(CheckoutState.NOT_PAID))
        assertTrue(CheckoutConfirmation.canTryAgain(CheckoutState.CANCELLED))
        assertFalse(CheckoutConfirmation.canCheckAgain(CheckoutState.CANCELLED))
        assertTrue(CheckoutConfirmation.canCheckAgain(CheckoutState.TAKING_LONG))
        assertTrue(CheckoutConfirmation.canCheckAgain(CheckoutState.UNREACHABLE))
        assertFalse(CheckoutConfirmation.canTryAgain(CheckoutState.ACTIVE))
        CheckoutState.entries.forEach { state ->
            val (title, body) = CheckoutConfirmation.message(state)
            assertTrue(title.isNotBlank() && body.isNotBlank())
        }
        assertTrue(CheckoutConfirmation.message(CheckoutState.NOT_PAID).second.contains("haven't been subscribed"))
    }
}
