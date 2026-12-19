package com.raghvi.assistant.ui.chat

import android.util.Log
import com.raghvi.assistant.network.ApiClient
import com.raghvi.assistant.network.UpdateProfileRequest
import kotlinx.serialization.json.JsonObject
import java.time.ZoneId

/**
 * Keeps the backend's copy of the phone's timezone current, so "tomorrow at 4 pm" is
 * booked and read in the user's local time, also after they travel.
 */
object TimezoneSync {
    private const val TAG = "TimezoneSync"

    /** The zone to send, or null when the backend already has it. */
    fun zoneToSend(preferences: JsonObject, deviceZone: String): String? =
        deviceZone.takeIf { it.isNotBlank() && preferences.stringParam("timezone") != it }

    suspend fun syncDeviceTimezone(deviceZone: String = ZoneId.systemDefault().id) {
        try {
            val zone = zoneToSend(ApiClient.authApi.getMe().preferences, deviceZone) ?: return
            ApiClient.authApi.updateProfile(UpdateProfileRequest(timezone = zone))
            Log.i(TAG, "Timezone set to $zone")
        } catch (e: Exception) {
            // Not fatal: meetings fall back to the server's default zone, and the next
            // app start tries again. Logged so the failure is visible.
            Log.w(TAG, "Couldn't sync timezone $deviceZone", e)
        }
    }
}
