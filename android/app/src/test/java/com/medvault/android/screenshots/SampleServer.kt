package com.medvault.android.screenshots

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import okio.Buffer

/**
 * A stand-in MedVault server for the screenshot tests. It serves the same fictional sample vault
 * as the web app's demo (src/test/resources/sample-vault, exported from tools/demo/demo.js in the
 * server repo): no real patient data.
 */
class SampleServer {
    private val vault: JsonObject = Json.parseToJsonElement(resource("vault.json").decodeToString()).jsonObject
    private val patients = vault["patients"]!!.jsonArray
    private val studies = vault["studies"]!!.jsonObject.values.flatMap { it.jsonArray }
    private val files = vault["files"]!!.jsonObject.values.flatMap { it.jsonArray }

    val server = MockWebServer().apply {
        dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse = route(request)
        }
    }

    fun start(): String {
        server.start()
        return "http://localhost:${server.port}"
    }

    fun shutdown() = server.shutdown()

    private fun route(req: RecordedRequest): MockResponse {
        val path = req.requestUrl!!.encodedPath
        val parts = path.trim('/').split('/')
        return when {
            path == "/api/status" -> json(
                """{"setup_complete":true,"unlocked":true,"authenticated":true,"username":"ryan",""" +
                    """"vault_id":"SV-7F3A91C2","fingerprint":"8C1E-55D0-A7F2-0B94","version":"0.1.0","local_login":true,""" +
                    """"sso":[{"id":"google","name":"Google","preset":"google"}]}""",
            )
            path == "/api/prefs" -> json("""{"theme":"dark","dark_color":"#0d1416"}""")
            path == "/api/patients" -> json(patients.toString())
            parts.size == 4 && parts[1] == "patients" && parts[3] == "vitals" -> json(sampleVitals())
            parts.size == 3 && parts[1] == "patients" -> json(byId(patients, parts[2]))
            parts.size == 4 && parts[1] == "patients" && parts[3] == "studies" ->
                json(JsonArray(studies.filter { it.str("patient_id") == parts[2] }).toString())
            parts.size == 3 && parts[1] == "studies" -> json(byId(studies, parts[2]))
            parts.size == 4 && parts[1] == "studies" && parts[3] == "files" ->
                json(JsonArray(files.filter { it.str("study_id") == parts[2] }).toString())
            parts.size == 4 && parts[1] == "files" && parts[3] == "thumbnail" -> image("thumb-${parts[2]}.jpg")
            parts.size == 4 && parts[1] == "files" && parts[3] == "content" -> image("thumb-${parts[2]}.jpg")
            parts.size == 4 && parts[1] == "files" && parts[3] == "render" ->
                image("render-${parts[2]}.jpg")
                    .setHeader("X-Window-Center", req.requestUrl!!.queryParameter("wc") ?: "-600")
                    .setHeader("X-Window-Width", req.requestUrl!!.queryParameter("ww") ?: "1500")
                    .setHeader("X-Default-Center", "-600")
                    .setHeader("X-Default-Width", "1500")
                    .setHeader("X-Min", "-1024")
                    .setHeader("X-Max", "2400")
                    .setHeader("X-Frames", "1")
                    .setHeader("X-Modality", "CT")
            else -> MockResponse().setResponseCode(404).setBody("""{"error":"Not in the sample vault: $path"}""")
        }
    }

    /**
     * Three weeks of home readings ending this morning, labeled with the server's rules
     * (server/app/vitalranges.py), the latest blood pressure out of range.
     */
    private fun sampleVitals(): String {
        val now = java.time.LocalDateTime.now().withSecond(0).withNano(0)
        fun bp(s: Int, d: Int) = when {
            s > 180 || d > 120 -> "severe"; s >= 140 || d >= 90 -> "stage2"; s >= 130 || d >= 80 -> "stage1"
            s < 90 || d < 60 -> "low"; s >= 120 -> "elevated"; else -> "normal"
        }
        val sys = listOf(128, 131, 126, 134, 129, 137, 132, 127, 135, 138, 133, 130, 136, 139, 134, 141, 137, 143, 139, 146, 152)
        val dia = listOf(82, 84, 80, 86, 83, 88, 85, 81, 86, 89, 85, 84, 87, 90, 86, 91, 88, 92, 89, 93, 96)
        val readings = sys.indices.reversed().map { i ->
            val at = now.minusDays((sys.size - 1 - i).toLong()).withHour(7).withMinute(30).let { if (it.isAfter(now)) it.minusDays(1) else it }
            val pulse = 68 + (i * 7) % 15
            val spo2 = if (i % 6 == 2) 95 else 97 + i % 2
            val temp = if (i == 9) 38.2 else 36.6 + (i % 4) / 10.0
            """{"id":"v$i","patient_id":"p","taken_at":"${at.toString().take(16)}","systolic":${sys[i]},"diastolic":${dia[i]},"pulse":$pulse,""" +
                """"spo2":$spo2,"temp_c":$temp,"temp_f":${Math.round((temp * 9 / 5 + 32) * 10) / 10.0},"temp_unit":"F","temp_site":"oral","arm":"left","position":"sitting",""" +
                """"bp_category":"${bp(sys[i], dia[i])}","pulse_level":"normal","spo2_level":"normal",""" +
                """"temp_level":"${if (temp >= 38) "fever" else "normal"}"}"""
        }
        val latest = readings.first()
        return """{"readings":[${readings.joinToString(",")}],"latest":{"bp":$latest,"pulse":$latest,"spo2":$latest,"temp":$latest},""" +
            """"alerts":["blood pressure ${sys.last()}/${dia.last()}"],"avg30":{"days":30,"systolic":${sys.average()},"diastolic":${dia.average()},""" +
            """"bp_count":${sys.size},"count":${sys.size},"bp_category":"stage1"},"now":"${now.toString().take(16)}"}"""
    }

    private fun kotlinx.serialization.json.JsonElement.str(key: String) = jsonObject[key]?.jsonPrimitive?.content

    private fun byId(list: List<kotlinx.serialization.json.JsonElement>, id: String) =
        list.firstOrNull { it.str("id") == id }?.toString() ?: "{}"

    private fun json(body: String) =
        MockResponse().setHeader("Content-Type", "application/json").setBody(body)

    private fun image(name: String): MockResponse {
        val bytes = runCatching { resource("img/$name") }.getOrNull()
            ?: return MockResponse().setResponseCode(404).setBody("""{"error":"no image"}""")
        return MockResponse().setHeader("Content-Type", "image/jpeg").setBody(Buffer().write(bytes))
    }

    private fun resource(name: String): ByteArray =
        javaClass.classLoader!!.getResourceAsStream("sample-vault/$name")?.use { it.readBytes() }
            ?: error("missing sample-vault/$name")
}
