package uz.qarzdaftar.pro

import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * Coroutine-safe facade for V25 authentication.
 * All blocking HTTP and Keystore operations run off the Android main thread.
 */
class V25AuthRepository(private val context: Context) {
    private val client = V25AuthClient()
    private val sessions = V25SessionStore(context.applicationContext)

    suspend fun register(
        phone: String,
        fullName: String,
        storeName: String,
        password: String
    ): V25AuthClient.Session = withContext(Dispatchers.IO) {
        client.register(phone, fullName, storeName, password).also { sessions.save(it); V25SyncScheduler.start(context.applicationContext) }
    }

    suspend fun login(
        phone: String,
        password: String,
        storeId: String? = null
    ): V25AuthClient.LoginResult = withContext(Dispatchers.IO) {
        client.login(phone, password, storeId).also { result ->
            if (result is V25AuthClient.LoginResult.Authenticated) {
                sessions.save(result.session)
                V25SyncScheduler.start(context.applicationContext)
            }
        }
    }

    suspend fun currentSession(): V25AuthClient.Session? = withContext(Dispatchers.IO) {
        val current = sessions.load() ?: return@withContext null
        val now = System.currentTimeMillis() / 1000L
        if (now < current.savedAtEpochSeconds + current.expiresIn - 60L) return@withContext current
        if (current.refreshToken.isBlank()) {
            android.util.Log.w("QarzFyAuth", "Access token expired and no refresh token is stored; preserving offline session")
            return@withContext null
        }
        try {
            client.refresh(current.refreshToken).also(sessions::save)
        } catch (error: V25AuthClient.V25ApiException) {
            if (error.statusCode == 401 || error.statusCode == 403) {
                // Keep the encrypted local session. A rejected refresh token must not
                // silently sign the user out or erase the offline workspace. Sync is
                // paused until the user authenticates again; login replaces this session.
                android.util.Log.e("QarzFyAuth", "Refresh rejected (HTTP ${error.statusCode}); encrypted session retained")
                null
            } else throw error
        }
    }

    suspend fun signOut() = withContext(Dispatchers.IO) {
        val current = sessions.load()
        if (current != null) {
            context.applicationContext.getSharedPreferences("qarzfy_v25_sync_device", Context.MODE_PRIVATE)
                .edit().remove("paired_device_id_${current.storeId}_${current.userId}").apply()
        }
        sessions.clear()
        V25SyncScheduler.stop(context.applicationContext)
    }
}
