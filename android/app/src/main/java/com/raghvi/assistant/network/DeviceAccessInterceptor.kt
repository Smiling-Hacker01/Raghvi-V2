package com.raghvi.assistant.network

import okhttp3.Interceptor
import okhttp3.Response

/**
 * Tells the backend what this phone currently lets Raghvi use, on every request, in the
 * `X-Raghvi-Device-Access` header (e.g. `whatsapp_notifications=on`).
 *
 * Some integrations live only on the phone: WhatsApp messages reach Raghvi through Android
 * notification access, which the server cannot see. With this header Raghvi can say
 * "turn on WhatsApp notification access first" instead of guessing that no message came.
 *
 * [readAccess] is read fresh for each request, so turning access on or off takes effect
 * on the very next message. Nothing is sent when it reports nothing.
 */
class DeviceAccessInterceptor(
    private val readAccess: () -> Map<String, Boolean>
) : Interceptor {

    override fun intercept(chain: Interceptor.Chain): Response {
        val value = headerValue(readAccess())
        val request = if (value.isEmpty()) {
            chain.request()
        } else {
            chain.request().newBuilder().header(HEADER, value).build()
        }
        return chain.proceed(request)
    }

    companion object {
        const val HEADER = "X-Raghvi-Device-Access"
        const val WHATSAPP_NOTIFICATIONS = "whatsapp_notifications"

        /** `{whatsapp_notifications=true}` -> `whatsapp_notifications=on`. */
        fun headerValue(access: Map<String, Boolean>): String =
            access.entries
                .sortedBy { it.key }
                .joinToString("; ") { (key, on) -> "$key=${if (on) "on" else "off"}" }
    }
}
