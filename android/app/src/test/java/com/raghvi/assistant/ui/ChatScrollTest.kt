package com.raghvi.assistant.ui

import com.raghvi.assistant.ui.chat.ChatScroll
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ChatScrollTest {
    @Test
    fun `own message always jumps to the bottom`() {
        assertTrue(ChatScroll.shouldScrollToNewest(newestIsFromUser = true, firstVisibleIndex = 0))
        assertTrue(ChatScroll.shouldScrollToNewest(newestIsFromUser = true, firstVisibleIndex = 30))
    }

    @Test
    fun `reply follows only when the user is at the bottom`() {
        assertTrue(ChatScroll.shouldScrollToNewest(newestIsFromUser = false, firstVisibleIndex = 0))
        assertTrue(ChatScroll.shouldScrollToNewest(newestIsFromUser = false, firstVisibleIndex = 1))
    }

    @Test
    fun `reply never pulls away someone reading older messages`() {
        assertFalse(ChatScroll.shouldScrollToNewest(newestIsFromUser = false, firstVisibleIndex = 5))
    }
}
