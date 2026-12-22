package com.raghvi.assistant.ui.chat

import android.Manifest
import android.content.pm.PackageManager
import android.widget.Toast
import androidx.core.content.ContextCompat
import androidx.lifecycle.viewmodel.compose.viewModel
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.isImeVisible
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Logout
import androidx.compose.material.icons.automirrored.filled.Send
import androidx.compose.material.icons.filled.Alarm
import androidx.compose.material.icons.filled.AutoAwesome
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.MicOff
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.VolumeOff
import androidx.compose.material.icons.filled.VolumeUp
import androidx.compose.material.icons.filled.WorkspacePremium
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import android.content.Intent
import android.net.Uri
import androidx.compose.material.icons.filled.Chat
import androidx.compose.material.icons.filled.DeleteSweep
import androidx.compose.material.icons.filled.Email
import androidx.compose.material.icons.filled.VideoCall
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.OutlinedButton
import com.raghvi.assistant.actions.ActionDispatcher
import com.raghvi.assistant.actions.ClockActions
import com.raghvi.assistant.network.ActionProposalPayload
import com.raghvi.assistant.network.ChatMessage
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material.icons.automirrored.filled.VolumeOff
import androidx.compose.material.icons.automirrored.filled.VolumeUp
import androidx.compose.material.icons.filled.GraphicEq
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material3.AssistChip
import androidx.compose.material3.AssistChipDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Switch
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import com.raghvi.assistant.ui.components.StatusBanner
import com.raghvi.assistant.ui.components.TypingIndicator
import com.raghvi.assistant.ui.theme.BubbleShapes
import com.raghvi.assistant.ui.theme.Sizes
import com.raghvi.assistant.ui.theme.Spacing
import com.raghvi.assistant.voice.VoiceInputManager
import kotlinx.serialization.json.jsonPrimitive

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun ChatScreen(
    onNavigateToTab: (String) -> Unit = {},
    onNavigateToPaywall: () -> Unit = {},
    onLogout: () -> Unit = {},
    chatViewModel: ChatViewModel = viewModel()
) {
    val uiState by chatViewModel.uiState.collectAsState()
    val meetingStates by chatViewModel.meetingStates.collectAsState()
    val clockResults by chatViewModel.clockResults.collectAsState()
    val whatsAppResults by chatViewModel.whatsAppResults.collectAsState()
    val phoneResults by chatViewModel.phoneResults.collectAsState()
    // Android won't start a call once Raghvi is in the background: stop any countdown.
    androidx.lifecycle.compose.LifecycleEventEffect(androidx.lifecycle.Lifecycle.Event.ON_STOP) {
        chatViewModel.cancelPendingCalls()
    }
    // When the keyboard is open we hide the bottom nav and lift the composer above the
    // keyboard, so the chat layout doesn't jump/break while typing.
    val imeVisible = WindowInsets.isImeVisible
    var inputText by remember { mutableStateOf("") }
    var showClearHistoryDialog by remember { mutableStateOf(false) }
    val listState = rememberLazyListState()
    val context = LocalContext.current

    // Voice recognition manager setup
    val voiceInputManager = remember {
        VoiceInputManager(context).apply {
            onResultListener = { fullText, wakeWord, command ->
                inputText = command
                chatViewModel.setVoiceListeningState(false)
            }
        }
    }

    DisposableEffect(Unit) {
        onDispose {
            voiceInputManager.destroy()
            chatViewModel.stopAudio()
        }
    }

    // Permission launcher for microphone
    val micPermissionLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestPermission()
    ) { isGranted ->
        if (isGranted) {
            chatViewModel.setVoiceListeningState(true)
            voiceInputManager.startListening("hi-IN")
        } else {
            Toast.makeText(context, "Microphone permission required for voice chat", Toast.LENGTH_SHORT).show()
        }
    }

    // Newest message is item 0 of a reversed list, so the bottom stays put when the
    // keyboard opens. Jump to it only when the user sent it or is already at the bottom.
    val newest = uiState.messages.lastOrNull()
    LaunchedEffect(newest?.id, uiState.isSending) {
        if (newest != null &&
            ChatScroll.shouldScrollToNewest(
                newestIsFromUser = newest.role.equals("user", ignoreCase = true),
                firstVisibleIndex = listState.firstVisibleItemIndex
            )
        ) {
            listState.animateScrollToItem(0)
        }
    }

    Scaffold(
        topBar = {
            ChatTopBar(
                isLiveVoice = uiState.isLiveGeminiMode,
                isAutoPlay = uiState.isVoiceAutoPlayEnabled,
                onToggleAutoPlay = chatViewModel::toggleVoiceAutoPlay,
                onToggleLiveVoice = chatViewModel::toggleLiveGeminiMode,
                onPremium = onNavigateToPaywall,
                onClearHistory = { showClearHistoryDialog = true },
                onLogout = onLogout
            )
        },
        bottomBar = {
            // Hide the tab bar while typing so it doesn't fight the keyboard.
            if (!imeVisible) {
                com.raghvi.assistant.ui.components.RaghviBottomBar(
                    currentDestination = com.raghvi.assistant.ui.components.RaghviTab.CHAT.destination,
                    onNavigate = onNavigateToTab
                )
            }
        }
    ) { paddingValues ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(paddingValues)
                .imePadding()
        ) {
            uiState.errorMessage?.let { error ->
                StatusBanner(
                    message = error,
                    onRetry = uiState.pendingMessageRetry?.let { { chatViewModel.retryFailedMessage(context) } },
                    onDismiss = chatViewModel::dismissError
                )
            }

            Box(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth()
            ) {
                when {
                    uiState.isLoadingHistory && uiState.messages.isEmpty() ->
                        Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                            CircularProgressIndicator()
                        }

                    uiState.messages.isEmpty() && !uiState.isSending -> ChatEmptyState()

                    else -> LazyColumn(
                        state = listState,
                        reverseLayout = true,
                        modifier = Modifier.fillMaxSize(),
                        contentPadding = PaddingValues(horizontal = Spacing.screen, vertical = Spacing.md),
                        verticalArrangement = Arrangement.spacedBy(Spacing.md, Alignment.Bottom)
                    ) {
                        if (uiState.isSending) {
                            item(key = "typing") {
                                TypingIndicator(status = uiState.sendingStatus)
                            }
                        }
                        items(uiState.messages.asReversed(), key = { it.id }) { message ->
                            MessageBubble(
                                message = message,
                                isPlayingAudio = uiState.activePlayingMessageId == message.id,
                                clockResult = clockResults[message.id],
                                onRetryClock = { chatViewModel.retryClockAction(message.id, context) },
                                whatsAppResult = whatsAppResults[message.id],
                                phoneResult = phoneResults[message.id],
                                onCancelCall = { chatViewModel.cancelCall(message.id) },
                                onCallNow = { chatViewModel.callNow(message.id, context) },
                                onChoosePhoneContact = { chatViewModel.choosePhoneContact(message.id, context, it) },
                                onChoosePhoneApp = { chatViewModel.choosePhoneApp(message.id, context, it) },
                                onRetryPhone = { chatViewModel.retryPhoneAction(message.id, context) },
                                onSendWhatsApp = { chatViewModel.sendWhatsApp(message.id, context) },
                                onChooseWhatsAppContact = { contact ->
                                    if (contact == null) {
                                        chatViewModel.sendWhatsApp(message.id, context, pickInWhatsApp = true)
                                    } else {
                                        chatViewModel.sendWhatsApp(message.id, context, chosen = contact)
                                    }
                                },
                                onToggleAudio = {
                                    val chunks = message.audio_chunks
                                    if (!chunks.isNullOrEmpty()) {
                                        chatViewModel.playMessageChunks(context, message.id, chunks)
                                    } else if (message.audio_base64 != null) {
                                        chatViewModel.playMessageAudio(context, message.id, message.audio_base64)
                                    }
                                },
                                meetingState = message.action_proposal
                                    ?.let { it.proposal_id ?: it.id }
                                    ?.let { meetingStates[it] },
                                onConfirmMeeting = chatViewModel::confirmMeeting
                            )
                        }
                    }
                }
            }

            AnimatedVisibility(visible = uiState.isListeningVoice, enter = fadeIn(), exit = fadeOut()) {
                ListeningBar(
                    partialText = uiState.partialVoiceText,
                    onDone = {
                        voiceInputManager.stopListening()
                        chatViewModel.setVoiceListeningState(false)
                    }
                )
            }

            ChatComposer(
                text = inputText,
                onTextChange = { inputText = it },
                isSending = uiState.isSending,
                isListening = uiState.isListeningVoice,
                onSend = {
                    val msg = inputText
                    inputText = ""
                    chatViewModel.sendMessage(msg, context)
                },
                onMic = {
                    if (uiState.isListeningVoice) {
                        voiceInputManager.stopListening()
                        chatViewModel.setVoiceListeningState(false)
                    } else if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) ==
                        PackageManager.PERMISSION_GRANTED
                    ) {
                        chatViewModel.setVoiceListeningState(true)
                        voiceInputManager.startListening("hi-IN")
                    } else {
                        micPermissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
                    }
                }
            )
        }
    }

    if (showClearHistoryDialog) {
        AlertDialog(
            onDismissRequest = { showClearHistoryDialog = false },
            title = { Text("Clear this conversation?") },
            text = { Text("All messages in this chat will be permanently deleted. Raghvi's memories are kept.") },
            confirmButton = {
                Button(
                    onClick = {
                        showClearHistoryDialog = false
                        chatViewModel.clearHistory()
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error)
                ) {
                    Text("Clear chat")
                }
            },
            dismissButton = {
                TextButton(onClick = { showClearHistoryDialog = false }) { Text("Cancel") }
            }
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun ChatTopBar(
    isLiveVoice: Boolean,
    isAutoPlay: Boolean,
    onToggleAutoPlay: () -> Unit,
    onToggleLiveVoice: () -> Unit,
    onPremium: () -> Unit,
    onClearHistory: () -> Unit,
    onLogout: () -> Unit
) {
    var menuOpen by remember { mutableStateOf(false) }
    TopAppBar(
        title = { Text("Raghvi", style = MaterialTheme.typography.titleLarge) },
        actions = {
            IconButton(onClick = onToggleAutoPlay) {
                Icon(
                    imageVector = if (isAutoPlay) Icons.AutoMirrored.Filled.VolumeUp else Icons.AutoMirrored.Filled.VolumeOff,
                    contentDescription = if (isAutoPlay) "Stop reading replies aloud" else "Read replies aloud",
                    tint = if (isAutoPlay) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
            Box {
                IconButton(onClick = { menuOpen = true }) {
                    Icon(Icons.Default.MoreVert, contentDescription = "More options")
                }
                DropdownMenu(expanded = menuOpen, onDismissRequest = { menuOpen = false }) {
                    DropdownMenuItem(
                        text = { Text("Live voice replies") },
                        leadingIcon = { Icon(Icons.Default.GraphicEq, contentDescription = null) },
                        trailingIcon = { Switch(checked = isLiveVoice, onCheckedChange = null) },
                        onClick = { onToggleLiveVoice() }
                    )
                    DropdownMenuItem(
                        text = { Text("Go Premium") },
                        leadingIcon = { Icon(Icons.Default.WorkspacePremium, contentDescription = null) },
                        onClick = { menuOpen = false; onPremium() }
                    )
                    HorizontalDivider()
                    DropdownMenuItem(
                        text = { Text("Clear chat") },
                        leadingIcon = { Icon(Icons.Default.DeleteSweep, contentDescription = null) },
                        onClick = { menuOpen = false; onClearHistory() }
                    )
                    DropdownMenuItem(
                        text = { Text("Log out") },
                        leadingIcon = { Icon(Icons.AutoMirrored.Filled.Logout, contentDescription = null) },
                        onClick = { menuOpen = false; onLogout() }
                    )
                }
            }
        },
        colors = TopAppBarDefaults.topAppBarColors(containerColor = MaterialTheme.colorScheme.surface)
    )
}

@Composable
private fun ChatEmptyState() {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(Spacing.xxl),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center
    ) {
        Text(
            "नमस्ते! मैं Raghvi हूँ।",
            style = MaterialTheme.typography.headlineSmall,
            color = MaterialTheme.colorScheme.primary,
            textAlign = TextAlign.Center
        )
        Spacer(modifier = Modifier.height(Spacing.sm))
        Text(
            "Type or tap the mic to start. I understand Hindi, Hinglish and English.",
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            textAlign = TextAlign.Center
        )
    }
}

@Composable
private fun ListeningBar(partialText: String, onDone: () -> Unit) {
    Surface(color = MaterialTheme.colorScheme.primaryContainer, modifier = Modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier.padding(start = Spacing.lg, end = Spacing.xs),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(Spacing.md)
        ) {
            val pulse = rememberInfiniteTransition(label = "pulse").animateFloat(
                initialValue = 0.85f,
                targetValue = 1.15f,
                animationSpec = infiniteRepeatable(tween(600), RepeatMode.Reverse),
                label = "mic_pulse"
            )
            Box(
                modifier = Modifier
                    .size(Sizes.iconLg)
                    .scale(pulse.value)
                    .background(MaterialTheme.colorScheme.primary, CircleShape),
                contentAlignment = Alignment.Center
            ) {
                Icon(
                    Icons.Default.Mic,
                    contentDescription = null,
                    modifier = Modifier.size(Sizes.iconSm),
                    tint = MaterialTheme.colorScheme.onPrimary
                )
            }
            Text(
                partialText.ifBlank { "Listening… speak now" },
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onPrimaryContainer,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier
                    .weight(1f)
                    .padding(vertical = Spacing.md)
            )
            TextButton(onClick = onDone) { Text("Done") }
        }
    }
}

/**
 * Text field with one action button: send when there is text, otherwise the mic (stop
 * while listening). Keeps the composer compact and the main action in the same place.
 */
@Composable
private fun ChatComposer(
    text: String,
    onTextChange: (String) -> Unit,
    isSending: Boolean,
    isListening: Boolean,
    onSend: () -> Unit,
    onMic: () -> Unit
) {
    Surface(color = MaterialTheme.colorScheme.surface, modifier = Modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = Spacing.md, vertical = Spacing.sm),
            verticalAlignment = Alignment.Bottom,
            horizontalArrangement = Arrangement.spacedBy(Spacing.sm)
        ) {
            OutlinedTextField(
                value = text,
                onValueChange = onTextChange,
                placeholder = { Text("Message Raghvi…") },
                modifier = Modifier.weight(1f),
                maxLines = 5,
                shape = MaterialTheme.shapes.extraLarge,
                keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Sentences)
            )
            val showSend = text.isNotBlank()
            FilledIconButton(
                onClick = if (showSend) onSend else onMic,
                enabled = if (showSend) !isSending else true,
                colors = if (isListening && !showSend) {
                    IconButtonDefaults.filledIconButtonColors(
                        containerColor = MaterialTheme.colorScheme.error,
                        contentColor = MaterialTheme.colorScheme.onError
                    )
                } else {
                    IconButtonDefaults.filledIconButtonColors()
                },
                modifier = Modifier
                    .padding(bottom = Spacing.xs)
                    .size(Sizes.touchTarget)
            ) {
                Icon(
                    imageVector = when {
                        showSend -> Icons.AutoMirrored.Filled.Send
                        isListening -> Icons.Default.Stop
                        else -> Icons.Default.Mic
                    },
                    contentDescription = when {
                        showSend -> "Send"
                        isListening -> "Stop listening"
                        else -> "Speak to Raghvi"
                    }
                )
            }
        }
    }
}

