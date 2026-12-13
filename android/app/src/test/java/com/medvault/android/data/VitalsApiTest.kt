package com.medvault.android.data

import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test

class VitalsApiTest {
    private lateinit var server: MockWebServer
    private lateinit var api: ApiClient

    @Before fun setUp() {
        server = MockWebServer().apply { start() }
        api = ApiClient(server.url("/").toString(), { "tok" })
    }

    @After fun tearDown() { server.shutdown() }

    private fun json(body: String) = MockResponse().setHeader("Content-Type", "application/json").setBody(body)

    @Test fun overviewParsesReadingsLatestAndAlerts() = runTest {
        // As the server sends it (server/app/vitals.py vitals_overview).
        server.enqueue(json("""{"readings":[
            {"id":"v2","patient_id":"p1","created_at":"2026-12-09T07:31:00Z","updated_at":"2026-12-09T07:31:00Z","taken_at":"2026-12-09T07:30",
             "systolic":152,"diastolic":96,"pulse":88,"arm":"left","position":"sitting","notes":"after coffee",
             "bp_category":"stage2","spo2_level":null,"temp_level":null,"pulse_level":"normal","temp_f":null},
            {"id":"v1","patient_id":"p1","taken_at":"2026-12-08T21:00","spo2":91,"temp_c":38.3,"temp_unit":"F","temp_site":"oral",
             "bp_category":null,"spo2_level":"low","temp_level":"fever","pulse_level":null,"temp_f":100.9}],
          "latest":{"bp":{"id":"v2","taken_at":"2026-12-09T07:30","systolic":152,"diastolic":96,"bp_category":"stage2"},"pulse":null,
            "spo2":{"id":"v1","taken_at":"2026-12-08T21:00","spo2":91,"spo2_level":"low"},"temp":null},
          "alerts":["blood pressure 152/96","SpO2 91%"],
          "avg30":{"days":30,"systolic":148.5,"diastolic":93.0,"pulse":88.0,"spo2":91.0,"temp_c":38.3,"bp_count":2,"count":3,"bp_category":"stage2"},
          "now":"2026-12-09T08:00"}"""))
        val o = api.vitals("p1")
        assertEquals("/api/patients/p1/vitals", server.takeRequest().path)
        assertEquals(2, o.readings.size)
        assertEquals("stage2", o.readings[0].bpCategory)
        assertTrue(o.readings[0].hasBp)
        assertEquals(100.9, o.readings[1].temp("F")!!, 0.0)
        assertEquals(38.3, o.readings[1].temp("C")!!, 0.0)
        assertNull(o.latest.pulse)
        assertEquals(listOf("blood pressure 152/96", "SpO2 91%"), o.alerts)
        assertEquals(2, o.avg30.bpCount)
        assertEquals("2026-12-09T08:00", o.now)
    }

    @Test fun createSendsOnlyWhatWasMeasuredPlusNulls() = runTest {
        server.enqueue(json("""{"id":"v3","patient_id":"p1","taken_at":"2026-12-09T08:00","temp_c":37.0,"temp_unit":"F","temp_level":"normal"}"""))
        api.createVital("p1", VitalInput(takenAt = "2026-12-09T08:00", temp = 98.6, tempUnit = "F", tempSite = "ear", arm = "left"))
        val req = server.takeRequest()
        assertEquals("POST", req.method)
        assertEquals("/api/patients/p1/vitals", req.path)
        val body = Json.parseToJsonElement(req.body.readUtf8()).jsonObject
        assertEquals("98.6", body["temp"]!!.jsonPrimitive.content)
        assertEquals("F", body["temp_unit"]!!.jsonPrimitive.content)
        assertEquals("ear", body["temp_site"]!!.jsonPrimitive.content)
        // No blood pressure, so the arm is dropped, and blanks go as explicit nulls.
        assertEquals(JsonNull, body["arm"])
        assertEquals(JsonNull, body["systolic"])
    }

    @Test fun updateClearsAFieldWithNull() = runTest {
        server.enqueue(json("""{"id":"v1","patient_id":"p1","taken_at":"2026-12-08T21:00","spo2":95,"spo2_level":"normal"}"""))
        api.updateVital("v1", VitalInput(takenAt = "2026-12-08T21:00", spo2 = 95))
        val req = server.takeRequest()
        assertEquals("PUT", req.method)
        assertEquals("/api/vitals/v1", req.path)
        val body = Json.parseToJsonElement(req.body.readUtf8()).jsonObject
        // The old temperature is removed by sending temp: null (and no unit).
        assertTrue(body.containsKey("temp"))
        assertEquals(JsonNull, body["temp"])
        assertFalse(body.containsKey("temp_unit"))
        assertEquals("95", body["spo2"]!!.jsonPrimitive.content)
    }

    @Test fun deleteAndExport() = runTest {
        server.enqueue(json("""{"ok":true}"""))
        api.deleteVital("v1")
        assertEquals("DELETE", server.takeRequest().method)
        server.enqueue(MockResponse().setHeader("Content-Type", "text/csv").setBody("taken_at,systolic\n2026-12-09T07:30,152\n"))
        var csv = ""
        api.exportVitalsCsv("p1") { csv = it.readBytes().decodeToString() }
        assertEquals("/api/patients/p1/vitals/export.csv", server.takeRequest().path)
        assertTrue(csv.startsWith("taken_at,systolic"))
    }

    @Test fun patientCarriesVitalAlerts() = runTest {
        server.enqueue(json("""[{"id":"p1","name":"Ana","vital_count":4,"vital_last":"2026-12-09T07:30","vital_alerts":["SpO2 91%"]},{"id":"p2","name":"Ben"}]"""))
        val list = api.patients()
        assertEquals(listOf("SpO2 91%"), list[0].vitalAlerts)
        assertEquals(4, list[0].vitalCount)
        assertTrue(list[1].vitalAlerts.isEmpty())
    }
}
