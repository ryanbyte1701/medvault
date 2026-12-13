package com.medvault.android.data.health

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDateTime

class VitalsMapperTest {
    private fun t(s: String) = LocalDateTime.parse(s)

    @Test
    fun bloodPressureAndTemperatureAreKeptAsIs() {
        val out = VitalsMapper.summarize(listOf(
            HealthSample.BloodPressure("bp1", t("2026-11-20T07:31:12"), 128, 84, arm = "left", position = "sitting", app = "Samsung Health", device = "Galaxy Watch7"),
            HealthSample.BloodPressure("bad", t("2026-11-20T08:00"), 80, 120),
            HealthSample.BodyTemperature("t1", t("2026-11-22T21:15"), 38.4444, site = "oral", app = "Withings"),
        ))
        assertEquals(2, out.size)
        val bp = out[0]
        assertEquals("bp1", bp.externalId)
        assertEquals("2026-11-20T07:31", bp.takenAt)
        assertEquals(128, bp.systolic)
        assertEquals("left", bp.arm)
        assertEquals("Galaxy Watch7", bp.device)
        assertEquals(38.44, out[1].temp!!, 0.0)
        assertEquals("C", out[1].tempUnit)
        assertEquals("oral", out[1].tempSite)
    }

    @Test
    fun nightlySpo2BecomesADailyAverageMergedWithRestingHeartRate() {
        val night = (0 until 6).map { HealthSample.OxygenSaturation("s$it", t("2026-11-20T0$it:00"), listOf(95.0, 96.0, 97.0, 93.0, 99.0, 96.0)[it], app = "Oura") }
        val out = VitalsMapper.summarize(night + listOf(
            HealthSample.RestingHeartRate("r1", t("2026-11-20T08:00"), 57, app = "Oura"),
            HealthSample.RestingHeartRate("r2", t("2026-11-20T20:00"), 59, app = "Oura"),
            HealthSample.OxygenSaturation("spot", t("2026-11-21T12:00"), 97.4, app = "Samsung Health"),
        ))
        assertEquals(2, out.size)
        val d = out.first { it.kind == "daily" }
        assertEquals("2026-11-20T00:00", d.takenAt)
        assertEquals(96, d.spo2)
        assertEquals(93, d.spo2Min)
        assertEquals(6, d.spo2Samples)
        assertEquals(58, d.pulse)
        assertEquals("Oura", d.app)
        assertTrue(d.externalId.startsWith("daily|2026-11-20|"))
        val spot = out.first { it.kind == null }
        assertEquals("spot", spot.externalId)
        assertEquals(97, spot.spo2)
        assertNull(spot.spo2Min)
    }

    @Test
    fun dailyIdsAreStableAndPerApp() {
        val a = VitalsMapper.summarize(listOf(HealthSample.RestingHeartRate("x", t("2026-11-20T08:00"), 60, app = "Oura")))
        val b = VitalsMapper.summarize(listOf(HealthSample.RestingHeartRate("y", t("2026-11-20T09:00"), 61, app = "Oura")))
        val c = VitalsMapper.summarize(listOf(HealthSample.RestingHeartRate("z", t("2026-11-20T09:00"), 61, app = "Fitbit")))
        assertEquals(a[0].externalId, b[0].externalId)
        assertTrue(a[0].externalId != c[0].externalId)
    }

    @Test
    fun appNames() {
        assertEquals("Samsung Health", VitalsMapper.appName("com.sec.android.app.shealth", "Samsung Health app"))
        assertEquals("My Cuff", VitalsMapper.appName("com.example.cuff", "My Cuff"))
        assertEquals("com.example.cuff", VitalsMapper.appName("com.example.cuff"))
    }
}
