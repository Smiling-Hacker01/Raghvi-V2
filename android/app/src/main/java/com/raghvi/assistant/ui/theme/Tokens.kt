package com.raghvi.assistant.ui.theme

import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Shapes
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.ReadOnlyComposable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp

/**
 * Raghvi design tokens. Screens use these instead of raw numbers so spacing, corners
 * and sizes stay consistent; colours come from MaterialTheme.colorScheme plus the few
 * semantic roles in [RaghviColors].
 */

/** Spacing on a 4 dp grid. */
object Spacing {
    val xxs = 2.dp
    val xs = 4.dp
    val sm = 8.dp
    val md = 12.dp
    val lg = 16.dp
    val xl = 24.dp
    val xxl = 32.dp
    val xxxl = 48.dp

    /** Horizontal padding of every screen's content. */
    val screen = lg

    /** Inner padding of cards. */
    val card = lg
}

/** Fixed sizes for controls and icons. */
object Sizes {
    /** Smallest touch target (accessibility). */
    val touchTarget = 48.dp
    val iconXs = 12.dp
    val iconSm = 16.dp
    val iconMd = 20.dp
    val iconLg = 24.dp
    val avatar = 40.dp
    val progressSm = 16.dp
    val hairline = 1.dp

    /** Widest a column of content gets, so lists stay readable on tablets and in landscape. */
    val contentMax = 640.dp
}

/** Corner radii. Cards use medium, sheets and the composer large, pills full. */
val RaghviShapes = Shapes(
    extraSmall = RoundedCornerShape(4.dp),
    small = RoundedCornerShape(8.dp),
    medium = RoundedCornerShape(12.dp),
    large = RoundedCornerShape(16.dp),
    extraLarge = RoundedCornerShape(24.dp)
)

/** Chat bubbles: rounded, with a small corner on the speaker's side. */
object BubbleShapes {
    private val r = 18.dp
    private val tail = 4.dp
    val user = RoundedCornerShape(topStart = r, topEnd = r, bottomStart = r, bottomEnd = tail)
    val assistant = RoundedCornerShape(topStart = r, topEnd = r, bottomStart = tail, bottomEnd = r)
}

/** Semantic colours Material 3 has no role for. */
@Immutable
data class RaghviColors(
    val success: Color,
    val onSuccess: Color,
    val successContainer: Color,
    val onSuccessContainer: Color,
    val warning: Color,
    val onWarning: Color,
    val warningContainer: Color,
    val onWarningContainer: Color
)

val LightRaghviColors = RaghviColors(
    success = Color(0xFF1E6B3A),
    onSuccess = Color(0xFFFFFFFF),
    successContainer = Color(0xFFC8F0D2),
    onSuccessContainer = Color(0xFF00210D),
    warning = Color(0xFF8A5100),
    onWarning = Color(0xFFFFFFFF),
    warningContainer = Color(0xFFFFDDB6),
    onWarningContainer = Color(0xFF2C1700)
)

val DarkRaghviColors = RaghviColors(
    success = Color(0xFF8FD8A6),
    onSuccess = Color(0xFF00391A),
    successContainer = Color(0xFF005228),
    onSuccessContainer = Color(0xFFC8F0D2),
    warning = Color(0xFFFFB95E),
    onWarning = Color(0xFF492900),
    warningContainer = Color(0xFF693C00),
    onWarningContainer = Color(0xFFFFDDB6)
)

val LocalRaghviColors = staticCompositionLocalOf { LightRaghviColors }

/** Access as `RaghviTheme.colors.success`. */
object RaghviTheme {
    val colors: RaghviColors
        @Composable @ReadOnlyComposable get() = LocalRaghviColors.current
}
