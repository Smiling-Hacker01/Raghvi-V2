package com.raghvi.assistant.ui.chat

import android.util.Log
import android.content.Context
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.raghvi.assistant.network.ActionConfirmationRequest
import com.raghvi.assistant.actions.ClockActions
import com.raghvi.assistant.actions.ClockActions.ClockResult
import com.raghvi.assistant.actions.ContactLookup
import com.raghvi.assistant.actions.PhoneActions
import com.raghvi.assistant.actions.WhatsAppActions
import com.raghvi.assistant.network.ActionProposalPayload
import com.raghvi.assistant.network.ApiClient
import com.raghvi.assistant.network.ChatMessage
import com.raghvi.assistant.network.ChatSendRequest
import com.raghvi.assistant.network.LiveGeminiVoiceRequest
import com.raghvi.assistant.network.LiveVoiceEvent
import com.raghvi.assistant.network.LiveVoiceStreamClient
import com.raghvi.assistant.network.friendlyError
import com.raghvi.assistant.voice.AudioPlayer
import com.raghvi.assistant.voice.RaghviTts
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.UUID

data class ChatUiState(
    val messages: List<ChatMessage> = emptyList(),
    val isLoadingHistory: Boolean = false,
    val isSending: Boolean = false,
    val errorMessage: String? = null,
    val pendingMessageRetry: String? = null,
    val isVoiceAutoPlayEnabled: Boolean = true,
    val isLiveGeminiMode: Boolean = true,
    val isListeningVoice: Boolean = false,
    val voiceRmsLevel: Float = 0f,
    val partialVoiceText: String = "",
    val activePlayingMessageId: String? = null,
    /** What Raghvi is doing while the reply loads ("Checking your mail"). */
    val sendingStatus: String? = null
)

/**
 * The server got the message but couldn't reply (or the reply was cut off). It may already
 * have acted on it, so the app shows the error with a retry button instead of quietly
 * resending through another endpoint.
 */
class LiveReplyFailed(message: String) : Exception(message)

class ChatViewModel : ViewModel() {
    private val _uiState = MutableStateFlow(ChatUiState())
    val uiState: StateFlow<ChatUiState> = _uiState.asStateFlow()

    // Meeting cards confirmed on this screen, by proposal id. Kept here (not in the
    // card) so the result survives the card scrolling out of the list and back.
    private val _meetingStates = MutableStateFlow<Map<String, MeetingCardState>>(emptyMap())
    val meetingStates: StateFlow<Map<String, MeetingCardState>> = _meetingStates.asStateFlow()

    /**
     * Confirm a meeting or calendar-change card: the backend makes the change in Google
     * Calendar, then the card shows what really happened.
     */
    fun confirmMeeting(proposalId: String) {
        if (_meetingStates.value[proposalId] == MeetingCardState.Sending) return
        _meetingStates.update { it + (proposalId to MeetingCardState.Sending) }
        viewModelScope.launch {
            val state = try {
                meetingResultState(
                    ApiClient.authApi.confirmAction(proposalId, ActionConfirmationRequest(confirmed = true))
                )
            } catch (e: java.io.InterruptedIOException) {
                // The request may have reached the backend, so the outcome is unknown.
                MeetingCardState.Finished(
                    succeeded = false,
                    message = "We didn't hear back in time, so it may or may not have gone " +
                        "through. Check your Google Calendar before trying again.",
                    meetLink = null,
                    eventLink = null
                )
            } catch (e: Exception) {
                MeetingCardState.Finished(
                    succeeded = false,
                    message = friendlyError(e, "We couldn't reach Raghvi, so nothing was confirmed."),
                    meetLink = null,
                    eventLink = null
                )
            }
            _meetingStates.update { it + (proposalId to state) }
        }
    }

    // Outcome of alarm/timer actions run on this phone, keyed by assistant message id.
    private val _clockResults = MutableStateFlow<Map<String, ClockResult>>(emptyMap())
    val clockResults: StateFlow<Map<String, ClockResult>> = _clockResults.asStateFlow()

