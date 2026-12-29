package uz.qarzdaftar.pro

import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

class V11OnlineSyncClient(private val baseUrl: String) {
    private fun post(path: String, body: JSONObject): JSONObject {
        val connection = (URL(baseUrl.trimEnd('/') + path).openConnection() as HttpURLConnection)
        try {
            connection.requestMethod = "POST"
            connection.connectTimeout = 12000
            connection.readTimeout = 25000
            connection.doOutput = true
            connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
            connection.setRequestProperty("Accept", "application/json")
            connection.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val text = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            if (code !in 200..299) {
                val detail = try { JSONObject(text).optString("error") } catch (_: Exception) { "" }
                throw IllegalStateException(detail.ifBlank { "Online server HTTP $code" })
            }
            return JSONObject(text)
        } finally { connection.disconnect() }
    }

    fun login(phone: String, password: String, storeId: String, storeName: String,
              address: String, category: String, currency: String): JSONObject =
        post("/api/v11/login", JSONObject()
            .put("phone", phone).put("password", password).put("store_id", storeId)
            .put("store_name", storeName).put("store_address", address)
            .put("store_category", category).put("currency", currency))

    fun sync(phone: String, password: String, storeId: String, records: JSONArray): JSONArray {
        val response = post("/api/v11/sync", JSONObject()
            .put("phone", phone).put("password", password).put("store_id", storeId)
            .put("records", records))
        return response.optJSONArray("records") ?: JSONArray()
    }
}
