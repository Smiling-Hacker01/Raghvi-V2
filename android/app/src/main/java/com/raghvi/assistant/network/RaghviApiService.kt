package com.raghvi.assistant.network

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject
import okhttp3.MultipartBody
import okhttp3.RequestBody
import okhttp3.ResponseBody
import retrofit2.Response
import retrofit2.http.Body
import retrofit2.http.DELETE
import retrofit2.http.GET
import retrofit2.http.Multipart
import retrofit2.http.PATCH
import retrofit2.http.Part
import retrofit2.http.Path
import retrofit2.http.POST
import retrofit2.http.Query

@Serializable
data class StatusResponse(val status: String)

@Serializable
data class RegisterRequest(
    val username: String,
    val email: String,
    val password: String,
    val name: String? = null,
    val phone: String? = null
)

@Serializable
data class LoginRequest(val username: String, val password: String)

@Serializable
data class RefreshRequest(val refresh_token: String)

@Serializable
data class LogoutRequest(val refresh_token: String)

@Serializable
data class DeviceRegisterRequest(val token: String, val platform: String = "android")

@Serializable
data class AuthTokens(
    val access_token: String,
    val refresh_token: String,
    val token_type: String = "bearer"
)

@Serializable
data class UserProfile(
    val id: String,
    val username: String,
    val email: String,
    val name: String? = null,
    val phone: String? = null,
    val preferences: JsonObject = JsonObject(emptyMap())
)

@Serializable
data class UpdateProfileRequest(
    val name: String? = null,
    val phone: String? = null,
    val email: String? = null,
    /** IANA zone such as "Asia/Kolkata", so meetings use the phone's local time. */
    val timezone: String? = null
)

@Serializable
data class ChangePasswordRequest(
    val current_password: String,
    val new_password: String
)

@Serializable
data class ForgotPasswordRequest(val email: String)

@Serializable
data class ResetPasswordRequest(
    val email: String,
    val code: String,
    val new_password: String
)

// M2 — Chat Models
@Serializable
data class ChatSendRequest(
    val content: String
)

@Serializable
data class CitationModel(
    val id: Int,
    val title: String,
    val url: String,
    val snippet: String = ""
)

@Serializable
data class AudioPayload(
    val data_base64: String,
    val provider: String = "default",
    val sample_rate: Int = 24000,
    val mime_type: String = "audio/wav"
)

@Serializable
data class ActionProposalPayload(
    val proposal_id: String? = null,
    val id: String? = null,
    val action_type: String,
    val parameters: JsonObject = JsonObject(emptyMap()),
    val description: String? = null,
    val meet_link: String? = null,
    val status: String? = null
)

@Serializable
data class ChatSendResponse(
    val user_message: String,
    val assistant_message: String,
    val tokens_used: Int? = null,
    val citations: List<CitationModel>? = null,
    val action_proposal: ActionProposalPayload? = null
)

@Serializable
data class ChatSendWithVoiceResponse(
    val user_message: String,
    val assistant_message: String,
    val tokens_used: Int? = null,
    val citations: List<CitationModel>? = null,
    val audio: AudioPayload? = null,
    val action_proposal: ActionProposalPayload? = null
)

@Serializable
data class LiveGeminiVoiceRequest(
    val message: String,
    val mode: String = "chat",
    val history: List<Map<String, String>> = emptyList(),
    val sidecar_url: String? = null,
    val speed: Float = 1.0f
)

@Serializable
data class LiveGeminiVoiceResponse(
    val user_message: String,
    val assistant_message: String,
    val hindi_text: String? = null,
    val audio_base64: String? = null,
    val provider: String? = null,
    val action_proposal: ActionProposalPayload? = null
)

@Serializable
data class VoiceModel(
    val id: String,
    val name: String,
    val language: String = "hi",
    val provider: String = "indicf5",
    val description: String? = null
)

@Serializable
data class VoiceSettings(
    val voice_enabled: Boolean = true,
    val speaking_style: String = "conversational",
    val language: String = "hi",
    val voice_activation_enabled: Boolean = false,
    val allow_interruptions: Boolean = true,
    val personalized_voice_enabled: Boolean = true,
    val selected_voice_id: String? = null,
    val custom_voice_name: String? = null
)