    /**
     * The user asked for an alarm/timer and the reply carries the device action: run it
     * on the Clock app now (the app is in the foreground) and record the real outcome.
     */
    private fun runClockAction(message: ChatMessage, context: Context?) {
        val action = message.action_proposal ?: return
        if (PhoneActions.handles(action.action_type)) {
            runPhoneAction(message, context)
            return
        }
        if (!ClockActions.handles(action.action_type)) return
        if (context == null) {
            _clockResults.update {
                it + (message.id to ClockResult.Failed("Couldn't reach the Clock app. Please try again."))
            }
            return
        }
        _clockResults.update { it + (message.id to ClockResult.Running) }
        viewModelScope.launch {
            // Application context: the Activity must not be held across the verify wait.
            val result = ClockActions.run(context.applicationContext, action.action_type, action.parameters)
            _clockResults.update { it + (message.id to result) }
        }
    }

    // Outcome of WhatsApp sends the user confirmed, keyed by assistant message id.
    private val _whatsAppResults = MutableStateFlow<Map<String, WhatsAppActions.Result>>(emptyMap())
    val whatsAppResults: StateFlow<Map<String, WhatsAppActions.Result>> = _whatsAppResults.asStateFlow()

    /**
     * The user tapped Send on a WhatsApp draft: send it and record what really happened.
     * A name is looked up in the phone's contacts first; when several match, the card asks
     * which one ([chosen]). [pickInWhatsApp] skips the lookup and opens WhatsApp's picker.
     */
    fun sendWhatsApp(
        messageId: String,
        context: Context,
        chosen: ContactLookup.PhoneContact? = null,
        pickInWhatsApp: Boolean = false
    ) {
        if (_whatsAppResults.value[messageId] == WhatsAppActions.Result.Sending) return
        val params = _uiState.value.messages.firstOrNull { it.id == messageId }?.action_proposal?.parameters ?: return
        val request = WhatsAppActions.parse(params)
        if (request == null) {
            _whatsAppResults.update { it + (messageId to WhatsAppActions.Result.Failed("This draft is incomplete.")) }
            return
        }
        _whatsAppResults.update { it + (messageId to WhatsAppActions.Result.Sending) }
        viewModelScope.launch {
            var target = if (chosen != null) WhatsAppActions.choose(request, chosen) else request
            if (chosen == null && !pickInWhatsApp &&
                WhatsAppActions.needsContact(target, WhatsAppActions.hasLiveReply(target))
            ) {
                val matches = withContext(Dispatchers.IO) { ContactLookup.find(context, target.contact) }
                when (val choice = WhatsAppActions.withContacts(target, matches)) {
                    is WhatsAppActions.ContactChoice.Ask -> {
                        _whatsAppResults.update { it + (messageId to choice.result) }
                        return@launch
                    }
                    is WhatsAppActions.ContactChoice.Go -> target = choice.request
                }
            }
            val result = WhatsAppActions.send(context, target)
            _whatsAppResults.update { it + (messageId to result) }
        }
    }

    // --- calls and opening apps ----------------------------------------------------------

    // Outcome of calls and app opens on this phone, keyed by assistant message id.
    private val _phoneResults = MutableStateFlow<Map<String, PhoneActions.Result>>(emptyMap())
    val phoneResults: StateFlow<Map<String, PhoneActions.Result>> = _phoneResults.asStateFlow()

    // Running call countdowns, so Cancel (or leaving the app) can stop them.
    private val countdowns = mutableMapOf<String, Job>()

    private fun setPhone(id: String, result: PhoneActions.Result) {
        _phoneResults.update { it + (id to result) }
    }

    /**
     * A fresh reply asks to call someone or open an app: do it on this phone. Only fresh
     * replies run; a reply loaded from history never calls again.
     */
    private fun runPhoneAction(message: ChatMessage, context: Context?) {
        val action = message.action_proposal ?: return
        val id = message.id
        if (context == null) {
            setPhone(id, PhoneActions.Result.Failed("Couldn't reach the phone. Please try again."))
            return
        }
        val app = context.applicationContext
        when (action.action_type) {
            PhoneActions.CALL -> startCall(id, app, action)
            PhoneActions.OPEN_APP -> {
                val name = PhoneActions.parseApp(action.parameters)
                if (name == null) {
                    setPhone(id, PhoneActions.Result.Failed("I didn't catch which app."))
                    return
                }
                setPhone(id, PhoneActions.Result.Working("Opening $name…"))
                viewModelScope.launch {
                    val apps = withContext(Dispatchers.IO) { PhoneActions.launcherApps(app) }
                    val matches = PhoneActions.matchApps(apps, name)
                    setPhone(
                        id,
                        when (matches.size) {
                            0 -> PhoneActions.Result.NotInstalled("No app called “$name” on this phone.", name)
                            1 -> PhoneActions.openApp(app, matches.first())
                            else -> PhoneActions.Result.ChooseApp("Which one should I open?", matches)
                        }
                    )
                }
            }
        }
    }

