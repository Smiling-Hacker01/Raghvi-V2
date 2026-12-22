package com.raghvi.assistant.ui.subscription

import com.raghvi.assistant.ui.theme.Sizes
import com.raghvi.assistant.ui.theme.Spacing
import android.net.Uri
import androidx.browser.customtabs.CustomTabsIntent
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.WorkspacePremium
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.collectAsState
import com.raghvi.assistant.network.SubscriptionPlan

private val PREMIUM_BENEFITS = listOf(
    "Natural Hindi & Hinglish voice conversations",
    "Clone your own voice for Raghvi",
    "Meeting notes, action items & summaries",
    "Email & WhatsApp drafting assistance",
    "Daily briefings and smart reminders",
    "Connect Gmail, Calendar & more"
)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PaywallScreen(
    onNavigateBack: () -> Unit = {},
    viewModel: SubscriptionViewModel = viewModel()
) {
    val uiState by viewModel.uiState.collectAsState()
    val checkoutUrl by viewModel.checkoutUrl.collectAsState()
    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current

    // Launch the hosted checkout in a Custom Tab when the ViewModel produces a URL.
    LaunchedEffect(checkoutUrl) {
        val url = checkoutUrl ?: return@LaunchedEffect
        runCatching {
            CustomTabsIntent.Builder().build().launchUrl(context, Uri.parse(url))
        }
        viewModel.checkoutUrlConsumed()
    }

    // Re-check subscription state whenever the user comes back to this screen
    // (e.g. after finishing payment in the Custom Tab).
    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_RESUME) {
                viewModel.onReturnFromCheckout()
            }
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Go Premium", fontWeight = FontWeight.Bold) },
                navigationIcon = {
                    IconButton(onClick = onNavigateBack) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back")
                    }
                },
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = MaterialTheme.colorScheme.surfaceContainer
                )
            )
        }
    ) { padding ->
        Box(modifier = Modifier.fillMaxSize().padding(padding)) {
            if (uiState.isLoading && uiState.plans.isEmpty()) {
                CircularProgressIndicator(modifier = Modifier.align(Alignment.Center))
            } else {
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .verticalScroll(rememberScrollState())
                        .padding(horizontal = 20.dp, vertical = Spacing.lg),
                    horizontalAlignment = Alignment.CenterHorizontally
                ) {
                    Icon(
                        imageVector = Icons.Default.WorkspacePremium,
                        contentDescription = null,
                        tint = MaterialTheme.colorScheme.primary,
                        modifier = Modifier.size(56.dp)
                    )
                    Spacer(Modifier.height(Spacing.sm))
                    Text(
                        "Unlock the full Raghvi",
                        style = MaterialTheme.typography.headlineSmall,
                        fontWeight = FontWeight.Bold,
                        textAlign = TextAlign.Center
                    )
                    Spacer(Modifier.height(Spacing.xs))
                    Text(
                        "One subscription for voice, meetings, reminders and more.",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        textAlign = TextAlign.Center
                    )

                    if (uiState.inTrial && uiState.trialDaysRemaining > 0) {
                        Spacer(Modifier.height(Spacing.md))
                        TrialBanner(daysRemaining = uiState.trialDaysRemaining)
                    }

                    uiState.checkoutState?.let { state ->
                        Spacer(Modifier.height(Spacing.md))
                        CheckoutStatusCard(
                            state = state,
                            onTryAgain = viewModel::tryAgain,
                            onCheckAgain = viewModel::checkAgain,
                            onDismiss = viewModel::dismissCheckout
                        )
                    }

                    if (uiState.isPaidSubscriber && uiState.checkoutState == null) {
                        Spacer(Modifier.height(Spacing.md))
                        Surface(
                            shape = MaterialTheme.shapes.medium,
                            color = MaterialTheme.colorScheme.primaryContainer
                        ) {
                            Text(
                                "You're on Premium. Thank you!",
                                modifier = Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.md),
                                color = MaterialTheme.colorScheme.onPrimaryContainer,
                                fontWeight = FontWeight.SemiBold
                            )
                        }
                    }

                    Spacer(Modifier.height(20.dp))

                    uiState.plans.forEach { plan ->
                        PlanCard(
                            plan = plan,
                            saving = annualSaving(plan, uiState.plans),
                            isCurrent = plan.id == uiState.currentPlanId,
                            isSubmitting = uiState.submittingPlanId == plan.id,
                            // Not while a payment is being checked: it may already be paid.
                            enabled = uiState.submittingPlanId == null && !uiState.isPaidSubscriber &&
                                uiState.checkoutState != CheckoutState.CHECKING &&
                                uiState.checkoutState != CheckoutState.CONFIRMING,
                            onSubscribe = { viewModel.startCheckout(plan) }
                        )
                        Spacer(Modifier.height(Spacing.lg))
                    }

                    Spacer(Modifier.height(Spacing.sm))
                    BenefitsList()

                    uiState.errorMessage?.let {
                        Spacer(Modifier.height(Spacing.lg))
                        Text(
                            it,
                            color = MaterialTheme.colorScheme.error,
                            style = MaterialTheme.typography.bodySmall,
                            textAlign = TextAlign.Center
                        )
                    }
                    uiState.statusMessage?.let {
                        Spacer(Modifier.height(Spacing.lg))
                        Text(
                            it,
                            color = MaterialTheme.colorScheme.primary,
                            style = MaterialTheme.typography.bodyMedium,
                            fontWeight = FontWeight.SemiBold,
                            textAlign = TextAlign.Center
                        )
                    }

                    Spacer(Modifier.height(Spacing.xl))
                    Text(
                        "Billed securely. Cancel anytime from Settings.",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        textAlign = TextAlign.Center
                    )
                    Spacer(Modifier.height(Spacing.lg))
                }
            }
        }
    }
}