@Serializable
data class CustomVoiceCloneResponse(
    val status: String,
    val voice_name: String? = null,
    val message: String,
    val voice_settings: VoiceSettings? = null
)

@Serializable
data class ChatMessage(
    val id: String,
    val role: String,
    val content: String,
    val tokens_used: Int? = null,
    val created_at: String,
    val audio_base64: String? = null,
    // Sentence-by-sentence audio for a streamed reply; replayed as a gapless queue.
    val audio_chunks: List<String>? = null,
    val audio_provider: String? = null,
    val action_proposal: ActionProposalPayload? = null
)

@Serializable
data class ChatHistoryResponse(
    val messages: List<ChatMessage> = emptyList(),
    val total: Int = 0,
    val has_more: Boolean = false
)

@Serializable
data class ConversationMetadata(
    val id: String,
    val user_id: String,
    val title: String,
    val created_at: String,
    val updated_at: String,
    val message_count: Int = 0
)

// M3 — Memory Models
@Serializable
data class MemoryItem(
    val id: String,
    val content: String,
    val is_sensitive: Boolean = false,
    val is_approved: Boolean = false,
    val created_at: String,
    val updated_at: String
)

@Serializable
data class MemoryListResponse(
    val memories: List<MemoryItem> = emptyList(),
    val total: Int = 0,
    val approved_count: Int = 0,
    val pending_count: Int = 0,
    val deleted_count: Int = 0
)

@Serializable
data class MemoryCreateRequest(
    val content: String
)

@Serializable
data class MemoryApprovalRequest(
    val approved: Boolean
)

@Serializable
data class CalendarEventItem(
    val id: String,
    val title: String,
    val start: String,
    val end: String,
    val attendees: List<String> = emptyList(),
    val meet_link: String? = null,
    val html_link: String? = null
)

/** status: ok, premium_required, not_connected, needs_reauth or unavailable. */
@Serializable
data class CalendarEventsResponse(
    val status: String,
    val timezone: String,
    val events: List<CalendarEventItem> = emptyList(),
    val detail: String? = null
)

// M4 — Task Models
@Serializable
data class TaskItem(
    val id: String,
    val title: String,
    val description: String? = null,
    val status: String = "pending",
    val priority: String = "medium",
    val created_at: String,
    val updated_at: String,
    val due_date: String? = null,
    val completed_at: String? = null,
    val tags: String? = null,
    val auto_extracted: Boolean = false,
    /** "task" (one day), "habit" (every day) or "goal" (has a deadline). */
    val kind: String = "task",
    val failed_at: String? = null,
    val remind_time: String? = null,
    val reschedule_count: Int = 0,
    /** Habits: checked off today, and done days in a row. */
    val done_today: Boolean = false,
    val streak: Int = 0
)

@Serializable
data class TaskListResponse(
    val tasks: List<TaskItem> = emptyList(),
    val total: Int = 0,
    val pending_count: Int = 0,
    val in_progress_count: Int = 0,
    val completed_count: Int = 0,
    val failed_count: Int = 0
)

@Serializable
data class TaskCreateRequest(
    val title: String,
    val description: String? = null,
    val priority: String = "medium",
    val due_date: String? = null,
    val tags: String? = null,
    val kind: String = "task",
    val remind_time: String? = null
)

@Serializable
data class TaskUpdateRequest(
    val title: String? = null,
    val description: String? = null,
    val status: String? = null,
    val priority: String? = null,
    val due_date: String? = null,
    val tags: List<String>? = null
)

// Subscriptions & Billing
@Serializable
data class SubscriptionPlan(
    val id: String,
    val name: String,
    val description: String? = null,
    val price_usd: Double = 0.0,
    val price_inr: Double? = null,
    val play_product_id: String? = null,
    val billing_cycle: String = "monthly",
    val max_custom_voices: Int = 0,
    val supported_languages: String = "",
    val daily_message_limit: Int? = null,
    val priority_support: Boolean = false,
    val family_sharing_slots: Int = 0
)

@Serializable
data class SubscriptionListResponse(
    val plans: List<SubscriptionPlan> = emptyList(),
    val user_current_plan: String? = null
)

