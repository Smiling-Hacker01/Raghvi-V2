package com.raghvi.assistant.network

import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Before
import org.junit.Test

class DeviceAccessInterceptorTest {

    private lateinit var server: MockWebServer

    @Before
    fun setUp() {
        server = MockWebServer().apply { start() }
    }

    @After
    fun tearDown() {
        server.shutdown()
    }

    private fun send(access: () -> Map<String, Boolean>): String? {
        server.enqueue(MockResponse().setResponseCode(200))
        val client = OkHttpClient.Builder().addInterceptor(DeviceAccessInterceptor(access)).build()
        client.newCall(Request.Builder().url(server.url("/chat")).build()).execute().close()
        return server.takeRequest().getHeader(DeviceAccessInterceptor.HEADER)
    }

    @Test
    fun `whatsapp access on is reported`() {
        assertEquals(
            "whatsapp_notifications=on",
            send { mapOf(DeviceAccessInterceptor.WHATSAPP_NOTIFICATIONS to true) }
        )
    }

    @Test
    fun `whatsapp access off is reported, not left out`() {
        assertEquals(
            "whatsapp_notifications=off",
            send { mapOf(DeviceAccessInterceptor.WHATSAPP_NOTIFICATIONS to false) }
        )
    }

    @Test
    fun `access is read fresh for every request`() {
        var on = false
        val access = { mapOf(DeviceAccessInterceptor.WHATSAPP_NOTIFICATIONS to on) }
        assertEquals("whatsapp_notifications=off", send(access))
        on = true
        assertEquals("whatsapp_notifications=on", send(access))
    }

    @Test
    fun `no header when nothing is known`() {
        assertNull(send { emptyMap() })
    }

    @Test
    fun `several features are listed in a stable order`() {
        assertEquals(
            "a=on; whatsapp_notifications=off",
            DeviceAccessInterceptor.headerValue(mapOf("whatsapp_notifications" to false, "a" to true))
        )
    }
}
