package uz.qarzdaftar.pro

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** Stores the long-lived gateway credential encrypted by Android Keystore. */
class SmsGatewayTokenStore(context: Context) {
    private val prefs = context.applicationContext.getSharedPreferences("qarzfy_sms_gateway_secure", Context.MODE_PRIVATE)

    @Synchronized
    fun saveToken(token: String) {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key())
        val encrypted = cipher.doFinal(token.toByteArray(Charsets.UTF_8))
        val packed = cipher.iv + encrypted
        check(prefs.edit().putString("gateway_token", Base64.encodeToString(packed, Base64.NO_WRAP)).commit())
    }

    @Synchronized
    fun loadToken(): String? {
        val encoded = prefs.getString("gateway_token", null) ?: return null
        return try {
            val packed = Base64.decode(encoded, Base64.NO_WRAP)
            require(packed.size > 12)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, packed.copyOfRange(0, 12)))
            String(cipher.doFinal(packed.copyOfRange(12, packed.size)), Charsets.UTF_8)
        } catch (_: Exception) {
            clear()
            null
        }
    }

    @Synchronized
    fun clear() {
        prefs.edit().remove("gateway_token").remove("sent_job_ids").commit()
    }

    @Synchronized
    fun wasSent(jobId: String): Boolean =
        prefs.getStringSet("sent_job_ids", emptySet())?.contains(jobId) == true

    @Synchronized
    fun markSent(jobId: String) {
        val ids = (prefs.getStringSet("sent_job_ids", emptySet()) ?: emptySet()).toMutableSet()
        ids.add(jobId)
        // Keep a bounded local deduplication journal; server remains the source of truth.
        while (ids.size > 2000) ids.remove(ids.first())
        prefs.edit().putStringSet("sent_job_ids", ids).commit()
    }

    private fun key(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey("qarzfy_sms_gateway_aes", null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(
                "qarzfy_sms_gateway_aes",
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            ).setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setRandomizedEncryptionRequired(true)
                .build()
        )
        return generator.generateKey()
    }
}
