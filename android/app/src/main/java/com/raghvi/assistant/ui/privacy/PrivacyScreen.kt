package com.raghvi.assistant.ui.privacy

import com.raghvi.assistant.ui.theme.Sizes
import com.raghvi.assistant.ui.theme.Spacing
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.RecordVoiceOver
import androidx.compose.material.icons.filled.RestartAlt
import androidx.compose.material.icons.filled.UploadFile
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SuggestionChip
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import com.raghvi.assistant.network.ApiClient
import com.raghvi.assistant.network.BriefingPreferences
import com.raghvi.assistant.network.VoiceSettings
import com.raghvi.assistant.network.friendlyError
import androidx.core.content.ContextCompat
import com.raghvi.assistant.voice.wake.WakeSession
import com.raghvi.assistant.voice.wake.WakeWord
import com.raghvi.assistant.voice.wake.WakeWordSetup
import kotlinx.coroutines.launch
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.MultipartBody
import okhttp3.RequestBody.Companion.toRequestBody

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PrivacyScreen(
    onNavigateBack: () -> Unit = {},
    onNavigateToTab: ((String) -> Unit)? = null,
    onNavigateToIntegrations: () -> Unit = {},
    onAccountDeleted: () -> Unit = {}
) {
    val scope = rememberCoroutineScope()
    val context = LocalContext.current
    var isBriefingOptedIn by remember { mutableStateOf(false) }
    var voiceSettings by remember { mutableStateOf(VoiceSettings()) }
    var isLoading by remember { mutableStateOf(false) }
    var statusMessage by remember { mutableStateOf<String?>(null) }
    var showDeleteConfirmDialog by remember { mutableStateOf(false) }
    var customVoiceName by remember { mutableStateOf("") }
    var isCloningVoice by remember { mutableStateOf(false) }

    // Account (profile + password)
    var profileUsername by remember { mutableStateOf("") }
    var profileName by remember { mutableStateOf("") }
    var profilePhone by remember { mutableStateOf("") }
    var isSavingProfile by remember { mutableStateOf(false) }
    var currentPassword by remember { mutableStateOf("") }
    var newPassword by remember { mutableStateOf("") }
    var isChangingPassword by remember { mutableStateOf(false) }

    fun hasMicPermission(): Boolean =
        ContextCompat.checkSelfPermission(context, android.Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED

    // "Hey Raghvi" is a setting of this phone (it listens here), stored locally; the live state
    // comes from the listening service.
    var wakeEnabled by remember { mutableStateOf(WakeWord.isEnabled(context)) }
    val wakeState by WakeWord.state.collectAsState()
    val wakeSetup = remember { WakeWord.setup(context) }

    fun startVoiceDaemon() {
        WakeWord.setEnabled(context, true)
        wakeEnabled = true
        statusMessage = WakeWord.startIfEnabled(context)
            ?.let { "\"Hey Raghvi\" couldn't start: $it." }
            ?: "\"Hey Raghvi\" is on."
    }

    // Requested when the user enables wake-phrase without mic permission yet.
    val micPermissionLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestPermission()
    ) { granted ->
        if (granted) {
            startVoiceDaemon()
        } else {
            WakeWord.setEnabled(context, false)
            wakeEnabled = false
            statusMessage = "Microphone permission is needed for \"Hey Raghvi\"."
        }
    }

    val voicePickerLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.GetContent()
    ) { uri: Uri? ->
        if (uri != null) {
            scope.launch {
                isCloningVoice = true
                statusMessage = "Reading voice sample and uploading for cloning..."
                try {
                    val stream = context.contentResolver.openInputStream(uri)
                        ?: throw IllegalArgumentException("Cannot open voice file stream")
                    val bytes = stream.use { it.readBytes() }
                    val mime = context.contentResolver.getType(uri) ?: "audio/wav"
                    val filePart = MultipartBody.Part.createFormData(
                        "audio_file",
                        "custom_voice_sample.wav",
                        bytes.toRequestBody(mime.toMediaTypeOrNull())
                    )
                    val nameToUse = customVoiceName.ifBlank { "My Cloned Voice" }
                    val namePart = nameToUse.toRequestBody("text/plain".toMediaTypeOrNull())

                    val res = ApiClient.authApi.cloneCustomVoice(filePart, namePart)
                    if (res.voice_settings != null) {
                        voiceSettings = res.voice_settings
                    }
                    statusMessage = res.message
                    customVoiceName = ""
                } catch (e: Exception) {
                    statusMessage = friendlyError(e, "We couldn't set up your voice. Please try again.")
                } finally {
                    isCloningVoice = false
                }
            }
        }
    }

    LaunchedEffect(Unit) {
        try {
            val me = ApiClient.authApi.getMe()
            profileUsername = me.username
            profileName = me.name ?: ""
            profilePhone = me.phone ?: ""
        } catch (_: Exception) {}

        try {
            val prefs = ApiClient.authApi.getBriefingPreferences()
            isBriefingOptedIn = prefs.opt_in
        } catch (_: Exception) {}

        try {
            val vs = ApiClient.authApi.getVoiceSettings()
            voiceSettings = vs
        } catch (_: Exception) {}
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Privacy & Account") },
                navigationIcon = {
                    IconButton(onClick = onNavigateBack) {
                        Icon(
                            imageVector = Icons.AutoMirrored.Filled.ArrowBack,
                            contentDescription = "Back"
                        )
                    }
                },
                colors = TopAppBarDefaults.topAppBarColors(
                    containerColor = MaterialTheme.colorScheme.surfaceContainer
                )
            )
        },
        bottomBar = {
            if (onNavigateToTab != null) {
                com.raghvi.assistant.ui.components.RaghviBottomBar(
                    currentDestination = "privacy",
                    onNavigate = onNavigateToTab
                )
            }
        }
    ) { paddingValues ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(paddingValues)
                .verticalScroll(rememberScrollState())
                .padding(Spacing.lg),
            verticalArrangement = Arrangement.spacedBy(Spacing.lg)
        ) {
            statusMessage?.let {
                Card(
                    colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.secondaryContainer),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text(
                        it,
                        modifier = Modifier.padding(Spacing.md),
                        style = MaterialTheme.typography.bodyMedium
                    )
                }
            }

            // Account — profile details
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(Spacing.lg)) {
                    Text("Your account", style = MaterialTheme.typography.titleMedium)
                    Spacer(modifier = Modifier.height(Spacing.xs))
                    if (profileUsername.isNotBlank()) {
                        Text(
                            "Signed in as $profileUsername",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                    }
                    Spacer(modifier = Modifier.height(Spacing.md))
                    OutlinedTextField(
                        value = profileName,
                        onValueChange = { profileName = it },
                        label = { Text("Name") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    Spacer(modifier = Modifier.height(Spacing.sm))
                    OutlinedTextField(
                        value = profilePhone,
                        onValueChange = { profilePhone = it },
                        label = { Text("Phone (optional)") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )
                    Spacer(modifier = Modifier.height(Spacing.md))
                    Button(
                        onClick = {
                            scope.launch {
                                isSavingProfile = true
                                try {
                                    val updated = ApiClient.authApi.updateProfile(
                                        com.raghvi.assistant.network.UpdateProfileRequest(
                                            name = profileName.trim(),
                                            phone = profilePhone.trim()
                                        )
                                    )
                                    profileName = updated.name ?: ""
                                    profilePhone = updated.phone ?: ""
                                    statusMessage = "Profile saved"
                                } catch (e: Exception) {
                                    statusMessage = friendlyError(e, "We couldn't save your profile.")
                                } finally {
                                    isSavingProfile = false
                                }
                            }
                        },
                        enabled = !isSavingProfile,
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Text(if (isSavingProfile) "Saving…" else "Save profile")
                    }

                    Spacer(modifier = Modifier.height(Spacing.lg))
                    androidx.compose.material3.HorizontalDivider()
                    Spacer(modifier = Modifier.height(Spacing.lg))

                    Text("Change password", style = MaterialTheme.typography.titleSmall, fontWeight = androidx.compose.ui.text.font.FontWeight.Bold)
                    Spacer(modifier = Modifier.height(Spacing.sm))
                    OutlinedTextField(
                        value = currentPassword,
                        onValueChange = { currentPassword = it },
                        label = { Text("Current password") },
                        singleLine = true,
                        visualTransformation = androidx.compose.ui.text.input.PasswordVisualTransformation(),
                        keyboardOptions = androidx.compose.foundation.text.KeyboardOptions(keyboardType = androidx.compose.ui.text.input.KeyboardType.Password),
                        modifier = Modifier.fillMaxWidth()
                    )
                    Spacer(modifier = Modifier.height(Spacing.sm))
                    OutlinedTextField(
                        value = newPassword,
                        onValueChange = { newPassword = it },
                        label = { Text("New password") },
                        singleLine = true,
                        supportingText = {
                            if (newPassword.isNotEmpty() && newPassword.length < 8) {
                                Text("Must be at least 8 characters", color = MaterialTheme.colorScheme.error)
                            }
                        },
                        visualTransformation = androidx.compose.ui.text.input.PasswordVisualTransformation(),
                        keyboardOptions = androidx.compose.foundation.text.KeyboardOptions(keyboardType = androidx.compose.ui.text.input.KeyboardType.Password),
                        modifier = Modifier.fillMaxWidth()
                    )
                    Spacer(modifier = Modifier.height(Spacing.md))
                    Button(
                        onClick = {
                            scope.launch {
                                isChangingPassword = true
                                try {
                                    ApiClient.authApi.changePassword(
                                        com.raghvi.assistant.network.ChangePasswordRequest(
                                            current_password = currentPassword,
                                            new_password = newPassword
                                        )
                                    )
                                    currentPassword = ""
                                    newPassword = ""
                                    statusMessage = "Password updated"
                                } catch (e: Exception) {
                                    statusMessage = friendlyError(e, "We couldn't change your password.")
                                } finally {
                                    isChangingPassword = false
                                }
                            }
                        },
                        enabled = currentPassword.isNotBlank() && newPassword.length >= 8 && !isChangingPassword,
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Text(if (isChangingPassword) "Updating…" else "Update password")
                    }
                }
            }

            // Proactive Briefing Opt-In
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(Spacing.lg)) {
                    Text("Proactive Daily Briefing", style = MaterialTheme.typography.titleMedium)
                    Spacer(modifier = Modifier.height(Spacing.xs))
                    Text(
                        "Receive daily morning summaries of pending tasks and reminders. Quiet hours (10 PM to 7 AM) are strictly respected.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    Spacer(modifier = Modifier.height(Spacing.md))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text("Enable Morning Briefings")
                        Switch(
                            checked = isBriefingOptedIn,
                            onCheckedChange = { checked ->
                                isBriefingOptedIn = checked
                                scope.launch {
                                    try {
                                        ApiClient.authApi.updateBriefingPreferences(
                                            BriefingPreferences(opt_in = checked)
                                        )
                                        statusMessage = if (checked) "Briefings enabled" else "Briefings disabled"
                                    } catch (e: Exception) {
                                        statusMessage = friendlyError(e, "We couldn't save your preferences.")
                                    }
                                }
                            }
                        )
                    }
                }
            }

            // Voice & Speech Synthesis Preferences
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(Spacing.lg)) {
                    Text("Voice & Speech", style = MaterialTheme.typography.titleMedium)
                    Spacer(modifier = Modifier.height(Spacing.xs))
                    Text(
                        "Choose how Raghvi speaks and set your wake word.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    Spacer(modifier = Modifier.height(Spacing.md))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text("Enable Voice Responses")
                        Switch(
                            checked = voiceSettings.voice_enabled,
                            onCheckedChange = { checked ->
                                val updated = voiceSettings.copy(voice_enabled = checked)
                                voiceSettings = updated
                                scope.launch {
                                    try {
                                        ApiClient.authApi.updateVoiceSettings(updated)
                                        statusMessage = if (checked) "Voice speech enabled" else "Voice speech disabled"
                                    } catch (e: Exception) {
                                        statusMessage = friendlyError(e, "We couldn't update your voice settings.")
                                    }
                                }
                            }
                        )
                    }
                    Spacer(modifier = Modifier.height(Spacing.sm))
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text("\"Hey Raghvi\"")
                            Text(
                                "Say it with the app closed. Listens on this phone only and doesn't pause your music.",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                            val wakeStatus = when {
                                wakeSetup is WakeWordSetup.Missing -> "Not available yet: ${wakeSetup.reason}."
                                wakeEnabled -> WakeSession.describe(wakeState)
                                else -> null
                            }
                            wakeStatus?.let {
                                Text(it, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
                            }
                        }
                        Switch(
                            checked = wakeEnabled,
                            enabled = wakeSetup is WakeWordSetup.Ready,
                            onCheckedChange = { checked ->
                                val updated = voiceSettings.copy(voice_activation_enabled = checked)
                                voiceSettings = updated
                                if (checked) {
                                    // A microphone foreground service needs RECORD_AUDIO at
                                    // runtime. Request it first; start only once granted.
                                    if (hasMicPermission()) {
                                        startVoiceDaemon()
                                    } else {
                                        micPermissionLauncher.launch(android.Manifest.permission.RECORD_AUDIO)
                                    }
                                } else {
                                    WakeWord.setEnabled(context, false)
                                    wakeEnabled = false
                                    WakeWord.stop(context)
                                    statusMessage = "\"Hey Raghvi\" is off."
                                }
                                scope.launch {
                                    try {
                                        ApiClient.authApi.updateVoiceSettings(updated)
                                    } catch (e: Exception) {
                                        statusMessage = friendlyError(e, "We couldn't update your wake word.")
                                    }
                                }
                            }
                        )
                    }

                    Spacer(modifier = Modifier.height(Spacing.lg))
                    androidx.compose.material3.HorizontalDivider(modifier = Modifier.padding(vertical = Spacing.xs))
                    Spacer(modifier = Modifier.height(Spacing.sm))

                    Text(
                        "Make Raghvi sound like you",
                        style = MaterialTheme.typography.titleSmall,
                        fontWeight = androidx.compose.ui.text.font.FontWeight.Bold
                    )
                    Spacer(modifier = Modifier.height(Spacing.xs))
                    Text(
                        "Upload a 10–30s clip of your voice (.mp3, .wav, .m4a) and Raghvi can reply in your own voice.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    Spacer(modifier = Modifier.height(Spacing.sm))

                    // Active Voice Status Chip
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        if (voiceSettings.selected_voice_id == "custom") {
                            SuggestionChip(
                                onClick = {},
                                label = { Text("Active: ${voiceSettings.custom_voice_name ?: "Your Cloned Voice"}") }
                            )
                            TextButton(
                                onClick = {
                                    scope.launch {
                                        try {
                                            val res = ApiClient.authApi.resetDefaultVoice()
                                            if (res.voice_settings != null) {
                                                voiceSettings = res.voice_settings
                                            }
                                            statusMessage = "Reset to default Raghvi voice."
                                        } catch (e: Exception) {
                                            statusMessage = friendlyError(e, "We couldn't reset your voice.")
                                        }
                                    }
                                }
                            ) {
                                Icon(Icons.Filled.RestartAlt, contentDescription = null, modifier = Modifier.size(Sizes.iconSm))
                                Spacer(modifier = Modifier.width(Spacing.xs))
                                Text("Reset to Default")
                            }
                        } else {
                            SuggestionChip(
                                onClick = {},
                                label = { Text("Active: Raghvi's default voice") }
                            )
                        }
                    }

                    Spacer(modifier = Modifier.height(Spacing.sm))

                    OutlinedTextField(
                        value = customVoiceName,
                        onValueChange = { customVoiceName = it },
                        label = { Text("Custom Voice Label (e.g. Vishal's Voice)") },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth()
                    )

                    Spacer(modifier = Modifier.height(Spacing.sm))

                    if (isCloningVoice) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            modifier = Modifier.padding(vertical = Spacing.xs)
                        ) {
                            CircularProgressIndicator(modifier = Modifier.size(Sizes.iconMd), strokeWidth = Spacing.xxs)
                            Spacer(modifier = Modifier.width(Spacing.sm))
                            Text("Cloning your voice... Please wait", style = MaterialTheme.typography.bodySmall)
                        }
                    } else {
                        Button(
                            onClick = { voicePickerLauncher.launch("audio/*") },
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Icon(Icons.Filled.RecordVoiceOver, contentDescription = null, modifier = Modifier.size(Sizes.iconMd))
                            Spacer(modifier = Modifier.width(Spacing.sm))
                            Text("Feed Voice Audio for Cloning")
                        }
                    }
                }
            }

            // Connected Accounts & Communications — managed on a dedicated screen
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(Spacing.lg)) {
                    Text("Connected Accounts & Communications", style = MaterialTheme.typography.titleMedium)
                    Spacer(modifier = Modifier.height(Spacing.xs))
                    Text(
                        "Connect Gmail and WhatsApp, sync your inbox, and manage linked accounts.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    Spacer(modifier = Modifier.height(Spacing.md))
                    Button(onClick = onNavigateToIntegrations) {
                        Text("Manage Integrations")
                    }
                }
            }

            // Data Export
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(Spacing.lg)) {
                    Text("Data Portability & Export", style = MaterialTheme.typography.titleMedium)
                    Spacer(modifier = Modifier.height(Spacing.xs))
                    Text(
                        "Download a structured JSON archive of all your personal data, including chat history, memories, tasks, and subscriptions.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    Spacer(modifier = Modifier.height(Spacing.md))
                    Button(
                        onClick = {
                            scope.launch {
                                isLoading = true
                                try {
                                    val export = ApiClient.authApi.exportUserData()
                                    statusMessage = "Export generated successfully (${export.size} top-level categories)."
                                } catch (e: Exception) {
                                    statusMessage = friendlyError(e, "We couldn't export your data right now.")
                                } finally {
                                    isLoading = false
                                }
                            }
                        },
                        enabled = !isLoading
                    ) {
                        Text("Export My Data")
                    }
                }
            }

            // Danger Zone — Delete Account
            Card(
                modifier = Modifier.fillMaxWidth(),
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer.copy(alpha = 0.3f))
            ) {
                Column(modifier = Modifier.padding(Spacing.lg)) {
                    Text("Danger Zone", style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.error)
                    Spacer(modifier = Modifier.height(Spacing.xs))
                    Text(
                        "Permanently delete your account and all associated conversations, memories, and task records. This action cannot be undone.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                    Spacer(modifier = Modifier.height(Spacing.md))
                    Button(
                        onClick = { showDeleteConfirmDialog = true },
                        colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error)
                    ) {
                        Text("Delete Account Permanently")
                    }
                }
            }
        }
    }

    if (showDeleteConfirmDialog) {
        AlertDialog(
            onDismissRequest = { showDeleteConfirmDialog = false },
            title = { Text("Delete Account?") },
            text = { Text("Are you absolutely sure you want to permanently delete your Raghvi account? All stored memories and history will be instantly erased.") },
            confirmButton = {
                Button(
                    onClick = {
                        showDeleteConfirmDialog = false
                        scope.launch {
                            try {
                                ApiClient.authApi.deleteAccount()
                                ApiClient.tokens().clearTokens()
                                onAccountDeleted()
                            } catch (e: Exception) {
                                statusMessage = friendlyError(e, "We couldn't delete your account. Please try again.")
                            }
                        }
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error)
                ) {
                    Text("Delete Forever")
                }
            },
            dismissButton = {
                OutlinedButton(onClick = { showDeleteConfirmDialog = false }) {
                    Text("Cancel")
                }
            }
        )
    }
}