@Serializable
data class UserSubscriptionResponse(
    val id: String,
    val user_id: String,
    val plan_id: String,
    val plan_name: String,
    val started_at: String,
    val expires_at: String,
    val is_active: Boolean = false,
    val is_expired: Boolean = false,
    val days_remaining: Int = 0,
    val auto_renew: Boolean = false,
    val provider_name: String? = null,
    val provider_subscription_id: String? = null
)

@Serializable
data class CheckoutSessionRequest(
    val plan_id: String,
    val success_url: String,
    val cancel_url: String,
    val metadata: Map<String, String>? = null
)

@Serializable
data class CheckoutSessionResponse(
    val provider_name: String,
    val session_id: String,
    val checkout_url: String,
    val expires_at: Long? = null
)

@Serializable
data class BriefingChatResponse(val message: BriefingChatMessage? = null)

@Serializable
data class BriefingChatMessage(val id: String, val role: String, val content: String, val created_at: String)

@Serializable
data class ConfirmCheckoutRequest(val session_id: String)

@Serializable
data class ConfirmCheckoutResponse(val status: String, val plan_id: String? = null)

@Serializable
data class PlayVerifyRequest(
    val product_id: String,
    val purchase_token: String
)

@Serializable
data class PlayVerifyResponse(
    val status: String,
    val plan_id: String? = null
)

@Serializable
data class SubscriptionStats(
    val plan_id: String? = null,
    val plan_name: String? = null,
    val is_active: Boolean = false,
    val days_remaining: Int = 0,
    val has_premium_access: Boolean = false,
    val in_trial: Boolean = false,
    val trial_days_remaining: Int = 0
)

interface RaghviApiService {
    @GET("/health")
    suspend fun getHealth(): StatusResponse

    @GET("/ready")
    suspend fun getReady(): StatusResponse

    // M1 — Auth
    @POST("/auth/register")
    suspend fun register(@Body request: RegisterRequest): AuthTokens

    @POST("/auth/signup")
    suspend fun signup(@Body request: RegisterRequest): AuthTokens

    @POST("/auth/login")
    suspend fun login(@Body request: LoginRequest): AuthTokens

    @POST("/auth/refresh")
    suspend fun refresh(@Body request: RefreshRequest): AuthTokens

    // 204 No Content endpoints return a nullable Unit so Retrofit's empty-body
    // handling doesn't throw on success (it still throws on real HTTP errors).
    @POST("/auth/logout")
    suspend fun logout(@Body request: LogoutRequest): Unit?

    @POST("/auth/revoke-all")
    suspend fun revokeAll(): Unit?

    @GET("/auth/me")
    suspend fun getMe(): UserProfile

    @PATCH("/auth/me")
    suspend fun updateProfile(@Body request: UpdateProfileRequest): UserProfile

    @POST("/auth/change-password")
    suspend fun changePassword(@Body request: ChangePasswordRequest): Unit?

    @POST("/auth/forgot-password")
    suspend fun forgotPassword(@Body request: ForgotPasswordRequest)

    @POST("/auth/reset-password")
    suspend fun resetPassword(@Body request: ResetPasswordRequest): Unit?

    // Push device registration
    @POST("/devices/register")
    suspend fun registerDevice(@Body request: DeviceRegisterRequest)

    @DELETE("/devices/{token}")
    suspend fun unregisterDevice(@Path("token") token: String): Unit?

    // M2 — Chat
    @POST("/chat/send")
    suspend fun sendMessage(@Body request: ChatSendRequest): ChatSendResponse

    @POST("/chat/send-with-voice")
    suspend fun sendMessageWithVoice(@Body request: ChatSendRequest): ChatSendWithVoiceResponse

    @POST("/chat/live-gemini-voice")
    suspend fun sendLiveGeminiVoice(@Body request: LiveGeminiVoiceRequest): LiveGeminiVoiceResponse

    @GET("/chat/history")
    suspend fun getChatHistory(
        @Query("limit") limit: Int = 50,
        @Query("offset") offset: Int = 0
    ): ChatHistoryResponse

    // Returns 204 No Content; use Response<Unit> so the empty body doesn't throw.
    @DELETE("/chat/history")
    suspend fun clearChatHistory(): Response<Unit>