@Composable
fun MessageBubble(
    message: ChatMessage,
    isPlayingAudio: Boolean = false,
    clockResult: ClockActions.ClockResult? = null,
    onRetryClock: () -> Unit = {},
    whatsAppResult: com.raghvi.assistant.actions.WhatsAppActions.Result? = null,
    phoneResult: com.raghvi.assistant.actions.PhoneActions.Result? = null,
    onCancelCall: () -> Unit = {},
    onCallNow: () -> Unit = {},
    onChoosePhoneContact: (com.raghvi.assistant.actions.ContactLookup.PhoneContact) -> Unit = {},
    onChoosePhoneApp: (com.raghvi.assistant.actions.PhoneActions.AppEntry) -> Unit = {},
    onRetryPhone: () -> Unit = {},
    onSendWhatsApp: () -> Unit = {},
    onChooseWhatsAppContact: (com.raghvi.assistant.actions.ContactLookup.PhoneContact?) -> Unit = {},
    onToggleAudio: () -> Unit = {},
    meetingState: MeetingCardState? = null,
    onConfirmMeeting: (String) -> Unit = {}
) {
    val isUser = message.role.equals("user", ignoreCase = true)
    // Bubbles use most of the width on phones but never stretch across a tablet.
    val maxBubbleWidth = (LocalConfiguration.current.screenWidthDp * 0.82f).dp.coerceAtMost(560.dp)
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = if (isUser) Arrangement.End else Arrangement.Start
    ) {
        Column(
            modifier = Modifier.widthIn(max = maxBubbleWidth),
            horizontalAlignment = if (isUser) Alignment.End else Alignment.Start,
            verticalArrangement = Arrangement.spacedBy(Spacing.xs)
        ) {
            Box(
                modifier = Modifier
                    .clip(if (isUser) BubbleShapes.user else BubbleShapes.assistant)
                    .background(
                        if (isUser) MaterialTheme.colorScheme.primary
                        else MaterialTheme.colorScheme.surfaceContainerHigh
                    )
                    .padding(horizontal = Spacing.lg, vertical = Spacing.md)
            ) {
                // Long-press to select and copy any part of a message.
                SelectionContainer {
                    Text(
                        text = message.content,
                        style = MaterialTheme.typography.bodyLarge,
                        color = if (isUser) MaterialTheme.colorScheme.onPrimary
                        else MaterialTheme.colorScheme.onSurface
                    )
                }
            }

            if (!isUser && message.action_proposal != null) {
                if (com.raghvi.assistant.actions.PhoneActions.handles(message.action_proposal.action_type)) {
                    PhoneActionCard(
                        actionType = message.action_proposal.action_type,
                        result = phoneResult,
                        onCancel = onCancelCall,
                        onCallNow = onCallNow,
                        onChooseContact = onChoosePhoneContact,
                        onChooseApp = onChoosePhoneApp,
                        onRetry = onRetryPhone
                    )
                } else if (ClockActions.handles(message.action_proposal.action_type)) {
                    ClockActionStatus(result = clockResult, onRetry = onRetryClock)
                } else if (message.action_proposal.action_type == "send_whatsapp_message") {
                    WhatsAppDraftCard(message.action_proposal, whatsAppResult, onSendWhatsApp, onChooseWhatsAppContact)
                } else {
                    ActionProposalCard(
                        action = message.action_proposal,
                        meetingState = meetingState,
                        onConfirmMeeting = onConfirmMeeting
                    )
                }
            }

            if (!isUser && (message.audio_base64 != null || !message.audio_chunks.isNullOrEmpty())) {
                AssistChip(
                    onClick = onToggleAudio,
                    label = { Text(if (isPlayingAudio) "Pause" else "Play voice") },
                    leadingIcon = {
                        Icon(
                            if (isPlayingAudio) Icons.Default.Pause else Icons.Default.PlayArrow,
                            contentDescription = null,
                            modifier = Modifier.size(AssistChipDefaults.IconSize)
                        )
                    }
                )
            }
        }
    }
}

