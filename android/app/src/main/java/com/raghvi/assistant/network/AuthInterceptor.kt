package com.raghvi.assistant.network

import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import okhttp3.Interceptor
import okhttp3.Response
import retrofit2.HttpException

/** What to do once we hold the refresh lock after a 401. */
internal enum class RefreshAction {
    /** Another request already refreshed while we waited — reuse the new token, don't refresh. */
    REUSE_CURRENT,

    /** We are the first to react to this 401 — perform the network refresh. */
    REFRESH,
}

/**
 * Single-flight coordinator for token refresh.
 *
 * The backend ROTATES refresh tokens (`/auth/refresh` revokes the one it was given), so if
 * several requests 401 at once and each refreshes with the same stored refresh token, only
 * the first succeeds — the rest present an already-revoked token, fail, and would wipe the
 * freshly-saved session. We prevent that by serializing refreshes with a mutex and letting
 * every request that wakes up after the winner simply reuse the new access token.
 */
/** How a refresh attempt ended. */
internal sealed interface RefreshOutcome {
    data class Refreshed(val accessToken: String) : RefreshOutcome

    /** The server refused the refresh token: the session is really over. */
    data object Rejected : RefreshOutcome

    /** We couldn't get an answer (offline, timeout, server waking up or failing). */
    data object Unavailable : RefreshOutcome
}

internal object RefreshCoordinator {
    /**
     * Only the server saying no ends a session. A network error, a 5xx, or a page that
     * isn't our JSON (a proxy's "service waking up") must not sign the user out: the
     * tokens are kept and the next request tries again.
     */
    fun classifyFailure(error: Throwable): RefreshOutcome =
        if (error is HttpException && error.code() in setOf(400, 401, 403)) {
            RefreshOutcome.Rejected
        } else {
            RefreshOutcome.Unavailable
        }

    /**
     * @param attachedToken the access token this request sent (and got a 401 for)
     * @param currentToken  the access token stored right now, after acquiring the lock
     */
    fun decide(attachedToken: String?, currentToken: String?): RefreshAction {
        val rotated = !currentToken.isNullOrBlank() && currentToken != attachedToken
        return if (rotated) RefreshAction.REUSE_CURRENT else RefreshAction.REFRESH
    }
}

class AuthInterceptor(
    private val tokenStore: AuthTokenStore,
    /** POST /auth/refresh, on a client without this interceptor. */
    private val refresh: suspend (RefreshRequest) -> AuthTokens,
    private val onAuthenticationRequired: () -> Unit = {},
    private val logFailure: (String, Throwable) -> Unit = { message, error ->
        android.util.Log.w("AuthInterceptor", message, error)
    }
) : Interceptor {

    // Serializes refreshes across concurrent requests so the rotating refresh token is used
    // exactly once per rotation (see RefreshCoordinator).
    private val refreshMutex = Mutex()

    // Unauthenticated endpoints: never attach a token and never run the refresh /
    // session-expired logic on their responses. Otherwise a leftover (stale) token
    // could be attached to login, and a legitimate 401 (wrong password) would be
    // mistaken for an expired session — triggering a refresh into the old account,
    // clearing tokens, or firing "session expired" instead of a clean error.
    private val publicPaths = setOf(
        "/auth/login",
        "/auth/register",
        "/auth/signup",
        "/auth/refresh",
        "/auth/forgot-password",
        "/auth/reset-password",
    )

    override fun intercept(chain: Interceptor.Chain): Response {
        val originalRequest = chain.request()
        if (originalRequest.url.encodedPath in publicPaths) {
            return chain.proceed(originalRequest)
        }
        val accessToken = tokenStore.getAccessToken()
        val authenticatedRequest = if (accessToken.isNullOrBlank()) {
            originalRequest
        } else {
            originalRequest.newBuilder()
                .header("Authorization", "Bearer $accessToken")
                .build()
        }

        val response = chain.proceed(authenticatedRequest)
        // With no refresh token there is nothing to try. A missing access token alone (say,
        // after an interrupted save) is still worth one refresh.
        if (response.code != 401 || tokenStore.getRefreshToken().isNullOrBlank()) {
            return response
        }

        val newAccessToken = when (val outcome = obtainFreshAccessToken(attachedToken = accessToken)) {
            is RefreshOutcome.Refreshed -> outcome.accessToken
            RefreshOutcome.Rejected -> {
                tokenStore.clearTokens()
                onAuthenticationRequired()
                return response
            }
            // Keep the session; this request fails and the next one tries again.
            RefreshOutcome.Unavailable -> return response
        }

        response.close()
        val retryRequest = originalRequest.newBuilder()
            .header("Authorization", "Bearer $newAccessToken")
            .build()
        return chain.proceed(retryRequest)
    }

    /**
     * Returns a usable access token after a 401, or null if the session cannot be refreshed.
     *
     * Only one request at a time runs the actual network refresh; any request that arrives
     * after the token was already rotated reuses the new token instead of refreshing again
     * (which, with rotation, would fail and wipe the session).
     */
    private fun obtainFreshAccessToken(attachedToken: String?): RefreshOutcome = runBlocking {
        refreshMutex.withLock {
            val current = tokenStore.getAccessToken()
            when (RefreshCoordinator.decide(attachedToken = attachedToken, currentToken = current)) {
                RefreshAction.REUSE_CURRENT -> RefreshOutcome.Refreshed(current!!)
                RefreshAction.REFRESH -> refreshTokens()
            }
        }
    }

    private suspend fun refreshTokens(): RefreshOutcome {
        val refreshToken = tokenStore.getRefreshToken() ?: return RefreshOutcome.Rejected
        return try {
            val tokens = refresh(RefreshRequest(refreshToken))
            tokenStore.saveTokens(tokens.access_token, tokens.refresh_token)
            RefreshOutcome.Refreshed(tokens.access_token)
        } catch (e: Exception) {
            val outcome = RefreshCoordinator.classifyFailure(e)
            logFailure("Token refresh failed ($outcome)", e)
            outcome
        }
    }
}
