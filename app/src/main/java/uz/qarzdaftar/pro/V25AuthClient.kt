package uz.qarzdaftar.pro

import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL

/**
 * Isolated QarzFy V25 authentication client.
 *
 * The API host is selected at build time. The default remains staging until a production
 * API URL is supplied with -PQARZFY_API_BASE_URL=https://... . This client does not modify V24 data.
 */
class V25AuthClient(
    private val baseUrl: String = DEFAULT_BASE_URL,
    private val connectTimeoutMs: Int = 12_000,
    private val readTimeoutMs: Int = 15_000
) {
    companion object {
        val DEFAULT_BASE_URL: String = BuildConfig.API_BASE_URL
    }

    data class Session(
        val accessToken: String,
        val expiresIn: Long,
        val userId: String,
        val storeId: String,
        val role: String,
        val refreshToken: String,
        val refreshExpiresIn: Long,
        val savedAtEpochSeconds: Long = System.currentTimeMillis() / 1000L
    )

    data class StoreChoice(
        val storeId: String,
        val storeName: String,
        val role: String
    )

    sealed class LoginResult {
        data class Authenticated(val session: Session) : LoginResult()
        data class SelectStore(val stores: List<StoreChoice>) : LoginResult()
    }

    fun register(phone: String, fullName: String, storeName: String, password: String): Session {
        require(phone.trim().length in 7..24) { "Telefon raqamini tekshiring." }
        require(fullName.trim().length in 2..160) { "Ism-familiya kamida 2 belgidan iborat bo‘lsin." }
        require(storeName.trim().length in 2..160) { "Do‘kon nomi kamida 2 belgidan iborat bo‘lsin." }
        require(password.length in 10..128) { "Parol 10–128 belgidan iborat bo‘lishi kerak." }

        val body = JSONObject()
            .put("phone", phone.trim())
            .put("full_name", fullName.trim())
            .put("store_name", storeName.trim())
            .put("password", password)

        return parseSession(request("/api/v1/auth/register", body, expectedCode = 201))
    }

    fun pairByCode(code: String, deviceId: String, deviceName: String): Session {
        require(code.trim().length in 8..16) { "Ulash kodini tekshiring." }
        require(deviceId.isNotBlank()) { "Qurilma identifikatori topilmadi." }
        val body = JSONObject()
            .put("code", code.trim().uppercase())
            .put("device_id", deviceId)
            .put("app_version", BuildConfig.VERSION_NAME)
            .put("device_name", deviceName.take(120))
        return parseSession(request("/api/v1/sync/devices/redeem", body))
    }

    fun refresh(refreshToken: String): Session {
        require(refreshToken.isNotBlank()) { "Refresh token is missing." }
        return parseSession(request("/api/v1/auth/refresh", JSONObject().put("refresh_token", refreshToken)))
    }

    fun login(phone: String, password: String, storeId: String? = null): LoginResult {
        require(phone.trim().length in 7..24) { "Telefon raqamini tekshiring." }
        require(password.isNotEmpty()) { "Parolni kiriting." }

        val body = JSONObject()
            .put("phone", phone.trim())
            .put("password", password)
        if (!storeId.isNullOrBlank()) body.put("store_id", storeId)

        val response = request("/api/v1/auth/login", body)
        return if (response.trimStart().startsWith("[")) {
            val array = JSONArray(response)
            val stores = (0 until array.length()).map { index ->
                val item = array.getJSONObject(index)
                StoreChoice(
                    storeId = item.getString("store_id"),
                    storeName = item.getString("store_name"),
                    role = item.getString("role")
                )
            }
            LoginResult.SelectStore(stores)
        } else {
            LoginResult.Authenticated(parseSession(response))
        }
    }

    private fun parseSession(json: String): Session {
        val obj = JSONObject(json)
        return Session(
            accessToken = obj.getString("access_token"),
            expiresIn = obj.getLong("expires_in"),
            userId = obj.getString("user_id"),
            storeId = obj.getString("store_id"),
            role = obj.getString("role"),
            refreshToken = obj.optString("refresh_token", ""),
            refreshExpiresIn = obj.optLong("refresh_expires_in", 0L),
            savedAtEpochSeconds = System.currentTimeMillis() / 1000L
        )
    }

    private fun request(path: String, body: JSONObject, expectedCode: Int = 200): String {
        val connection = (URL(baseUrl.trimEnd('/') + path).openConnection() as HttpURLConnection)
        try {
            connection.requestMethod = "POST"
            connection.connectTimeout = connectTimeoutMs
            connection.readTimeout = readTimeoutMs
            connection.doOutput = true
            connection.setRequestProperty("Accept", "application/json")
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            connection.outputStream.use { output ->
                output.write(body.toString().toByteArray(Charsets.UTF_8))
            }

            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val response = stream?.bufferedReader(Charsets.UTF_8)?.use(BufferedReader::readText).orEmpty()

            if (code != expectedCode) {
                val message = try {
                    JSONObject(response).optString("detail").ifBlank { "Server xatosi: HTTP $code" }
                } catch (_: Exception) {
                    "Server xatosi: HTTP $code"
                }
                throw V25ApiException(code, message)
            }
            return response
        } finally {
            connection.disconnect()
        }
    }

    class V25ApiException(val statusCode: Int, message: String) : Exception(message)
}