    private fun startCall(id: String, app: Context, action: ActionProposalPayload) {
        val request = PhoneActions.parseCall(action.parameters)
        if (request == null) {
            setPhone(id, PhoneActions.Result.Failed("I didn't catch who to call."))
            return
        }
        if (!request.viaWhatsApp && !PhoneActions.canPlaceCalls(app)) {
            setPhone(id, PhoneActions.Result.Failed("This device can't make phone calls."))
            return
        }
        if (request.number != null) {
            val number = ContactLookup.PhoneContact(request.number, request.number, request.number.filter { it.isDigit() })
            proceedWithCall(id, app, request, number)
            return
        }
        if (!ContactLookup.hasPermission(app)) {
            setPhone(id, PhoneActions.Result.NeedsContacts("Allow contacts so I can find ${request.who}."))
            return
        }
        setPhone(id, PhoneActions.Result.Working("Looking for ${request.who}…"))
        viewModelScope.launch {
            val matches = withContext(Dispatchers.IO) { ContactLookup.find(app, request.who) }
            when (matches.size) {
                0 -> setPhone(id, PhoneActions.Result.Failed("No contact called “${request.who}” on this phone."))
                1 -> proceedWithCall(id, app, request, matches.first())
                else -> setPhone(id, PhoneActions.Result.ChooseContact("Which ${request.who}?", matches))
            }
        }
    }

    private fun proceedWithCall(
        id: String,
        app: Context,
        request: PhoneActions.CallRequest,
        contact: ContactLookup.PhoneContact
    ) {
        if (request.viaWhatsApp) {
            setPhone(id, PhoneActions.openWhatsAppChat(app, contact))
            return
        }
        countdowns.remove(id)?.cancel()
        // Emergency numbers are dialled at once for the user to press call, never auto-called.
        if (PhoneActions.isEmergency(contact.number)) {
            setPhone(id, PhoneActions.placeCall(app, contact))
            return
        }
        countdowns[id] = viewModelScope.launch {
            for (left in PhoneActions.COUNTDOWN_SECONDS downTo 1) {
                setPhone(id, PhoneActions.Result.Countdown(contact, left))
                delay(1000)
            }
            countdowns.remove(id)
            setPhone(id, PhoneActions.placeCall(app, contact))
        }
    }

    /** Cancel on the countdown card: nothing is called. */
    fun cancelCall(messageId: String) {
        countdowns.remove(messageId)?.cancel()
        setPhone(messageId, PhoneActions.Result.Cancelled("Call cancelled."))
    }

    /** "Call now" on the countdown card skips the wait. */
    fun callNow(messageId: String, context: Context) {
        val waiting = _phoneResults.value[messageId] as? PhoneActions.Result.Countdown ?: return
        countdowns.remove(messageId)?.cancel()
        setPhone(messageId, PhoneActions.placeCall(context.applicationContext, waiting.contact))
    }

    /**
     * The user left Raghvi during a countdown. Android wouldn't let the call start from the
     * background anyway, so cancel it and say so rather than failing silently.
     */
    fun cancelPendingCalls() {
        countdowns.keys.toList().forEach { id ->
            countdowns.remove(id)?.cancel()
            setPhone(id, PhoneActions.Result.Cancelled("Call cancelled because you left Raghvi. Ask again to call."))
        }
    }

    fun choosePhoneContact(messageId: String, context: Context, contact: ContactLookup.PhoneContact) {
        val action = _uiState.value.messages.firstOrNull { it.id == messageId }?.action_proposal ?: return
        val request = PhoneActions.parseCall(action.parameters) ?: return
        proceedWithCall(messageId, context.applicationContext, request, contact)
    }

