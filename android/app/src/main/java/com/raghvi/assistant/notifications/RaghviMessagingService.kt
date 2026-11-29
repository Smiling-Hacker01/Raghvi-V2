package com.raghvi.assistant.notifications

import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage

/** Receives FCM pushes: re-registers rotated tokens and shows notifications. */
class RaghviMessagingService : FirebaseMessagingService() {

    override fun onNewToken(token: String) {
        DeviceRegistrar.register(token)
    }

    override fun onMessageReceived(message: RemoteMessage) {
        val title = message.notification?.title ?: message.data["title"] ?: "Raghvi"
        val body = message.notification?.body ?: message.data["body"].orEmpty()
        NotificationHelper.show(applicationContext, title, body)
    }
}
