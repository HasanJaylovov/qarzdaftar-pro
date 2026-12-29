package uz.qarzdaftar.pro

import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

class V25SyncClient(
    private val baseUrl: String = V25AuthClient.DEFAULT_BASE_URL
) {
    fun registerDevice(token: String, deviceId: String, deviceName: String) {
        request(
            "/api/v1/sync/devices",
            token,
            JSONObject()
                .put("device_id", deviceId)
                .put("app_version", "25.0")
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
