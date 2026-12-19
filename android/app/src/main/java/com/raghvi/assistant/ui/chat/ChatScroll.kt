package com.raghvi.assistant.ui.chat

/**
 * When the chat list (newest message at the bottom, index 0 of a reversed list) should
 * jump to the newest message.
 *
 * Always after the user sends something. For Raghvi's replies, only when the user is
 * already at or next to the bottom, so reading older messages is never interrupted.
 * The keyboard opening never scrolls: the reversed list keeps the bottom in place.
 */
object ChatScroll {
    /** How far up (in items) still counts as "at the bottom". */
    const val NEAR_BOTTOM = 1

    fun shouldScrollToNewest(newestIsFromUser: Boolean, firstVisibleIndex: Int): Boolean =
        newestIsFromUser || firstVisibleIndex <= NEAR_BOTTOM
}
