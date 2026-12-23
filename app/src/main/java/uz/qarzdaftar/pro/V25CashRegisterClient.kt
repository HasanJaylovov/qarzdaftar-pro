package uz.qarzdaftar.pro

import org.json.JSONObject
import java.io.BufferedReader
import java.net.HttpURLConnection
import java.net.URL

data class V25CashRegister(
    val id: String,
    val name: String,
    val code: String?,
    val isDefault: Boolean,
    val isActive: Boolean
)

class V25CashRegisterClient(
    private val baseUrl: String = V25AuthClient.STAGING_BASE_URL
) {
    fun list(token: String): List<V25CashRegister> {
        val raw = request("/api/v1/cash-registers", token, "GET")
        val array = org.json.JSONArray(raw)
        return (0 until array.length()).map { i ->
            val item = array.getJSONObject(i)
            V25CashRegister(
                id = item.getString("id"),
                name = item.getString("name"),
                code = item.optString("code").takeIf { it.isNotBlank() && it != "null" },
                isDefault = item.optBoolean("is_default"),
                isActive = item.optBoolean("is_active")
            )
        }
    }

    fun create(token: String, name: String): V25CashRegister {
        val body = JSONObject().put("name", name.trim())
        val item = JSONObject(request("/api/v1/cash-registers", token, "POST", body))
        return V25CashRegister(
            id = item.getString("id"),
            name = item.getString("name"),
            code = item.optString("code").takeIf { it.isNotBlank() && it != "null" },
            isDefault = item.optBoolean("is_default"),
            isActive = item.optBoolean("is_active")
        )
    }

    fun setActive(token: String, registerId: String, active: Boolean): V25CashRegister {
        val body = JSONObject().put("is_active", active)
        val item = JSONObject(request("/api/v1/cash-registers/$registerId", token, "PATCH", body))
        return V25CashRegister(
            id = item.getString("id"),
            name = item.getString("name"),
            code = item.optString("code").takeIf { it.isNotBlank() && it != "null" },
            isDefault = item.optBoolean("is_default"),
            isActive = item.optBoolean("is_active")
        )
    }

    private fun request(path: String, token: String, method: String, body: JSONObject? = null): String {
        val connection = (URL(baseUrl.trimEnd('/') + path).openConnection() as HttpURLConnection)
        try {
            connection.requestMethod = method
            connection.connectTimeout = 12_000
            connection.readTimeout = 15_000
            connection.setRequestProperty("Accept", "application/json")
            connection.setRequestProperty("Authorization", "Bearer $token")
            if (body != null) {
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                connection.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            }
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val response = stream?.bufferedReader(Charsets.UTF_8)?.use(BufferedReader::readText).orEmpty()
            if (code !in 200..299) {
                val message = try { JSONObject(response).optString("detail") } catch (_: Exception) { "" }
                throw V25AuthClient.V25ApiException(code, message.ifBlank { "Server xatosi: HTTP $code" })
            }
            return response
        } finally {
            connection.disconnect()
        }
    }
}
