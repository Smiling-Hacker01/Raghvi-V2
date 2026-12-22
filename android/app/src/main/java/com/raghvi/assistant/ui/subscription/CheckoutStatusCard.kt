package com.raghvi.assistant.ui.subscription

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.ErrorOutline
import androidx.compose.material.icons.filled.Info
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import com.raghvi.assistant.ui.theme.Sizes
import com.raghvi.assistant.ui.theme.Spacing

/**
 * What happened to the payment the user just made, with the next step they can take:
 * a spinner while it is checked or confirmed, then Premium, or "not completed" /
 * "didn't go through" with Try again, or Check again when it is still unknown.
 */
@Composable
fun CheckoutStatusCard(
    state: CheckoutState,
    onTryAgain: () -> Unit,
    onCheckAgain: () -> Unit,
    onDismiss: () -> Unit,
    modifier: Modifier = Modifier
) {
    val (title, body) = CheckoutConfirmation.message(state)
    val working = state == CheckoutState.CHECKING || state == CheckoutState.CONFIRMING
    val colors = when (state) {
        CheckoutState.ACTIVE -> CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.primaryContainer,
            contentColor = MaterialTheme.colorScheme.onPrimaryContainer
        )
        CheckoutState.NOT_PAID, CheckoutState.CANCELLED -> CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.errorContainer,
            contentColor = MaterialTheme.colorScheme.onErrorContainer
        )
        else -> CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerHigh)
    }
    Card(
        modifier = modifier
            .fillMaxWidth()
            .semantics { liveRegion = LiveRegionMode.Polite },
        colors = colors
    ) {
        Column(Modifier.padding(Spacing.lg)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                if (working) {
                    CircularProgressIndicator(modifier = Modifier.size(Sizes.iconMd), strokeWidth = Spacing.xxs)
                } else {
                    Icon(
                        imageVector = when (state) {
                            CheckoutState.ACTIVE -> Icons.Default.CheckCircle
                            CheckoutState.NOT_PAID, CheckoutState.CANCELLED -> Icons.Default.ErrorOutline
                            else -> Icons.Default.Info
                        },
                        contentDescription = null,
                        modifier = Modifier.size(Sizes.iconLg)
                    )
                }
                Spacer(Modifier.width(Spacing.md))
                Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            }
            Spacer(Modifier.height(Spacing.sm))
            Text(body, style = MaterialTheme.typography.bodyMedium)

            val tryAgain = CheckoutConfirmation.canTryAgain(state)
            val checkAgain = CheckoutConfirmation.canCheckAgain(state)
            if (!working) {
                Spacer(Modifier.height(Spacing.md))
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(Spacing.sm, Alignment.End),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    TextButton(onClick = onDismiss) { Text(if (state == CheckoutState.ACTIVE) "Done" else "Close") }
                    if (checkAgain) {
                        if (tryAgain) {
                            OutlinedButton(onClick = onCheckAgain) { Text("Check again") }
                        } else {
                            Button(onClick = onCheckAgain) { Text("Check again") }
                        }
                    }
                    if (tryAgain) Button(onClick = onTryAgain) { Text("Try again") }
                }
            }
        }
    }
}
