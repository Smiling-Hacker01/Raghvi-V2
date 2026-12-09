package com.raghvi.assistant.network

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey

class TokenManager(context: Context) : AuthTokenStore {
    private val appContext = context.applicationContext

    private val preferences: SharedPreferences = createEncryptedPreferences()

    private fun buildEncryptedPreferences(): SharedPreferences {
        val masterKey = MasterKey.Builder(appContext)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build()
        return EncryptedSharedPreferences.create(
            appContext,
            PREFERENCES_NAME,
            masterKey,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
        )
    }

    /**
     * Builds the encrypted token store, recovering if it can't be decrypted.
     *
     * After a reinstall or a cloud backup restore, the stored file may have been
     * encrypted with a Keystore master key that no longer exists, so the first read
     * throws AEADBadTagException. We clear the corrupt file (and, if needed, the stale
     * master key) and start fresh — the only user-visible effect is signing in again.
     */
    private fun createEncryptedPreferences(): SharedPreferences {
        return try {
            buildEncryptedPreferences()
        } catch (_: Exception) {
            appContext.deleteSharedPreferences(PREFERENCES_NAME)
            try {
                buildEncryptedPreferences()
            } catch (_: Exception) {
                runCatching {
                    val keyStore = java.security.KeyStore.getInstance("AndroidKeyStore")
                    keyStore.load(null)
                    keyStore.deleteEntry("_androidx_security_master_key_")
                }
                appContext.deleteSharedPreferences(PREFERENCES_NAME)
                buildEncryptedPreferences()
            }
        }
    }

    override fun saveTokens(accessToken: String, refreshToken: String) {
        preferences.edit()
            .putString(KEY_ACCESS_TOKEN, accessToken)
            .putString(KEY_REFRESH_TOKEN, refreshToken)
            .apply()
    }

    override fun getAccessToken(): String? = preferences.getString(KEY_ACCESS_TOKEN, null)

    override fun getRefreshToken(): String? = preferences.getString(KEY_REFRESH_TOKEN, null)

    fun hasRefreshToken(): Boolean = !getRefreshToken().isNullOrBlank()

    override fun clearTokens() {
        preferences.edit()
            .remove(KEY_ACCESS_TOKEN)
            .remove(KEY_REFRESH_TOKEN)
            .remove(KEY_LAST_BIOMETRIC_AUTH_AT)
            .apply()
    }

    fun markBiometricAuthenticated(nowMillis: Long = System.currentTimeMillis()) {
        preferences.edit().putLong(KEY_LAST_BIOMETRIC_AUTH_AT, nowMillis).apply()
    }

    fun getLastBiometricAuthAt(): Long? {
        if (!preferences.contains(KEY_LAST_BIOMETRIC_AUTH_AT)) return null
        return preferences.getLong(KEY_LAST_BIOMETRIC_AUTH_AT, 0L)
    }

    companion object {
        private const val PREFERENCES_NAME = "raghvi_auth_tokens"
        private const val KEY_ACCESS_TOKEN = "access_token"
        private const val KEY_REFRESH_TOKEN = "refresh_token"
        private const val KEY_LAST_BIOMETRIC_AUTH_AT = "last_biometric_auth_at"
    }
}
