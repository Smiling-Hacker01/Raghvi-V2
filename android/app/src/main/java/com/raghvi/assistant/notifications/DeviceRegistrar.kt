package com.raghvi.assistant.notifications

import android.content.Context
import android.util.Log
import com.google.firebase.messaging.FirebaseMessaging
import com.raghvi.assistant.network.ApiClient
import com.raghvi.assistant.network.DeviceRegisterRequest
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch

/** Registers this device's FCM token with the backend so it can receive push. */
object DeviceRegistrar {

    fun registerCurrentToken(context: Context) {
        // FirebaseMessaging.getInstance() throws synchronously if Firebase isn't
        // initialized; never let that bubble up and block the caller (e.g. sign-in).
        try {
            FirebaseMessaging.getInstance().token
                .addOnSuccessListener { token -> register(token) }
                .addOnFailureListener { e -> Log.w(TAG, "Fetching FCM token failed: ${e.message}") }
        } catch (e: Exception) {
            Log.w(TAG, "FCM unavailable; skipping device registration: ${e.message}")
        }
    }

    fun register(token: String) {
        CoroutineScope(Dispatchers.IO).launch {
            try {
                ApiClient.authApi.registerDevice(DeviceRegisterRequest(token = token))
            } catch (e: Exception) {
                Log.w(TAG, "Device registration failed: ${e.message}")
            }
        }
    }

    private const val TAG = "DeviceRegistrar"
}