    fun choosePhoneApp(messageId: String, context: Context, app: PhoneActions.AppEntry) {
        setPhone(messageId, PhoneActions.openApp(context.applicationContext, app))
    }

    /** Try again (also after contacts were allowed). */
    fun retryPhoneAction(messageId: String, context: Context) {
        val message = _uiState.value.messages.firstOrNull { it.id == messageId } ?: return
        runPhoneAction(message, context)
    }

    /** Re-run a failed or unconfirmed clock action from its status chip. */
    fun retryClockAction(messageId: String, context: Context) {
        val message = _uiState.value.messages.firstOrNull { it.id == messageId } ?: return
        runClockAction(message, context)
    }

    init {
        loadHistory()
        observeAudioPlayback()
        viewModelScope.launch { TimezoneSync.syncDeviceTimezone() }
    }

    private fun observeAudioPlayback() {
        viewModelScope.launch {
            AudioPlayer.playbackState.collect { playback ->
                _uiState.update {
                    it.copy(
                        activePlayingMessageId = if (playback.isPlaying) playback.activeMessageId else null
                    )
                }
            }
        }
    }

    fun loadHistory() {
        viewModelScope.launch {
            _uiState.update { it.copy(isLoadingHistory = true, errorMessage = null) }
            try {
                // The first time the chat opens today, Raghvi starts with today's briefing.
                // Optional: without Premium (402) or offline, the chat just opens as usual.
                runCatching { ApiClient.authApi.postBriefingToChat() }
                    .onFailure { Log.i("ChatViewModel", "No daily briefing in chat: ${it.message}") }
                val history = ApiClient.authApi.getChatHistory(limit = 50, offset = 0)
                _uiState.update {
                    it.copy(
                        messages = history.messages,
                        isLoadingHistory = false
                    )
                }
            } catch (e: Exception) {
                _uiState.update {
                    it.copy(
                        isLoadingHistory = false,
                        errorMessage = friendlyError(e, "We couldn't load your conversation. Pull to try again.")
                    )
                }
            }
        }
    }

    fun clearHistory() {
        viewModelScope.launch {
            try {
                val response = ApiClient.authApi.clearChatHistory()
                if (response.isSuccessful) {
                    _uiState.update { it.copy(messages = emptyList(), errorMessage = null) }
                } else {
                    _uiState.update {
                        it.copy(errorMessage = "We couldn't clear your conversation. Please try again.")
                    }
                }
            } catch (e: Exception) {
                _uiState.update { it.copy(errorMessage = friendlyError(e, "We couldn't clear your conversation. Please try again.")) }
            }
        }
    }

