package uz.qarzdaftar.pro

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import org.json.JSONObject
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Stores only the V25 access-token session, encrypted with an Android Keystore AES-GCM key.
 * Passwords are never persisted. This store is separate from all V24 preferences/database data.
 */
class V25SessionStore(context: Context) {
    companion object {
        private const val PREFS = "qarzfy_v25_secure_session"
        private const val SESSION_KEY = "encrypted_session"
        private const val KEY_ALIAS = "qarzfy_v25_session_aes"
        private const val TRANSFORMATION = "AES/GCM/NoPadding"
        private const val GCM_TAG_BITS = 128
    }

    private val preferences = context.applicationContext
        .getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    @Synchronized
    fun save(session: V25AuthClient.Session) {
        val payload = JSONObject()
            .put("access_token", session.accessToken)
            .put("expires_in", session.expiresIn)
            .put("user_id", session.userId)
            .put("store_id", session.storeId)
            .put("role", session.role)
            .put("refresh_token", session.refreshToken)
            .put("refresh_expires_in", session.refreshExpiresIn)
            .put("saved_at_epoch_seconds", System.currentTimeMillis() / 1000L)
            .toString()
            .toByteArray(Charsets.UTF_8)

        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, getOrCreateKey())
        val encrypted = cipher.doFinal(payload)
        val packed = ByteArray(cipher.iv.size + encrypted.size)
        System.arraycopy(cipher.iv, 0, packed, 0, cipher.iv.size)
        System.arraycopy(encrypted, 0, packed, cipher.iv.size, encrypted.size)

        check(preferences.edit()
            .putString(SESSION_KEY, Base64.encodeToString(packed, Base64.NO_WRAP))
            .commit()) { "V25 sessiyasini saqlab bo‘lmadi." }
    }

    @Synchronized
    fun load(): V25AuthClient.Session? {
        val encoded = preferences.getString(SESSION_KEY, null) ?: return null
        return try {
            val packed = Base64.decode(encoded, Base64.NO_WRAP)
            require(packed.size > 12) { "Invalid encrypted session" }
            val iv = packed.copyOfRange(0, 12)
            val encrypted = packed.copyOfRange(12, packed.size)
            val cipher = Cipher.getInstance(TRANSFORMATION)
            cipher.init(Cipher.DECRYPT_MODE, getOrCreateKey(), GCMParameterSpec(GCM_TAG_BITS, iv))
            val json = JSONObject(String(cipher.doFinal(encrypted), Charsets.UTF_8))

            val expiresIn = json.getLong("expires_in")
            val refreshToken = json.optString("refresh_token", "")
            val refreshExpiresIn = json.optLong("refresh_expires_in", 0L)
            val savedAt = json.getLong("saved_at_epoch_seconds")
            val now = System.currentTimeMillis() / 1000L
            val accessExpired = now >= savedAt + expiresIn
            val refreshExpired = refreshToken.isNotBlank() &&
                (refreshExpiresIn <= 0L || now >= savedAt + refreshExpiresIn)
            // Keep an expired encrypted session for offline workspace recovery.
            // Authentication is refreshed by V25AuthRepository; expiry must not erase
            // the local login state or force the user back to onboarding.
            V25AuthClient.Session(
                accessToken = json.getString("access_token"),
                expiresIn = expiresIn,
                userId = json.getString("user_id"),
                storeId = json.getString("store_id"),
                role = json.getString("role"),
                refreshToken = refreshToken,
                refreshExpiresIn = refreshExpiresIn,
                savedAtEpochSeconds = savedAt
            )
        } catch (_: Exception) {
            clear()
            null
        }
    }

    @Synchronized
    fun clear() {
        preferences.edit().remove(SESSION_KEY).commit()
    }

    private fun getOrCreateKey(): SecretKey {
        val keyStore = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        val existing = keyStore.getKey(KEY_ALIAS, null) as? SecretKey
        if (existing != null) return existing

        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(
                KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setRandomizedEncryptionRequired(true)
                .build()
        )
        return generator.generateKey()
    }
}
