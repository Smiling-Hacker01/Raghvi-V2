package com.raghvi.assistant.network

import kotlinx.coroutines.runBlocking
import okhttp3.Interceptor
import okhttp3.Response

class AuthInterceptor(
    private val tokenStore: AuthTokenStore,
    private val refreshApi: Lazy<RaghviApiService>,
    private val onAuthenticationRequired: () -> Unit = {}
) : Interceptor {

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
        if (response.code != 401 || accessToken.isNullOrBlank()) {
            return response
        }

        val refreshedTokens = refreshTokens()
        if (refreshedTokens == null) {
            tokenStore.clearTokens()
            onAuthenticationRequired()
            return response
        }

        response.close()
        val retryRequest = originalRequest.newBuilder()
            .header("Authorization", "Bearer ${refreshedTokens.access_token}")
            .build()
        return chain.proceed(retryRequest)
    }

    private fun refreshTokens(): AuthTokens? {
        val refreshToken = tokenStore.getRefreshToken() ?: return null
        return runBlocking {
            try {
                val tokens = refreshApi.value.refresh(RefreshRequest(refreshToken))
                tokenStore.saveTokens(tokens.access_token, tokens.refresh_token)
                tokens
            } catch (_: Exception) {
                null
            }
        }
    }
}
