package com.medvault.android.ui.vitals

import com.medvault.android.data.VitalInput
import com.medvault.android.data.VitalReading
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.log10
import kotlin.math.pow

/*
 * Vitals logic without any UI, so it can be unit tested: labels for the server's range keys,
 * the chart series and their layout, and the add/edit form's checks. The ranges themselves
 * are decided by the server (server/app/vitalranges.py); this file only names them.
 */

/** How a label is colored. It always carries its word too (and ▲/▼ when out of range). */
enum class Tone { Ok, Warn, Err }

data class VitalLabel(val text: String, val tone: Tone, val glyph: String)

object VitalLabels {
    private fun l(text: String, tone: Tone, low: Boolean = false) =
        VitalLabel(text, tone, if (tone == Tone.Ok) "" else if (low) "▼" else "▲")

    val bp = mapOf(
        "low" to l("Low", Tone.Warn, low = true),
        "normal" to l("Normal", Tone.Ok),
        "elevated" to l("Elevated", Tone.Warn),
        "stage1" to l("Stage 1 high", Tone.Warn),
        "stage2" to l("Stage 2 high", Tone.Err),
        "severe" to l("Severe", Tone.Err),
    )
    val spo2 = mapOf(
        "normal" to l("Normal", Tone.Ok),
        "low" to l("Low", Tone.Warn, low = true),
        "very_low" to l("Very low", Tone.Err, low = true),
    )
    val temp = mapOf(
        "low" to l("Low", Tone.Warn, low = true),
        "normal" to l("Normal", Tone.Ok),
        "raised" to l("Slightly raised", Tone.Warn),
        "fever" to l("Fever", Tone.Err),
        "high_fever" to l("High fever", Tone.Err),
    )
    val pulse = mapOf(
        "low" to l("Low", Tone.Warn, low = true),
        "normal" to l("Normal", Tone.Ok),
        "high" to l("High", Tone.Warn),
    )

    val arms = linkedMapOf("left" to "Left arm", "right" to "Right arm", "wrist" to "Wrist")
    val positions = linkedMapOf("sitting" to "Sitting", "standing" to "Standing", "lying" to "Lying down")
    val tempSites = linkedMapOf("oral" to "Mouth", "ear" to "Ear", "forehead" to "Forehead", "armpit" to "Armpit", "rectal" to "Rectal")

    const val RANGES_BP = "Normal under 120/80 · Elevated 120-129 and under 80 · Stage 1 130-139 or 80-89 · Stage 2 140/90 and up · Severe over 180 or over 120 · Low under 90/60"
    const val RANGES_SPO2 = "Normal 95-100% · Low 90-94% · Very low under 90%"
    const val RANGES_TEMP = "Normal 35.0-37.4 °C (95.0-99.3 °F) · Fever from 38.0 °C (100.4 °F)"
    const val RANGES_PULSE = "Normal resting 60-100 bpm"
}

// ------------------------------------------------------------------ times and numbers

private val TAKEN = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm")
private val SHOW_DAY = DateTimeFormatter.ofPattern("MMM d, yyyy", Locale.US)
private val SHOW_SHORT = DateTimeFormatter.ofPattern("MMM d", Locale.US)

fun parseTaken(s: String?): LocalDateTime? {
    if (s.isNullOrBlank()) return null
    return runCatching { LocalDateTime.parse(s.take(16), TAKEN) }.getOrNull()
        ?: runCatching { java.time.LocalDate.parse(s.take(10)).atStartOfDay() }.getOrNull()
}

fun formatTaken(t: LocalDateTime): String = t.format(TAKEN)

/** "Dec 9, 2026 07:30". */
fun formatWhen(s: String?): String = parseTaken(s)?.let { "${it.format(SHOW_DAY)} ${"%02d:%02d".format(it.hour, it.minute)}" } ?: s.orEmpty()

/** One decimal, the way temperatures are shown: 98.6, 37.0. */
fun oneDecimal(v: Double): String = String.format(Locale.US, "%.1f", v)

fun formatTemp(v: Double?, unit: String): String = if (v == null) "" else "${oneDecimal(v)} °$unit"

/**
 * The unit temperatures are shown in: the one picked on this device, else the unit of the
 * latest temperature, else °F for US English and °C elsewhere (as the web app does).
 */
fun defaultTempUnit(saved: String?, latestTemp: VitalReading?, locale: Locale = Locale.getDefault()): String = when {
    saved == "C" || saved == "F" -> saved
    latestTemp?.tempUnit == "C" || latestTemp?.tempUnit == "F" -> latestTemp.tempUnit
    locale.language == "en" && locale.country == "US" -> "F"
    else -> "C"
}

// ------------------------------------------------------------------ out of range

/** Above (+1), below (-1) or not worth marking (0), as the web charts mark points. */
fun bpOut(r: VitalReading): Int = when (r.bpCategory) { "stage2", "severe" -> 1; "low" -> -1; else -> 0 }
fun pulseOut(r: VitalReading): Int = when (r.pulseLevel) { "high" -> 1; "low" -> -1; else -> 0 }
fun spo2Out(r: VitalReading): Int = if (r.spo2Level != null && r.spo2Level != "normal") -1 else 0
fun tempOut(r: VitalReading): Int = when (r.tempLevel) { "fever", "high_fever" -> 1; "low" -> -1; else -> 0 }

