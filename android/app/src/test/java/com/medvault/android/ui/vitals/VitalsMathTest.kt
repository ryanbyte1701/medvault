package com.medvault.android.ui.vitals

import com.medvault.android.data.VitalReading
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDateTime
import java.util.Locale

class VitalsMathTest {
    private fun r(id: String, at: String, sys: Int? = null, dia: Int? = null, cat: String? = null, pulse: Int? = null, spo2: Int? = null,
                  spo2Level: String? = null, tempC: Double? = null, tempF: Double? = null, tempLevel: String? = null) =
        VitalReading(id, takenAt = at, systolic = sys, diastolic = dia, bpCategory = cat, pulse = pulse, spo2 = spo2, spo2Level = spo2Level,
            tempC = tempC, tempF = tempF, tempLevel = tempLevel, pulseLevel = pulse?.let { if (it > 100) "high" else if (it < 60) "low" else "normal" })

    private val now = LocalDateTime.of(2026, 12, 9, 8, 0)
    private val readings = listOf( // newest first, as the server sends them
        r("a", "2026-12-09T07:30", 152, 96, "stage2", pulse = 88),
        r("b", "2026-12-01T07:30", 118, 76, "normal", spo2 = 91, spo2Level = "low"),
        r("c", "2026-10-01T07:30", tempC = 38.3, tempF = 100.9, tempLevel = "fever"),
        r("d", "2025-01-01T07:30", 85, 55, "low"),
    )

    @Test fun rangeCutsAndSortsOldestFirst() {
        assertEquals(listOf("b", "a"), inRange(readings, VitalRange.Month, now).map { it.id })
        assertEquals(listOf("c", "b", "a"), inRange(readings, VitalRange.Quarter, now).map { it.id })
        assertEquals(listOf("d", "c", "b", "a"), inRange(readings, VitalRange.All, now).map { it.id })
    }

    @Test fun chartsMarkOutOfRangeLikeTheWeb() {
        val charts = vitalCharts(inRange(readings, VitalRange.All, now), "F")
        val bp = charts.first { it.measure == VitalMeasure.Bp }
        assertEquals(listOf(-1, 0, 1), bp.series[0].points.map { it.out })
        assertEquals(listOf(85.0, 118.0, 152.0), bp.series[0].points.map { it.value })
        val spo2 = charts.first { it.measure == VitalMeasure.Spo2 }
        assertEquals(listOf(-1), spo2.series[0].points.map { it.out })
        val temp = charts.first { it.measure == VitalMeasure.Temp }
        assertEquals("°F", temp.unit)
        assertEquals(100.9, temp.series[0].points.single().value, 0.0)
        assertEquals(1, temp.series[0].points.single().out)
        assertEquals(95.0 to 99.3, temp.band)
        assertEquals(37.4, vitalCharts(readings, "C").first { it.measure == VitalMeasure.Temp }.band!!.second, 0.0)
        assertTrue(charts.first { it.measure == VitalMeasure.Pulse }.series[0].points.size == 1)
    }

    @Test fun layoutCoversBandAndRefsWithRoundTicks() {
        val bp = vitalCharts(inRange(readings, VitalRange.All, now), "C").first { it.measure == VitalMeasure.Bp }
        val g = layout(bp)!!
        assertTrue(g.yMin <= 55 && g.yMax >= 152)
        assertTrue(g.ticks.all { it % 10.0 == 0.0 || it % 20.0 == 0.0 })
        assertEquals(0f, g.x(g.t0), 0f)
        assertEquals(1f, g.x(g.t1), 0f)
        val spo2 = vitalCharts(readings, "C").first { it.measure == VitalMeasure.Spo2 }
        val gs = layout(spo2)!!
        assertTrue("band shown", gs.yMax >= 100 && gs.yMax <= 100.5)
        assertTrue(gs.yMin < 91)
        // One reading: a two-day window around it, so it sits in the middle.
        assertEquals(0.5f, gs.x(gs.times.single()), 0.001f)
        assertNull(layout(vitalCharts(emptyList(), "C")[0]))
    }

    @Test fun tempUnitDefaults() {
        assertEquals("C", defaultTempUnit("C", null, Locale.US))
        assertEquals("F", defaultTempUnit(null, VitalReading("x", tempUnit = "F"), Locale.GERMANY))
        assertEquals("F", defaultTempUnit(null, null, Locale.US))
        assertEquals("C", defaultTempUnit(null, null, Locale.UK))
    }

    @Test fun formChecks() {
        val base = VitalForm(takenAt = "2026-12-09 07:30")
        assertTrue(parseVitalForm(base).exceptionOrNull()!!.message!!.startsWith("Enter at least one"))
        assertTrue(parseVitalForm(base.copy(systolic = "120")).exceptionOrNull()!!.message!!.startsWith("Enter both"))
        assertTrue(parseVitalForm(base.copy(systolic = "80", diastolic = "120")).exceptionOrNull()!!.message!!.contains("higher"))
        assertTrue(parseVitalForm(base.copy(spo2 = "ninety")).exceptionOrNull()!!.message!!.contains("number"))
        assertTrue(parseVitalForm(base.copy(takenAt = "yesterday", spo2 = "97")).isFailure)
        val ok = parseVitalForm(base.copy(systolic = "121", diastolic = "79", temp = "37,2", tempUnit = "C", notes = "  ")).getOrThrow()
        assertEquals("2026-12-09T07:30", ok.takenAt)
        assertEquals(121, ok.systolic)
        assertEquals(37.2, ok.temp!!, 0.0)
        assertNull(ok.notes)
    }

    @Test fun editFormKeepsTheEnteredUnitAndDevice() {
        val f = VitalForm.from(VitalReading("x", takenAt = "2026-12-08T21:00", tempC = 38.3, tempF = 100.9, tempUnit = "F", device = "Omron"), "C")
        assertEquals("F", f.tempUnit)
        assertEquals("100.9", f.temp)
        assertEquals("Omron", parseVitalForm(f).getOrThrow().device)
    }

    @Test fun labelsAndFormatting() {
        assertEquals("▲", VitalLabels.bp["stage2"]!!.glyph)
        assertEquals("▼", VitalLabels.spo2["very_low"]!!.glyph)
        assertEquals("", VitalLabels.bp["normal"]!!.glyph)
        assertEquals("Dec 9, 2026 07:30", formatWhen("2026-12-09T07:30"))
        assertEquals("98.6 °F", formatTemp(98.6, "F"))
    }
}
