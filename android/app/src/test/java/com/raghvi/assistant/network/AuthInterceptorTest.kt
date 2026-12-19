package com.raghvi.assistant.network

import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.ResponseBody.Companion.toResponseBody
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import retrofit2.HttpException
import retrofit2.Response
import java.io.IOException

/**
 * The APK used to sign people out whenever a token refresh hit a network error or a
 * server waking up, while Postman (fresh login each time) never saw a problem. Only the
 * server refusing the refresh token may end a session.
 */
class AuthInterceptorTest {

    private class MemoryStore(var access: String?, var refresh: String?) : AuthTokenStore {
        override fun saveTokens(accessToken: String, refreshToken: String) {
            access = accessToken
            refresh = refreshToken
        }

        override fun getAccessToken() = access
        override fun getRefreshToken() = refresh
        override fun clearTokens() {
            access = null
            refresh = null
        }
    }

    private lateinit var server: MockWebServer
    private var signInShown = 0

    @Before
    fun setUp() {
        server = MockWebServer().apply { start() }
        signInShown = 0
    }

    @After
    fun tearDown() = server.shutdown()

    private fun client(store: AuthTokenStore, refresh: suspend (RefreshRequest) -> AuthTokens) =
        OkHttpClient.Builder()
            .addInterceptor(
                AuthInterceptor(store, refresh, { signInShown++ }, logFailure = { _, _ -> })
            )
            .build()

    private fun get(client: OkHttpClient, path: String = "/chat/history") =
        client.newCall(Request.Builder().url(server.url(path)).build()).execute()

    private fun httpError(code: Int) =
        HttpException(Response.error<Any>(code, "{}".toResponseBody(null)))

    @Test
    fun `expired access token is refreshed and the request retried`() {
        val store = MemoryStore("old", "r1")
        server.enqueue(MockResponse().setResponseCode(401))
        server.enqueue(MockResponse().setResponseCode(200))

        val response = get(client(store) { AuthTokens("new", "r2") })

        assertEquals(200, response.code)
        assertEquals("Bearer old", server.takeRequest().getHeader("Authorization"))
        assertEquals("Bearer new", server.takeRequest().getHeader("Authorization"))
        assertEquals("r2", store.refresh)
        assertEquals(0, signInShown)
    }

    @Test
    fun `refresh refused by the server ends the session`() {
        val store = MemoryStore("old", "r1")
        server.enqueue(MockResponse().setResponseCode(401))

        val response = get(client(store) { throw httpError(401) })

        assertEquals(401, response.code)
        assertNull(store.refresh)
        assertEquals(1, signInShown)
    }

    @Test
    fun `network error during refresh keeps the session`() {
        val store = MemoryStore("old", "r1")
        server.enqueue(MockResponse().setResponseCode(401))

        val response = get(client(store) { throw IOException("timeout") })

        assertEquals(401, response.code)
        assertEquals("r1", store.refresh)
        assertEquals(0, signInShown)
    }

    @Test
    fun `server error or waking-up page during refresh keeps the session`() {
        for (code in listOf(500, 502, 503, 429)) {
            val store = MemoryStore("old", "r1")
            server.enqueue(MockResponse().setResponseCode(401))
            get(client(store) { throw httpError(code) })
            assertEquals("HTTP $code", "r1", store.refresh)
        }
        val store = MemoryStore("old", "r1")
        server.enqueue(MockResponse().setResponseCode(401))
        get(client(store) { throw kotlinx.serialization.SerializationException("<html>") })
        assertEquals("r1", store.refresh)
        assertEquals(0, signInShown)
    }

    @Test
    fun `missing access token with a refresh token still refreshes`() {
        val store = MemoryStore(null, "r1")
        server.enqueue(MockResponse().setResponseCode(401))
        server.enqueue(MockResponse().setResponseCode(200))

        val response = get(client(store) { AuthTokens("new", "r2") })

        assertEquals(200, response.code)
        assertNull(server.takeRequest().getHeader("Authorization"))
        assertEquals("Bearer new", server.takeRequest().getHeader("Authorization"))
    }

    @Test
    fun `login never carries a stale token or triggers a refresh`() {
        val store = MemoryStore("stale", "r1")
        server.enqueue(MockResponse().setResponseCode(401))
        var refreshed = false

        val response = get(client(store) { refreshed = true; AuthTokens("x", "y") }, "/auth/login")

        assertEquals(401, response.code)
        assertNull(server.takeRequest().getHeader("Authorization"))
        assertFalse(refreshed)
        assertTrue(store.refresh == "r1")
    }

    @Test
    fun `only 400, 401 and 403 count as a refused refresh`() {
        assertEquals(RefreshOutcome.Rejected, RefreshCoordinator.classifyFailure(httpError(401)))
        assertEquals(RefreshOutcome.Rejected, RefreshCoordinator.classifyFailure(httpError(403)))
        assertEquals(RefreshOutcome.Unavailable, RefreshCoordinator.classifyFailure(httpError(500)))
        assertEquals(RefreshOutcome.Unavailable, RefreshCoordinator.classifyFailure(IOException()))
    }
}