// ------------------------------------------------------------------ charts

enum class VitalRange(val label: String, val days: Long?) {
    Week("7 days", 7), Month("30 days", 30), Quarter("90 days", 90), Year("1 year", 365), All("All", null)
}

/** Readings taken within [range] of [now], oldest first. */
fun inRange(readings: List<VitalReading>, range: VitalRange, now: LocalDateTime): List<VitalReading> {
    val cutoff = range.days?.let { now.minusDays(it) }
    return readings.mapNotNull { r -> parseTaken(r.takenAt)?.let { it to r } }
        .filter { (t, _) -> cutoff == null || !t.isBefore(cutoff) }
        .sortedBy { it.first }
        .map { it.second }
}

data class VitalPoint(val minute: Long, val value: Double, val out: Int, val reading: VitalReading)

data class VitalSeries(val label: String, val points: List<VitalPoint>)

data class RefLine(val value: Double, val label: String)

enum class VitalMeasure(val title: String) { Bp("Blood pressure"), Pulse("Pulse"), Spo2("SpO2"), Temp("Temperature") }

/** One chart: one measure on one scale. Blood pressure is the only one with two lines. */
data class VitalChart(
    val measure: VitalMeasure,
    val unit: String,
    val series: List<VitalSeries>,
    /** The normal range to shade, (low, high). */
    val band: Pair<Double, Double>? = null,
    val refs: List<RefLine> = emptyList(),
    val floor: Double? = null,
    val ceil: Double? = null,
    val decimals: Int = 0,
) {
    val isEmpty: Boolean get() = series.all { it.points.isEmpty() }
}

private fun minuteOf(r: VitalReading): Long = parseTaken(r.takenAt)!!.toEpochSecond(java.time.ZoneOffset.UTC) / 60

private fun series(label: String, rs: List<VitalReading>, value: (VitalReading) -> Number?, out: (VitalReading) -> Int) =
    VitalSeries(label, rs.mapNotNull { r -> value(r)?.let { VitalPoint(minuteOf(r), it.toDouble(), out(r), r) } })

/** The four charts of the Vitals tab for [readings] already cut to the time range (oldest first). */
fun vitalCharts(readings: List<VitalReading>, tempUnit: String): List<VitalChart> {
    val f = tempUnit == "F"
    return listOf(
        VitalChart(
            VitalMeasure.Bp, "mmHg",
            listOf(series("Systolic", readings, { it.systolic }, ::bpOut), series("Diastolic", readings, { it.diastolic }, ::bpOut)),
            refs = listOf(RefLine(130.0, "130 stage 1"), RefLine(80.0, "80 stage 1")), floor = 0.0,
        ),
        VitalChart(VitalMeasure.Pulse, "bpm", listOf(series("Pulse", readings, { it.pulse }, ::pulseOut)), band = 60.0 to 100.0, floor = 0.0),
        VitalChart(VitalMeasure.Spo2, "%", listOf(series("SpO2", readings, { it.spo2 }, ::spo2Out)), band = 95.0 to 100.0, ceil = 100.5),
        VitalChart(
            VitalMeasure.Temp, "°$tempUnit", listOf(series("Temperature", readings, { it.temp(tempUnit) }, ::tempOut)),
            band = if (f) 95.0 to 99.3 else 35.0 to 37.4,
            refs = listOf(if (f) RefLine(100.4, "Fever 100.4") else RefLine(38.0, "Fever 38.0")),
            decimals = 1,
        ),
    )
}

/** A chart laid out in 0..1 coordinates (x left to right, y bottom to top); drawing only scales. */
class VitalChartLayout(
    val yMin: Double,
    val yMax: Double,
    val ticks: List<Double>,
    val t0: Long,
    val t1: Long,
    /** Distinct reading times, oldest first: what a tap snaps to. */
    val times: List<Long>,
) {
    fun x(minute: Long): Float = ((minute - t0).toDouble() / (t1 - t0)).toFloat().coerceIn(0f, 1f)
    fun y(v: Double): Float = ((v - yMin) / (yMax - yMin)).toFloat().coerceIn(0f, 1f)

    /** The reading time nearest to [fx] (0..1 across the plot). */
    fun nearest(fx: Float): Long? = times.minByOrNull { Math.abs(x(it) - fx) }

    /** True when the span is short enough that the axis shows times of day. */
    val hours: Boolean get() = (t1 - t0) < 60 * 36
}

