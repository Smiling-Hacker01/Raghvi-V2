package com.raghvi.assistant.network

import android.content.Context
import androidx.core.app.NotificationManagerCompat
import com.raghvi.assistant.BuildConfig
import java.util.concurrent.TimeUnit
import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory

object ApiClient {
    private val json = Json {
        ignoreUnknownKeys = true
        coerceInputValues = true
        isLenient = true
    }

    // Generous timeouts: the backend can be slow on a cold start, and chat
    // responses wait on an LLM. The default 10s read timeout cut every request
    // off before it could complete.
    private fun OkHttpClient.Builder.withTimeouts(): OkHttpClient.Builder = this
        .connectTimeout(30, TimeUnit.SECONDS)
        .readTimeout(90, TimeUnit.SECONDS)
        .writeTimeout(30, TimeUnit.SECONDS)
        .callTimeout(120, TimeUnit.SECONDS)

    private lateinit var tokenManager: TokenManager

    @Volatile
    private var appContext: Context? = null

    /** Set by the screen that can show the login page; called when the session is over. */
    @Volatile
    var onAuthenticationRequired: (() -> Unit)? = null

    /**
     * Safe to call more than once. It never touches [onAuthenticationRequired]: it used to
     * reset it to null, so a session that ended later left the user on a screen where
     * every request failed with 401 and nothing sent them to sign in again.
     */
    @Synchronized
    fun initialize(context: Context) {
        if (!::tokenManager.isInitialized) {
            tokenManager = TokenManager(context.applicationContext)
        }
        appContext = context.applicationContext
    }

    fun tokens(): TokenManager {
        check(::tokenManager.isInitialized) { "ApiClient.initialize must be called first." }
        return tokenManager
    }

    private val refreshClient: OkHttpClient by lazy {
        OkHttpClient.Builder().withTimeouts().build()
    }

    private val refreshRetrofit: Retrofit by lazy {
        Retrofit.Builder()
            .baseUrl(BuildConfig.BASE_URL)
            .client(refreshClient)
            .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
            .build()
    }

    private val refreshApi: RaghviApiService by lazy {
        refreshRetrofit.create(RaghviApiService::class.java)
    }

    /** What this phone lets Raghvi use right now, read fresh for every request. */
    private fun deviceAccess(): Map<String, Boolean> {
        val context = appContext ?: return emptyMap()
        val whatsApp = NotificationManagerCompat.getEnabledListenerPackages(context)
            .contains(context.packageName)
        return mapOf(DeviceAccessInterceptor.WHATSAPP_NOTIFICATIONS to whatsApp)
    }

    private val authenticatedClient: OkHttpClient by lazy {
        OkHttpClient.Builder()
            .withTimeouts()
            .addInterceptor(DeviceAccessInterceptor(::deviceAccess))
            .addInterceptor(
                AuthInterceptor(
                    tokenStore = tokens(),
                    refresh = { request -> refreshApi.refresh(request) },
                    onAuthenticationRequired = {
                        onAuthenticationRequired?.invoke()
                    }
                )
            )
            .build()
    }

    private val retrofit: Retrofit by lazy {
        Retrofit.Builder()
            .baseUrl(BuildConfig.BASE_URL)
            .client(authenticatedClient)
            .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))
            .build()
    }

    val healthApi: RaghviApiService by lazy { retrofit.create(RaghviApiService::class.java) }
    val authApi: RaghviApiService by lazy { retrofit.create(RaghviApiService::class.java) }

    /**
     * The authenticated OkHttp client (with token refresh), exposed for raw
     * streaming calls such as the live-voice SSE endpoint, which Retrofit's
     * suspend functions cannot model.
     */
    val streamingClient: OkHttpClient get() = authenticatedClient

    /** Base URL for building raw streaming requests. */
    fun baseUrl(): String = BuildConfig.BASE_URL
}
