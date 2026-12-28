package uz.qarzdaftar.pro

import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

class V25SyncClient(
    private val baseUrl: String = V25AuthClient.DEFAULT_BASE_URL
) {
    companion object {
        fun getOrCreateDeviceId(context: android.content.Context, session: V25AuthClient.Session): String {
            val preferences = context.getSharedPreferences("qarzfy_v25_sync_device", android.content.Context.MODE_PRIVATE)
            val key = "device_id_${session.storeId}_${session.userId}"
            return preferences.getString(key, null) ?: java.util.UUID.randomUUID().toString().also {
                preferences.edit().putString(key, it).apply()
            }
        }
    }

    fun createPairingCode(token: String): JSONObject =
        JSONObject(request("/api/v1/sync/devices/pairing-code", token, JSONObject()))

    fun pairDevice(token: String, deviceId: String, deviceName: String, code: String): JSONObject =
        JSONObject(request(
            "/api/v1/sync/devices/pair", token,
            JSONObject().put("code", code.trim().uppercase())
                .put("device_id", deviceId).put("app_version", BuildConfig.VERSION_NAME).put("device_name", deviceName)
        ))

    fun listDevices(token: String): JSONArray =
        JSONArray(requestGet("/api/v1/sync/devices", token))

    fun revokeDevice(token: String, deviceId: String) {
        request("/api/v1/sync/devices/$deviceId/revoke", token, JSONObject())
    }
    fun registerDevice(token: String, deviceId: String, deviceName: String) {
        request(
            "/api/v1/sync/devices",
            token,
            JSONObject()
                .put("device_id", deviceId)
                .put("app_version", BuildConfig.VERSION_NAME)
                .put("device_name", deviceName)
        )
    }

    fun push(token: String, deviceId: String, operations: List<SyncOutboxOperation>): JSONArray {
        val batch = JSONArray()
        operations.forEach { operation ->
            batch.put(
                JSONObject()
                    .put("operation_id", operation.operationId)
                    .put("entity_type", operation.entityType)
                    .put("local_id", operation.localId)
                    .put("action", operation.action)
                    .put("expected_version", operation.expectedVersion)
                    .put("payload", JSONObject(operation.payloadJson))
            )
        }
        val response = request(
            "/api/v1/sync/push",
            token,
            JSONObject().put("device_id", deviceId).put("operations", batch)
        )
        return JSONObject(response).optJSONArray("results") ?: JSONArray()
    }

    fun pull(token: String, deviceId: String, cursor: String): JSONObject {
        val encodedCursor = URLEncoder.encode(cursor, "UTF-8")
        val url = URL(baseUrl.trimEnd('/') + "/api/v1/sync/pull?device_id=" + deviceId +
            "&cursor=" + encodedCursor + "&limit=200&entity_type=client&entity_type=product&entity_type=transaction&entity_type=cash_entry&entity_type=employee")
        val connection = url.openConnection() as HttpURLConnection
        try {
            connection.requestMethod = "GET"
            connection.connectTimeout = 12_000
            connection.readTimeout = 20_000
            connection.setRequestProperty("Authorization", "Bearer $token")
            connection.setRequestProperty("Accept", "application/json")
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val response = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            if (code !in 200..299) {
                val detail = try { JSONObject(response).optString("detail") } catch (_: Exception) { "" }
                throw V25AuthClient.V25ApiException(code, detail.ifBlank { "Sync pull error: HTTP $code" })
            }
            return JSONObject(response)
        } finally {
            connection.disconnect()
        }
    }

    private fun requestGet(path: String, token: String): String {
        val connection = URL(baseUrl.trimEnd('/') + path).openConnection() as HttpURLConnection
        try {
            connection.requestMethod = "GET"
            connection.connectTimeout = 12_000
            connection.readTimeout = 20_000
            connection.setRequestProperty("Authorization", "Bearer $token")
            connection.setRequestProperty("Accept", "application/json")
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val response = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            if (code !in 200..299) {
                val detail = try { JSONObject(response).optString("detail") } catch (_: Exception) { "" }
                throw V25AuthClient.V25ApiException(code, detail.ifBlank { "Sync server error: HTTP $code" })
            }
            return response
        } finally { connection.disconnect() }
    }

    private fun request(path: String, token: String, body: JSONObject): String {
        val connection = URL(baseUrl.trimEnd('/') + path).openConnection() as HttpURLConnection
        try {
            connection.requestMethod = "POST"
            connection.connectTimeout = 12_000
            connection.readTimeout = 20_000
            connection.doOutput = true
            connection.setRequestProperty("Authorization", "Bearer $token")
            connection.setRequestProperty("Accept", "application/json")
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            connection.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val response = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            if (code !in 200..299) {
                val detail = try { JSONObject(response).optString("detail") } catch (_: Exception) { "" }
                throw V25AuthClient.V25ApiException(code, detail.ifBlank { "Sync server error: HTTP $code" })
            }
            return response
        } finally {
            connection.disconnect()
        }
    }
}
