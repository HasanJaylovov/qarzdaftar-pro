package uz.qarzdaftar.pro

import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * Coroutine-safe facade for V25 authentication.
 * All blocking HTTP and Keystore operations run off the Android main thread.
 */
class V25AuthRepository(context: Context) {
    private val client = V25AuthClient()
    private val sessions = V25SessionStore(context.applicationContext)

    suspend fun register(
        phone: String,
        fullName: String,
        storeName: String,
        password: String
    ): V25AuthClient.Session = withContext(Dispatchers.IO) {
        client.register(phone, fullName, storeName, password).also(sessions::save)
    }

    suspend fun login(
        phone: String,
        password: String,
        storeId: String? = null
    ): V25AuthClient.LoginResult = withContext(Dispatchers.IO) {
        client.login(phone, password, storeId).also { result ->
            if (result is V25AuthClient.LoginResult.Authenticated) {
                sessions.save(result.session)
            }
        }
    }

    suspend fun currentSession(): V25AuthClient.Session? =
        withContext(Dispatchers.IO) { sessions.load() }

    suspend fun signOut() = withContext(Dispatchers.IO) {
        sessions.clear()
    }
}
