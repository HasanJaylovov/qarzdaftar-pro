package uz.qarzdaftar.pro

import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder

class V25SyncClient(
    private val baseUrl: String = V25AuthClient.DEFAULT_BASE_URL
) {
    data class PullPage(
        val changes: JSONArray,
        val nextCursor: String,
        val hasMore: Boolean
    )

    fun registerDevice(token: String, deviceId: String, deviceName: String) {
        request(
            "/api/v1/sync/devices",
            token,
            JSONObject()
                .put("device_id", deviceId)
                .put("app_version", "25.0-unified")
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

    fun pull(token: String, deviceId: String, cursor: String, limit: Int = 100): PullPage {
        val encodedCursor = URLEncoder.encode(cursor, "UTF-8")
        val url = URL(
            baseUrl.trimEnd('/') +
                "/api/v1/sync/pull?device_id=$deviceId&cursor=$encodedCursor&limit=${limit.coerceIn(1, 500)}"
        )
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
                throw V25AuthClient.V25ApiException(code, detail.ifBlank { "Sync pull server error: HTTP $code" })
            }
            val json = JSONObject(response)
            return PullPage(
                changes = json.optJSONArray("changes") ?: JSONArray(),
                nextCursor = json.optString("next_cursor", cursor),
                hasMore = json.optBoolean("has_more", false)
            )
        } finally {
            connection.disconnect()
        }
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