private fun openLink(context: android.content.Context, url: String) {
    try {
        context.startActivity(
            Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply { addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) }
        )
    } catch (e: Exception) {
        Toast.makeText(context, "We couldn't open that link.", Toast.LENGTH_SHORT).show()
    }
}

@Composable
fun ActionProposalCard(
    action: ActionProposalPayload,
    modifier: Modifier = Modifier,
    meetingState: MeetingCardState? = null,
    onConfirmMeeting: (String) -> Unit = {}
) {
    val context = LocalContext.current
    var isDispatched by remember { mutableStateOf(false) }

    Card(
        modifier = modifier
            .fillMaxWidth()
            .padding(top = Spacing.sm),
        shape = MaterialTheme.shapes.large,
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.surface
        ),
        border = androidx.compose.foundation.BorderStroke(
            1.dp,
            MaterialTheme.colorScheme.primary.copy(alpha = 0.35f)
        )
    ) {
        Column(modifier = Modifier.padding(Spacing.lg)) {
            when (action.action_type) {
                in setOf("reschedule_meeting", "cancel_meeting", "update_meeting_attendees") ->
                    CalendarChangeContent(action, meetingState, onConfirmMeeting)

                "schedule_meeting", "create_calendar_event" -> {
                    val params = action.parameters
                    val title = params.stringParam("title") ?: "Meeting"
                    val whenText = params.stringParam("when") ?: listOfNotNull(
                        params.stringParam("date"),
                        params.stringParam("start_time") ?: params.stringParam("time")
                    ).joinToString(" ")
                    val attendees = (params["attendees"] as? kotlinx.serialization.json.JsonArray)
                        ?.mapNotNull { (it as? kotlinx.serialization.json.JsonPrimitive)?.content?.takeIf(String::isNotBlank) }
                        .orEmpty()
                    val proposalId = action.proposal_id ?: action.id
                    val state = meetingState ?: initialMeetingCardState(action.status, params)

                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(
                            imageVector = Icons.Default.VideoCall,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.size(Sizes.iconMd)
                        )
                        Spacer(modifier = Modifier.width(Spacing.sm))
                        Text(
                            "Meeting",
                            style = MaterialTheme.typography.labelLarge,
                            color = MaterialTheme.colorScheme.primary,
                            fontWeight = FontWeight.Bold
                        )
                    }
                    Spacer(modifier = Modifier.height(Spacing.sm))
                    Text(
                        title,
                        style = MaterialTheme.typography.bodyMedium,
                        fontWeight = FontWeight.SemiBold
                    )
                    if (whenText.isNotBlank()) {
                        Text(
                            "⏰ $whenText",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                    Text(
                        if (attendees.isEmpty()) "Just you" else "With ${attendees.joinToString(", ")}",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    Spacer(modifier = Modifier.height(Spacing.md))

                    when (state) {
                        MeetingCardState.AwaitingConfirmation, MeetingCardState.Sending -> {
                            val sending = state == MeetingCardState.Sending
                            Text(
                                "Nothing has been sent yet.",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                            Spacer(modifier = Modifier.height(Spacing.sm))
                            Button(
                                onClick = { proposalId?.let(onConfirmMeeting) },
                                enabled = !sending && proposalId != null,
                                modifier = Modifier.fillMaxWidth()
                            ) {
                                if (sending) {
                                    CircularProgressIndicator(
                                        modifier = Modifier.size(Sizes.iconSm),
                                        strokeWidth = Spacing.xxs
                                    )
                                    Spacer(modifier = Modifier.width(Spacing.sm))
                                    Text("Sending…", style = MaterialTheme.typography.labelMedium)
                                } else {
                                    Text("Confirm & send invites", style = MaterialTheme.typography.labelMedium)
                                }
                            }
                        }

                        is MeetingCardState.Finished -> {
                            Text(
                                state.message,
                                style = MaterialTheme.typography.bodySmall,
                                color = if (state.succeeded) MaterialTheme.colorScheme.onSurface
                                else MaterialTheme.colorScheme.error
                            )
                            if (state.meetLink != null || state.eventLink != null) {
                                Spacer(modifier = Modifier.height(Spacing.sm))
                                Row(
                                    horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
                                    modifier = Modifier.fillMaxWidth()
                                ) {
                                    state.meetLink?.let { link ->
                                        Button(
                                            onClick = { openLink(context, link) },
                                            modifier = Modifier.weight(1f)
                                        ) {
                                            Text("Join Meet", style = MaterialTheme.typography.labelMedium)
                                        }
                                    }
                                    state.eventLink?.let { link ->
                                        OutlinedButton(
                                            onClick = { openLink(context, link) },
                                            modifier = Modifier.weight(1f)
                                        ) {
                                            Text("Open in Calendar", style = MaterialTheme.typography.labelMedium)
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                "draft_email", "send_email" -> {
                    val recipient = action.parameters["recipient"]?.jsonPrimitive?.content ?: ""
                    val subject = action.parameters["subject"]?.jsonPrimitive?.content ?: "Email Draft"
                    val body = action.parameters["body"]?.jsonPrimitive?.content ?: ""

                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(
                            imageVector = Icons.Default.Email,
                            contentDescription = null,
                            tint = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.size(Sizes.iconMd)
                        )
                        Spacer(modifier = Modifier.width(Spacing.sm))
                        Text(
                            "Email Draft",
                            style = MaterialTheme.typography.labelLarge,
                            color = MaterialTheme.colorScheme.primary,
                            fontWeight = FontWeight.Bold
                        )
                    }
                    Spacer(modifier = Modifier.height(Spacing.xs))
                    if (recipient.isNotBlank()) {
                        Text(
                            "To: $recipient",
                            style = MaterialTheme.typography.bodySmall,
                            fontWeight = FontWeight.SemiBold
                        )
                    }
                    Text(
                        subject,
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    if (body.isNotBlank()) {
                        Spacer(modifier = Modifier.height(Spacing.xxs))
                        Text(
                            body.take(120) + if (body.length > 120) "..." else "",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                    Spacer(modifier = Modifier.height(Spacing.md))
                    Button(
                        onClick = {
                            val res = ActionDispatcher.dispatchAction(context, "draft_email", action.parameters)
                            isDispatched = res.isSuccess
                            Toast.makeText(
                                context,
                                if (res.isSuccess) "Opened your email app" else res.exceptionOrNull()?.message ?: "We couldn't open your email app.",
                                Toast.LENGTH_SHORT
                            ).show()
                        },
                        modifier = Modifier.fillMaxWidth(),
                        colors = ButtonDefaults.buttonColors(
                            containerColor = MaterialTheme.colorScheme.primary
                        )
                    ) {
                        Text(if (isDispatched) "Opened ✓" else "Open in Email App", style = MaterialTheme.typography.labelLarge)
                    }
                }

                else -> {
                    Text(
                        action.description ?: "Proposed Action: ${action.action_type}",
                        style = MaterialTheme.typography.bodySmall
                    )
                }
            }
        }
    }
}

/**
 * What actually happened to an alarm/timer on this phone. Shows "confirmed" only when
 * Android reported the alarm; otherwise says it was sent but unconfirmed, or failed.
 */
@Composable
fun ClockActionStatus(result: ClockActions.ClockResult?, onRetry: () -> Unit) {
    val context = LocalContext.current
    // Messages loaded from history have no local result: the action ran (or not) earlier.
    val shown = result ?: return
    val (container, content) = when (shown) {
        is ClockActions.ClockResult.Verified ->
            MaterialTheme.colorScheme.primaryContainer to MaterialTheme.colorScheme.onPrimaryContainer
        is ClockActions.ClockResult.Failed ->
            MaterialTheme.colorScheme.errorContainer to MaterialTheme.colorScheme.onErrorContainer
        else -> MaterialTheme.colorScheme.surfaceVariant to MaterialTheme.colorScheme.onSurfaceVariant
    }
    Surface(
        shape = MaterialTheme.shapes.medium,
        color = container,
        modifier = Modifier.padding(top = Spacing.sm)
    ) {
        Column(modifier = Modifier.padding(horizontal = Spacing.md, vertical = Spacing.md)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(
                    imageVector = Icons.Default.Alarm,
                    contentDescription = null,
                    tint = content,
                    modifier = Modifier.size(Sizes.iconMd)
                )
                Spacer(modifier = Modifier.width(Spacing.sm))
                Text(shown.message, style = MaterialTheme.typography.bodySmall, color = content)
            }
            if (shown is ClockActions.ClockResult.SentToClock || shown is ClockActions.ClockResult.Failed) {
                Row(horizontalArrangement = Arrangement.spacedBy(Spacing.sm), modifier = Modifier.padding(top = Spacing.sm)) {
                    if (shown is ClockActions.ClockResult.Failed) {
                        TextButton(onClick = onRetry) { Text("Try again") }
                    }
                    TextButton(onClick = {
                        runCatching {
                            context.startActivity(
                                android.content.Intent(android.provider.AlarmClock.ACTION_SHOW_ALARMS)
                                    .addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK)
                            )
                        }
                    }) { Text("Open Clock") }
                }
            }
        }
    }
}
