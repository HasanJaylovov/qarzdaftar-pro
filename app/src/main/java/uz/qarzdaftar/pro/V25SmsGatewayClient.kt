package uz.qarzdaftar.pro

import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.net.HttpURLConnection
import java.net.URL

data class OwnerSmsJob(val id: String, val phone: String, val message: String)

class SmsGatewayApiException(val statusCode: Int, message: String) : Exception(message)

class V25SmsGatewayClient(
    private val baseUrl: String = V25AuthClient.DEFAULT_BASE_URL
) {
    fun register(accessToken: String, deviceId: String, deviceName: String): String {
        val body = JSONObject().put("device_id", deviceId).put("device_name", deviceName)
        val response = request("/api/v1/sms/gateway/register", "POST", accessToken, body = body)
        return JSONObject(response).getString("gateway_token")
    }

    fun status(accessToken: String): JSONObject =
        JSONObject(request("/api/v1/sms/gateway/status", "GET", accessToken = accessToken))

    fun revoke(accessToken: String) {
        request("/api/v1/sms/gateway/revoke", "POST", accessToken = accessToken)
    }

    fun fetchJobs(gatewayToken: String): List<OwnerSmsJob> {
        val response = request("/api/v1/sms/gateway/jobs?limit=10", "GET", gatewayToken = gatewayToken)
        val array = JSONArray(response)
        return (0 until array.length()).map { index ->
            val item = array.getJSONObject(index)
            OwnerSmsJob(item.getString("id"), item.getString("phone"), item.getString("message"))
        }
    }

    fun listOutbox(accessToken: String): JSONArray =
        JSONArray(request("/api/v1/sms/gateway/outbox?limit=20", "GET", accessToken = accessToken))

    fun report(gatewayToken: String, jobId: String, sent: Boolean, error: String? = null) {
        val body = JSONObject().put("status", if (sent) "sent" else "failed")
        if (!error.isNullOrBlank()) body.put("error", error.take(1000))
        request("/api/v1/sms/gateway/jobs/$jobId/result", "POST", gatewayToken = gatewayToken, body = body)
    }

    private fun request(
        path: String,
        method: String,
        accessToken: String? = null,
        gatewayToken: String? = null,
        body: JSONObject? = null
    ): String {
        val connection = URL(baseUrl.trimEnd('/') + path).openConnection() as HttpURLConnection
        try {
            connection.requestMethod = method
            connection.connectTimeout = 12_000
            connection.readTimeout = 18_000
            connection.setRequestProperty("Accept", "application/json")
            accessToken?.let { connection.setRequestProperty("Authorization", "Bearer $it") }
            gatewayToken?.let { connection.setRequestProperty("X-SMS-Gateway-Token", it) }
            if (body != null) {
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                connection.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            }
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val response = stream?.bufferedReader(Charsets.UTF_8)?.use(BufferedReader::readText).orEmpty()
            if (code !in 200..299) {
                val detail = try { JSONObject(response).optString("detail") } catch (_: Exception) { "" }
                throw SmsGatewayApiException(code, detail.ifBlank { "SMS server HTTP $code" })
            }
            return response
        } finally {
            connection.disconnect()
        }
    }
}
