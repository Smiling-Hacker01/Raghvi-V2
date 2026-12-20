package com.raghvi.assistant.voice.wake

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import com.raghvi.assistant.MainActivity
import com.raghvi.assistant.R

/**
 * After a reboot or an app update, Android doesn't allow a microphone service to start from
 * the background. If the user had "Hey Raghvi" on, post a notification instead; opening the
 * app from it starts listening again (MainActivity calls [WakeWord.startIfEnabled]).
 */
class WakeWordBootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED && intent.action != Intent.ACTION_MY_PACKAGE_REPLACED) return
        if (!WakeWord.isEnabled(context)) return
        val manager = NotificationManagerCompat.from(context)
        if (!manager.areNotificationsEnabled()) {
            Log.w(TAG, "\"Hey Raghvi\" is on but notifications are off; it resumes when the app is opened")
            return
        }
        context.getSystemService(NotificationManager::class.java)?.createNotificationChannel(
            NotificationChannel(CHANNEL_ID, "Hey Raghvi", NotificationManager.IMPORTANCE_DEFAULT)
        )
        val open = PendingIntent.getActivity(
            context,
            0,
            Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )
        val notification = NotificationCompat.Builder(context, CHANNEL_ID)
            .setSmallIcon(R.mipmap.ic_launcher)
            .setContentTitle("\"Hey Raghvi\" is paused")
            .setContentText("Tap to start listening again.")
            .setContentIntent(open)
            .setAutoCancel(true)
            .build()
        try {
            manager.notify(NOTIFICATION_ID, notification)
        } catch (e: SecurityException) {
            Log.w(TAG, "Notification permission missing", e)
        }
    }

    companion object {
        private const val TAG = "WakeWordBoot"
        private const val CHANNEL_ID = "raghvi_wake_resume"
        const val NOTIFICATION_ID = 2027
    }
}