    fun sendMessage(content: String, context: Context? = null) {
        val trimmed = content.trim()
        if (trimmed.isBlank() || _uiState.value.isSending) return

        val optimisticUserMsg = ChatMessage(
            id = UUID.randomUUID().toString(),
            role = "user",
            content = trimmed,
            tokens_used = 0,
            created_at = java.time.Instant.now().toString()
        )

        _uiState.update {
            it.copy(
                messages = it.messages + optimisticUserMsg,
                isSending = true,
                errorMessage = null,
                pendingMessageRetry = null
            )
        }

        viewModelScope.launch {
            try {
                if (_uiState.value.isLiveGeminiMode) {
                    val historyList = _uiState.value.messages.takeLast(10).map { msg ->
                        mapOf("role" to msg.role, "content" to msg.content)
                    }
                    // 🌟 Stream Raghvi's reply so she speaks as it loads. If streaming
                    // fails, fall back to the single-shot live endpoint (still voiced).
                    try {
                        handleLiveStreaming(trimmed, historyList, context)
                    } catch (streamError: Exception) {
                        AudioPlayer.stop()
                        if (streamError is LiveReplyFailed) throw streamError
                        handleLiveNonStreaming(trimmed, historyList, context)
                    }
                } else {
                    // 💬 Authenticated /chat/send-with-voice API
                    val response = ApiClient.authApi.sendMessageWithVoice(ChatSendRequest(content = trimmed))
                    val audioBase64 = response.audio?.data_base64
                    val provider = response.audio?.provider ?: "Raghvi Voice"

                    val assistantMsg = ChatMessage(
                        id = UUID.randomUUID().toString(),
                        role = "assistant",
                        content = response.assistant_message,
                        tokens_used = response.tokens_used,
                        created_at = java.time.Instant.now().toString(),
                        audio_base64 = audioBase64,
                        audio_provider = provider,
                        action_proposal = response.action_proposal
                    )

                    _uiState.update {
                        it.copy(
                            messages = it.messages + assistantMsg,
                            isSending = false
                        )
                    }
                    runClockAction(assistantMsg, context)

                    // Auto-play voice if enabled; fall back to on-device TTS when there's
                    // no cloned-voice audio.
                    if (_uiState.value.isVoiceAutoPlayEnabled && context != null) {
                        if (!audioBase64.isNullOrBlank()) {
                            AudioPlayer.playBase64(context, assistantMsg.id, audioBase64)
                        } else {
                            RaghviTts.speak(context, response.assistant_message)
                        }
                    }
                }
            } catch (e: Exception) {
                if (e is LiveReplyFailed) {
                    _uiState.update {
                        it.copy(
                            isSending = false,
                            errorMessage = e.message,
                            pendingMessageRetry = trimmed
                        )
                    }
                    return@launch
                }
                // If live Gemini mode fails, fallback to standard send
                try {
                    val fallback = ApiClient.authApi.sendMessage(ChatSendRequest(content = trimmed))
                    val assistantMsg = ChatMessage(
                        id = UUID.randomUUID().toString(),
                        role = "assistant",
                        content = fallback.assistant_message,
                        tokens_used = fallback.tokens_used,
                        created_at = java.time.Instant.now().toString(),
                        action_proposal = fallback.action_proposal
                    )
                    _uiState.update {
                        it.copy(
                            messages = it.messages + assistantMsg,
                            isSending = false
                        )
                    }
                    runClockAction(assistantMsg, context)
                } catch (fallbackError: Exception) {
                    _uiState.update {
                        it.copy(
                            isSending = false,
                            errorMessage = friendlyError(fallbackError, "Your message didn't go through. Tap retry to send it again."),
                            pendingMessageRetry = trimmed
                        )
                    }
                }
            }
        }
    }

    /**
     * Streaming live chat: collect SSE events and play each spoken sentence as it
     * arrives (speak-as-it-loads), then post the final reply bubble. Throws on any
     * stream failure so the caller can fall back to the single-shot endpoint.
     */
    private suspend fun handleLiveStreaming(
        trimmed: String,
        historyList: List<Map<String, String>>,
        context: Context?
    ) {
        val autoPlay = _uiState.value.isVoiceAutoPlayEnabled && context != null
        val msgId = UUID.randomUUID().toString()
        val chunks = mutableListOf<String>()
        var started = false
        var finalMessage: String? = null
        var hindiText: String? = null
        var provider: String? = null
        var proposal: ActionProposalPayload? = null
        var accepted = false
        _uiState.update { it.copy(sendingStatus = null) }

        try {
            LiveVoiceStreamClient.stream(message = trimmed, mode = "chat", history = historyList)
                .collect { event ->
                    when (event) {
                        // The server has the message now; from here on it must not be resent.
                        is LiveVoiceEvent.Meta -> accepted = true
                        is LiveVoiceEvent.Status ->
                            _uiState.update { it.copy(sendingStatus = event.text) }
                        is LiveVoiceEvent.Audio -> {
                            val b64 = event.audioBase64
                            if (!b64.isNullOrBlank()) {
                                chunks.add(b64)
                                if (autoPlay) {
                                    if (!started) {
                                        AudioPlayer.beginStream(context!!, msgId)
                                        started = true
                                    }
                                    AudioPlayer.enqueueStream(b64)
                                }
                            }
                        }
                        is LiveVoiceEvent.Done -> {
                            finalMessage = event.assistantMessage
                            hindiText = event.hindiText
                            provider = event.provider
                            proposal = event.actionProposal
                        }
                        is LiveVoiceEvent.Error ->
                            if (event.retryable) throw IllegalStateException(event.detail)
                            else throw LiveReplyFailed(event.detail)
                    }
                }
        } catch (e: Exception) {
            _uiState.update { it.copy(sendingStatus = null) }
            if (accepted && e !is LiveReplyFailed && e !is kotlinx.coroutines.CancellationException) {
                throw LiveReplyFailed(
                    "The connection dropped before Raghvi's reply arrived. " +
                        "Check the chat before sending it again."
                )
            }
            throw e
        }

        if (autoPlay && started) AudioPlayer.endStream()

        val text = finalMessage ?: if (accepted) {
            throw LiveReplyFailed("Raghvi's reply didn't arrive. Check the chat before sending it again.")
        } else {
            throw IllegalStateException("Stream ended without a reply")
        }

        val assistantMsg = ChatMessage(
            id = msgId,
            role = "assistant",
            content = text,
            tokens_used = 0,
            created_at = java.time.Instant.now().toString(),
            audio_chunks = if (chunks.isNotEmpty()) chunks.toList() else null,
            audio_provider = provider ?: "Raghvi Voice",
            action_proposal = proposal
        )
        _uiState.update {
            it.copy(messages = it.messages + assistantMsg, isSending = false, sendingStatus = null)
        }
        runClockAction(assistantMsg, context)

        // No cloned-voice audio came through but autoplay is on — speak on-device.
        if (autoPlay && chunks.isEmpty()) {
            val spoken = hindiText?.takeIf { it.isNotBlank() } ?: text
            RaghviTts.speak(context!!, spoken)
        }
    }

