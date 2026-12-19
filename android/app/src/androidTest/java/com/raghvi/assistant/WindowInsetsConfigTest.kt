package com.raghvi.assistant

import android.content.ComponentName
import android.view.WindowManager
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Regression guard for the chat keyboard gap.
 *
 * Without adjustResize the system pans the whole window up when the keyboard opens,
 * while the chat composer's imePadding() lifts it again. The two lifts stack, leaving a
 * keyboard-sized gap under the composer and pushing the top bar under the status bar.
 */
@RunWith(AndroidJUnit4::class)
class WindowInsetsConfigTest {

    @Test
    fun mainActivityResizesForKeyboardInsteadOfPanning() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val info = context.packageManager.getActivityInfo(
            ComponentName(context, MainActivity::class.java),
            0
        )

        assertEquals(
            WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE,
            info.softInputMode and WindowManager.LayoutParams.SOFT_INPUT_MASK_ADJUST
        )
    }
}
