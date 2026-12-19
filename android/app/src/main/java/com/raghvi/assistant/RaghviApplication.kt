package com.raghvi.assistant

import android.app.Application
import com.raghvi.assistant.network.ApiClient

/**
 * Sets up the API client once per process, before any component runs. Android can start
 * the process without the UI (to deliver a WhatsApp notification to the listener, an FCM
 * message, or to restart the voice service); those used to fail on their first request
 * because only the chat screen initialised the client.
 */
class RaghviApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        ApiClient.initialize(this)
    }
}