/** The y range covers the values, the normal band and the reference lines, padded, with round ticks. */
fun layout(chart: VitalChart): VitalChartLayout? {
    val all = chart.series.flatMap { it.points }
    if (all.isEmpty()) return null
    var lo = all.minOf { it.value }
    var hi = all.maxOf { it.value }
    chart.band?.let { (b, t) -> lo = minOf(lo, b); hi = maxOf(hi, t) }
    chart.refs.forEach { lo = minOf(lo, it.value); hi = maxOf(hi, it.value) }
    val pad = ((hi - lo) * 0.1).takeIf { it > 0 } ?: 2.0
    lo -= pad; hi += pad
    chart.floor?.let { lo = maxOf(lo, it) }
    chart.ceil?.let { hi = minOf(hi, it) }
    val raw = (hi - lo) / 5
    val mag = 10.0.pow(floor(log10(raw)))
    val step = listOf(1.0, 2.0, 5.0, 10.0).map { it * mag }.first { it >= raw }
    val ticks = generateSequence(ceil(lo / step) * step) { it + step }.takeWhile { it <= hi + 1e-9 }
        .map { Math.round(it * 1e6) / 1e6 }.toList()
    val times = all.map { it.minute }.distinct().sorted()
    var t0 = times.first()
    var t1 = times.last()
    if (t0 == t1) { t0 -= 60 * 24; t1 += 60 * 24 }
    return VitalChartLayout(lo, hi, ticks, t0, t1, times)
}

/** An axis label for a time on a chart. */
fun axisLabel(minute: Long, hours: Boolean): String {
    val t = LocalDateTime.ofEpochSecond(minute * 60, 0, java.time.ZoneOffset.UTC)
    return if (hours) "%02d:%02d".format(t.hour, t.minute) else t.format(SHOW_SHORT) + if (t.year != LocalDateTime.now().year) " ${t.year % 100}" else ""
}

// ------------------------------------------------------------------ form

/** The add/edit form's text, exactly as typed. */
data class VitalForm(
    val takenAt: String = "",
    val systolic: String = "",
    val diastolic: String = "",
    val pulse: String = "",
    val spo2: String = "",
    val temp: String = "",
    val tempUnit: String = "C",
    val tempSite: String? = null,
    val arm: String? = null,
    val position: String? = null,
    val notes: String = "",
    /** Kept from the reading being edited; the form doesn't show it. */
    val device: String? = null,
) {
    companion object {
        fun from(r: VitalReading, unit: String): VitalForm {
            val u = r.tempUnit ?: unit
            return VitalForm(
                takenAt = r.takenAt.take(16),
                systolic = r.systolic?.toString().orEmpty(),
                diastolic = r.diastolic?.toString().orEmpty(),
                pulse = r.pulse?.toString().orEmpty(),
                spo2 = r.spo2?.toString().orEmpty(),
                temp = r.temp(u)?.let(::oneDecimal).orEmpty(),
                tempUnit = u,
                tempSite = r.tempSite,
                arm = r.arm,
                position = r.position,
                notes = r.notes.orEmpty(),
                device = r.device,
            )
        }

        fun new(now: LocalDateTime, unit: String) = VitalForm(takenAt = formatTaken(now), tempUnit = unit)
    }
}

/**
 * Checks what the server would refuse outright, so the dialog can say so before sending.
 * Plausible ranges (a missing digit, °F typed as °C) are left to the server, which knows them.
 */
fun parseVitalForm(f: VitalForm): Result<VitalInput> {
    fun int(s: String, what: String): Int? {
        val t = s.trim()
        if (t.isEmpty()) return null
        return t.replace(",", ".").toDoubleOrNull()?.takeIf { it.isFinite() }?.let { Math.round(it).toInt() }
            ?: throw IllegalArgumentException("$what must be a number")
    }
    return runCatching {
        val taken = parseTaken(f.takenAt.trim().replace(' ', 'T'))
            ?: throw IllegalArgumentException("When must be a date and time like 2026-12-09 07:30")
        val sys = int(f.systolic, "Systolic (top number)")
        val dia = int(f.diastolic, "Diastolic (bottom number)")
        val pulse = int(f.pulse, "Pulse")
        val spo2 = int(f.spo2, "SpO2")
        val temp = f.temp.trim().takeIf { it.isNotEmpty() }?.let {
            it.replace(",", ".").toDoubleOrNull()?.takeIf { v -> v.isFinite() } ?: throw IllegalArgumentException("Temperature must be a number")
        }
        if ((sys == null) != (dia == null)) throw IllegalArgumentException("Enter both blood pressure numbers (top and bottom), or neither")
        if (sys != null && dia != null && sys <= dia) {
            throw IllegalArgumentException("The top blood pressure number (systolic) must be higher than the bottom one (diastolic)")
        }
        if (sys == null && pulse == null && spo2 == null && temp == null) {
            throw IllegalArgumentException("Enter at least one of blood pressure, pulse, SpO2 or temperature")
        }
        VitalInput(
            takenAt = formatTaken(taken),
            systolic = sys, diastolic = dia, pulse = pulse, spo2 = spo2,
            temp = temp, tempUnit = f.tempUnit,
            tempSite = f.tempSite, arm = f.arm, position = f.position,
            device = f.device, notes = f.notes.trim().ifEmpty { null },
        )
    }
}