    @GET("/chat/")
    suspend fun getConversation(): ConversationMetadata

    // Voice Settings & Catalog
    @GET("/voices/settings")
    suspend fun getVoiceSettings(): VoiceSettings

    @retrofit2.http.PUT("/voices/settings")
    suspend fun updateVoiceSettings(@Body settings: VoiceSettings): VoiceSettings

    @Multipart
    @POST("/voices/clone-custom-sample")
    suspend fun cloneCustomVoice(
        @Part audio_file: MultipartBody.Part,
        @Part("voice_name") voiceName: RequestBody
    ): CustomVoiceCloneResponse

    @POST("/voices/reset-default")
    suspend fun resetDefaultVoice(): CustomVoiceCloneResponse

    // M3 — Memories
    @GET("/memories")
    suspend fun getApprovedMemories(@Query("limit") limit: Int = 50): MemoryListResponse

    @GET("/memories/pending")
    suspend fun getPendingMemories(): MemoryListResponse

    @POST("/memories")
    suspend fun createMemory(@Body request: MemoryCreateRequest)

    @POST("/memories/{id}/approve")
    suspend fun approveMemory(
        @Path("id") id: String,
        @Body request: MemoryApprovalRequest
    ): MemoryItem

    @DELETE("/memories/{id}")
    suspend fun deleteMemory(@Path("id") id: String): Unit?

    // M4 — Tasks
    @GET("/tasks")
    suspend fun getTasks(@Query("status") status: String? = null): TaskListResponse

    @POST("/tasks")
    suspend fun createTask(@Body request: TaskCreateRequest): TaskItem

    @PATCH("/tasks/{id}")
    suspend fun updateTask(
        @Path("id") id: String,
        @Body request: TaskUpdateRequest
    ): TaskItem

    @POST("/tasks/{id}/complete")
    suspend fun completeTask(@Path("id") id: String): TaskItem

    @DELETE("/tasks/{id}")
    suspend fun deleteTask(@Path("id") id: String): Unit?

    // M5 — Briefings
    @GET("/briefings/today")
    suspend fun getTodayBriefing(): BriefingResponse

    @GET("/briefings/preferences")
    suspend fun getBriefingPreferences(): BriefingPreferences

    @PATCH("/briefings/preferences")
    suspend fun updateBriefingPreferences(@Body prefs: BriefingPreferences): BriefingPreferences

    /** Raghvi adds today's briefing to the chat, once a day; message is null otherwise. */
    @POST("/briefings/chat")
    suspend fun postBriefingToChat(): BriefingChatResponse

    // M6 — Safe Actions
    @POST("/actions/propose")
    suspend fun proposeAction(@Body request: ActionProposalRequest): ActionProposalResponse

    @GET("/actions/{id}")
    suspend fun getActionProposal(@Path("id") id: String): ActionProposalResponse

    @POST("/actions/{id}/confirm")
    suspend fun confirmAction(
        @Path("id") id: String,
        @Body request: ActionConfirmationRequest
    ): ActionProposalResponse

    // M7 — Privacy & Lifecycle
    @GET("/users/export")
    suspend fun exportUserData(): JsonObject

    @DELETE("/users/me")
    suspend fun deleteAccount(): Unit?

    // Real Communications Sync (WhatsApp notifications / emails)
    @POST("/communications/seed")
    suspend fun seedCommunication(@Body request: SeedCommunicationRequest): JsonObject

    // Communications (Email & WhatsApp)
    @GET("/communications/emails")
    suspend fun getEmails(
        @Query("q") query: String? = null,
        @Query("sender") sender: String? = null,
        @Query("unread_only") unreadOnly: Boolean = false,
        @Query("limit") limit: Int = 20
    ): List<EmailItem>

    @GET("/communications/emails/{id}/thread")
    suspend fun getEmailThread(@Path("id") id: String): List<EmailItem>

    @POST("/communications/emails/{id}/draft-reply")
    suspend fun draftEmailReply(
        @Path("id") id: String,
        @Body request: DraftReplyRequest? = null
    ): DraftReplyResponse

    @GET("/communications/whatsapp")
    suspend fun getWhatsAppMessages(
        @Query("sender") sender: String? = null,
        @Query("unread_only") unreadOnly: Boolean = false,
        @Query("limit") limit: Int = 20
    ): List<WhatsAppItem>