    /** Single-shot live voice (fallback when streaming is unavailable). */
    private suspend fun handleLiveNonStreaming(
        trimmed: String,
        historyList: List<Map<String, String>>,
        context: Context?
    ) {
        val liveResponse = try {
            ApiClient.authApi.sendLiveGeminiVoice(
                LiveGeminiVoiceRequest(message = trimmed, mode = "chat", history = historyList)
            )
        } catch (e: retrofit2.HttpException) {
            // 503: the server handled the message but no AI provider could answer.
            if (e.code() == 503) throw LiveReplyFailed(friendlyError(e, "Raghvi couldn't reply just now."))
            throw e
        }
        val assistantMsg = ChatMessage(
            id = UUID.randomUUID().toString(),
            role = "assistant",
            content = liveResponse.assistant_message,
            tokens_used = 0,
            created_at = java.time.Instant.now().toString(),
            audio_base64 = liveResponse.audio_base64,
            audio_provider = liveResponse.provider ?: "Gemini Live + IndicF5",
            action_proposal = liveResponse.action_proposal
        )
        _uiState.update { it.copy(messages = it.messages + assistantMsg, isSending = false) }
        runClockAction(assistantMsg, context)

        if (_uiState.value.isVoiceAutoPlayEnabled && context != null) {
            if (!liveResponse.audio_base64.isNullOrBlank()) {
                AudioPlayer.playBase64(context, assistantMsg.id, liveResponse.audio_base64)
            } else {
                val spoken = liveResponse.hindi_text?.takeIf { it.isNotBlank() }
                    ?: liveResponse.assistant_message
                RaghviTts.speak(context, spoken)
            }
        }
    }

    fun playMessageAudio(context: Context, messageId: String, audioBase64: String) {
        AudioPlayer.togglePlay(context, messageId, audioBase64)
    }

    /** Replay a streamed reply's sentences in order. */
    fun playMessageChunks(context: Context, messageId: String, chunks: List<String>) {
        AudioPlayer.togglePlayChunks(context, messageId, chunks)
    }

    fun stopAudio() {
        AudioPlayer.stop()
    }

    fun toggleVoiceAutoPlay() {
        _uiState.update { it.copy(isVoiceAutoPlayEnabled = !it.isVoiceAutoPlayEnabled) }
    }

    fun toggleLiveGeminiMode() {
        _uiState.update { it.copy(isLiveGeminiMode = !it.isLiveGeminiMode) }
    }

    fun setVoiceListeningState(isListening: Boolean, rms: Float = 0f, partialText: String = "") {
        _uiState.update {
            it.copy(
                isListeningVoice = isListening,
                voiceRmsLevel = rms,
                partialVoiceText = partialText
            )
        }
    }

    fun retryFailedMessage(context: Context? = null) {
        val retryContent = _uiState.value.pendingMessageRetry ?: return
        sendMessage(retryContent, context)
    }

    fun dismissError() {
        _uiState.update { it.copy(errorMessage = null) }
    }

    override fun onCleared() {
        super.onCleared()
        AudioPlayer.stop()
    }
}