@Composable
private fun TrialBanner(daysRemaining: Int) {
    Surface(
        shape = MaterialTheme.shapes.medium,
        color = MaterialTheme.colorScheme.tertiaryContainer,
        modifier = Modifier.fillMaxWidth()
    ) {
        Text(
            text = if (daysRemaining == 1) {
                "Your free trial ends tomorrow — subscribe to keep your access."
            } else {
                "$daysRemaining days left in your free trial."
            },
            modifier = Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.md),
            color = MaterialTheme.colorScheme.onTertiaryContainer,
            style = MaterialTheme.typography.bodyMedium,
            fontWeight = FontWeight.Medium,
            textAlign = TextAlign.Center
        )
    }
}

@Composable
private fun PlanCard(
    plan: SubscriptionPlan,
    saving: Long?,
    isCurrent: Boolean,
    isSubmitting: Boolean,
    enabled: Boolean,
    onSubscribe: () -> Unit
) {
    val isAnnual = plan.isAnnual
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = MaterialTheme.shapes.large,
        border = if (isAnnual) BorderStroke(2.dp, MaterialTheme.colorScheme.primary) else null,
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.surfaceContainerHigh
        )
    ) {
        Column(modifier = Modifier.padding(Spacing.lg)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween
            ) {
                Text(plan.name, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                if (saving != null) {
                    Surface(
                        shape = MaterialTheme.shapes.small,
                        color = MaterialTheme.colorScheme.primary
                    ) {
                        Text(
                            "Save ₹$saving",
                            modifier = Modifier.padding(horizontal = Spacing.sm, vertical = Spacing.xs),
                            color = MaterialTheme.colorScheme.onPrimary,
                            style = MaterialTheme.typography.labelSmall,
                            fontWeight = FontWeight.SemiBold
                        )
                    }
                }
            }
            Spacer(Modifier.height(Spacing.sm))
            Row(verticalAlignment = Alignment.Bottom) {
                Text(
                    priceLabel(plan),
                    style = MaterialTheme.typography.headlineMedium,
                    fontWeight = FontWeight.Bold,
                    color = MaterialTheme.colorScheme.primary
                )
                Spacer(Modifier.size(Spacing.xs))
                Text(
                    if (isAnnual) "/year" else "/month",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(bottom = Spacing.xs)
                )
            }
            monthlyEquivalent(plan)?.let { perMonth ->
                Text(
                    "Works out to about ₹$perMonth/month",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
            Spacer(Modifier.height(Spacing.lg))
            Button(
                onClick = onSubscribe,
                enabled = enabled && !isCurrent,
                modifier = Modifier.fillMaxWidth()
            ) {
                when {
                    isSubmitting -> CircularProgressIndicator(
                        modifier = Modifier.size(Sizes.iconMd),
                        strokeWidth = Spacing.xxs,
                        color = MaterialTheme.colorScheme.onPrimary
                    )
                    isCurrent -> Text("Current plan")
                    else -> Text("Choose ${plan.name}")
                }
            }
        }
    }
}

@Composable
private fun BenefitsList() {
    Column(modifier = Modifier.fillMaxWidth()) {
        Text(
            "Everything in Premium",
            style = MaterialTheme.typography.titleSmall,
            fontWeight = FontWeight.SemiBold
        )
        Spacer(Modifier.height(Spacing.md))
        PREMIUM_BENEFITS.forEach { benefit ->
            Row(
                modifier = Modifier.fillMaxWidth().padding(vertical = Spacing.xs),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Icon(
                    imageVector = Icons.Default.CheckCircle,
                    contentDescription = null,
                    tint = MaterialTheme.colorScheme.primary,
                    modifier = Modifier.size(Sizes.iconMd)
                )
                Spacer(Modifier.size(Spacing.md))
                Text(benefit, style = MaterialTheme.typography.bodyMedium)
            }
        }
    }
}

/** Prefer the local ₹ price; fall back to the USD price when INR is not set. */
private fun priceLabel(plan: SubscriptionPlan): String {
    val inr = plan.price_inr
    return if (inr != null && inr > 0.0) {
        "₹${formatAmount(inr)}"
    } else {
        "$${formatAmount(plan.price_usd)}"
    }
}

private fun formatAmount(amount: Double): String {
    val rounded = amount.toLong()
    return if (amount == rounded.toDouble()) rounded.toString() else String.format("%.2f", amount)
}