    @POST("/communications/whatsapp/draft-reply")
    suspend fun draftWhatsAppReply(
        @Query("sender") sender: String,
        @Body request: DraftReplyRequest? = null
    ): DraftReplyResponse

    @POST("/communications/meetings/schedule")
    suspend fun scheduleMeeting(@Body request: ScheduleMeetingRequest): ScheduleMeetingResponse

    @GET("/calendar/events")
    suspend fun getCalendarEvents(@Query("days") days: Int = 1): CalendarEventsResponse

    // Connected Accounts & Google 1-Click Sync
    @GET("/connected-accounts")
    suspend fun getConnectedAccounts(): List<ConnectedAccount>

    @DELETE("/connected-accounts/{id}")
    suspend fun disconnectConnectedAccount(@Path("id") id: String): DisconnectAccountResponse

    @GET("/connected-accounts/oauth/google/authorize")
    suspend fun getGoogleOAuthAuthorizeUrl(
        @Query("account_label") accountLabel: String = "Personal Gmail"
    ): GoogleOAuthAuthorizeResponse

    @POST("/connected-accounts/sync-all")
    suspend fun syncAllConnectedAccounts(): List<SyncAccountResult>

    // M8 — Subscriptions & Billing
    @GET("/subscriptions/plans")
    suspend fun getSubscriptionPlans(): SubscriptionListResponse

    @GET("/subscriptions/me")
    suspend fun getMySubscription(): UserSubscriptionResponse

    @GET("/subscriptions/stats")
    suspend fun getSubscriptionStats(): SubscriptionStats

    @POST("/subscriptions/upgrade")
    suspend fun upgradeSubscription(@Body request: CheckoutSessionRequest): CheckoutSessionResponse

    @POST("/subscriptions/confirm")
    suspend fun confirmCheckout(@Body request: ConfirmCheckoutRequest): ConfirmCheckoutResponse

    @POST("/subscriptions/google-play/verify")
    suspend fun verifyGooglePlayPurchase(@Body request: PlayVerifyRequest): PlayVerifyResponse

    // Meetings & Audio Intelligence
    @GET("/meetings")
    suspend fun getMeetings(
        @Query("q") query: String? = null,
        @Query("limit") limit: Int = 50
    ): MeetingListResponse

    @GET("/meetings/{id}")
    suspend fun getMeeting(@Path("id") id: String): MeetingNoteItem

    @POST("/meetings")
    suspend fun createMeeting(@Body request: MeetingCreateRequest): MeetingNoteItem

    @Multipart
    @POST("/meetings/upload-audio")
    suspend fun uploadMeetingAudio(
        @Part file: MultipartBody.Part,
        @Part("title") title: RequestBody
    ): MeetingNoteItem

    @PATCH("/meetings/{id}")
    suspend fun updateMeeting(
        @Path("id") id: String,
        @Body request: MeetingUpdateRequest
    ): MeetingNoteItem

    @DELETE("/meetings/{id}")
    suspend fun deleteMeeting(@Path("id") id: String): Unit?

    @GET("/meetings/{id}/export")
    suspend fun exportMeetingMarkdown(@Path("id") id: String): ResponseBody
}

// M5 Data Models
@Serializable
data class BriefingPreferences(
    val opt_in: Boolean = true,
    val quiet_hours_start: Int = 22,
    val quiet_hours_end: Int = 7,
    val morning_time: String = "08:00"
)

@Serializable
data class BriefingTaskItem(
    val id: String,
    val title: String,
    val priority: String = "medium",
    val due_date: String? = null
)

@Serializable
data class BriefingResponse(
    val date: String,
    val greeting: String,
    val summary: String,
    val pending_tasks_count: Int = 0,
    val overdue_tasks_count: Int = 0,
    val tasks: List<BriefingTaskItem> = emptyList(),
    val is_quiet_hours: Boolean = false,
    val opted_in: Boolean = false
)

// M6 Data Models
@Serializable
data class ActionProposalRequest(
    val action_type: String,
    val parameters: JsonObject = JsonObject(emptyMap()),
    val description: String? = null
)

@Serializable
data class ActionConfirmationRequest(
    val confirmed: Boolean
)

@Serializable
data class ActionProposalResponse(
    val id: String,
    val user_id: String,
    val action_type: String,
    val parameters: JsonObject = JsonObject(emptyMap()),
    val status: String,
    val description: String? = null,
    val expires_at: String,
    val created_at: String,
    val confirmed_at: String? = null,
    // What actually happened when a confirmed action executed (e.g. who was invited).
    val outcome: String? = null
)

@Serializable
data class SeedCommunicationRequest(
    val channel: String,
    val sender: String,
    val sender_name: String,
    val recipient: String = "me",
    val subject: String? = null,
    val body: String,
    val thread_id: String? = null,
    val account_id: String? = null,
    val account_label: String? = null,
    /** ISO-8601 time the message arrived (from the notification), for de-duplication. */
    val received_at: String? = null
)

// Communications & Meeting Scheduler Models
@Serializable
data class EmailItem(
    val id: String,
    val sender: String,
    val sender_name: String,
    val recipient: String,
    val subject: String,
    val body: String,
    val thread_id: String? = null,
    val account_id: String? = null,
    val account_label: String? = null,
    val is_read: Boolean = false,
    val received_at: String
)

@Serializable
data class WhatsAppItem(
    val id: String,
    val sender: String,
    val sender_name: String,
    val recipient: String,
    val body: String,
    val account_id: String? = null,
    val account_label: String? = null,
    val is_read: Boolean = false,
    val received_at: String
)

@Serializable
data class DraftReplyRequest(
    val user_instructions: String? = null
)

@Serializable
data class DraftReplyResponse(
    val draft_reply: String,
    val recipient: String,
    val channel: String,
    val context_summary: String
)

@Serializable
data class ScheduleMeetingRequest(
    val title: String,
    val date: String,
    val time: String,
    val attendees: List<String> = emptyList(),
    val description: String? = null,
    val auto_confirm: Boolean = false
)

@Serializable
data class ScheduleMeetingResponse(
    val proposal_id: String? = null,
    val status: String,
    val description: String,
    val meet_link: String? = null,
    val message: String? = null
)

@Serializable
data class ConnectedAccount(
    val id: String,
    val account_type: String,
    val account_label: String,
    val provider: String = "",
    // The connected address, e.g. the Gmail address Google confirmed.
    val identifier: String = "",
    val is_active: Boolean = true,
    // Google ended Raghvi's access; nothing syncs until the user reconnects.
    val needs_reauth: Boolean = false,
    val last_synced_at: String? = null
)

@Serializable
data class DisconnectAccountResponse(
    val status: String,
    val account_id: String
)

@Serializable
data class GoogleOAuthAuthorizeResponse(
    val authorization_url: String,
    val state: String,
    val configured: Boolean = true,
    val instructions: String? = null
)

@Serializable
data class SyncAccountResult(
    val account_id: String,
    val account_label: String,
    val synced_count: Int = 0,
    // success, skipped, needs_reauth or error
    val status: String,
    val message: String = ""
)

// Meeting Notes & Audio Intelligence Models
@Serializable
data class MeetingActionItem(
    val task: String = "",
    val owner: String = "Unassigned"
)

@Serializable
data class MeetingNoteItem(
    val id: String,
    val title: String,
    val meeting_date: String = "",
    val duration_seconds: Int = 0,
    val raw_transcript: String = "",
    val summary: String = "",
    val key_decisions: List<String> = emptyList(),
    val discussion_points: List<String> = emptyList(),
    val action_items: List<MeetingActionItem> = emptyList(),
    val confidence_score: Double = 0.95,
    val uncertainty_notes: String? = null,
    val created_at: String = "",
    val updated_at: String = ""
)

@Serializable
data class MeetingListResponse(
    val meetings: List<MeetingNoteItem> = emptyList(),
    val total: Int = 0
)

@Serializable
data class MeetingCreateRequest(
    val title: String,
    val transcript: String,
    val duration_seconds: Int = 0,
    val meeting_date: String? = null
)

@Serializable
data class MeetingUpdateRequest(
    val title: String? = null,
    val summary: String? = null,
    val key_decisions: List<String>? = null,
    val discussion_points: List<String>? = null
)

