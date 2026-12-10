package com.medvault.android.ui.vitals

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.background
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.medvault.android.data.VitalReading
import java.util.Locale

/** With more readings than this, points shrink and lose their ▲/▼ (they would bury the line). */
private const val DENSE = 45

/**
 * One measure over time. The normal range is shaded, reference lines (130/80, fever) are
 * dashed, and points out of range are red with ▲/▼, so it never rests on color alone.
 * Tapping snaps to the nearest reading and shows every value in it above the chart.
 */
@Composable
fun VitalChartView(chart: VitalChart, unit: String) {
    val geo = remember(chart) { layout(chart) } ?: return
    val colors = MaterialTheme.colorScheme
    val lineColors = listOf(colors.primary, colors.tertiary)
    val band = colors.secondaryContainer
    val grid = colors.outlineVariant
    val axis = colors.onSurfaceVariant
    val alert = colors.error
    val surface = colors.surface
    val measurer = rememberTextMeasurer()
    val label = TextStyle(fontSize = 11.sp, color = axis)
    var selected by remember(chart) { mutableStateOf(geo.times.last()) }
    val dense = chart.series.maxOf { it.points.size } > DENSE
    val selReading = chart.series.firstNotNullOfOrNull { s -> s.points.firstOrNull { it.minute == selected }?.reading }
    val fmt: (Double) -> String = { v -> if (chart.decimals == 0) Math.round(v).toString() else String.format(Locale.US, "%.${chart.decimals}f", v) }
    val desc = "${chart.measure.title} over time, ${chart.series.first().points.size} readings; latest " +
        chart.series.joinToString(", ") { s -> s.points.lastOrNull()?.let { "${s.label.lowercase()} ${fmt(it.value)}" } ?: "" }

    Column {
        if (selReading != null) SelectedReading(selReading, chart.measure, unit)
        if (chart.series.size > 1 || chart.band != null || chart.refs.isNotEmpty()) Legend(chart, lineColors, band, axis)
        Canvas(
            Modifier.fillMaxWidth().height(190.dp).padding(top = 6.dp)
                .semantics { contentDescription = desc }
                .pointerInput(geo) {
                    detectTapGestures { pos ->
                        val left = 40.dp.toPx(); val right = 12.dp.toPx()
                        geo.nearest(((pos.x - left) / (size.width - left - right)).coerceIn(0f, 1f))?.let { selected = it }
                    }
                },
        ) {
            val left = 40.dp.toPx(); val right = 12.dp.toPx(); val top = 10.dp.toPx(); val bottom = 22.dp.toPx()
            val w = size.width - left - right
            val h = size.height - top - bottom
            fun X(minute: Long) = left + geo.x(minute) * w
            fun Y(v: Double) = top + (1f - geo.y(v)) * h

            geo.ticks.forEach { v ->
                drawLine(grid, Offset(left, Y(v)), Offset(left + w, Y(v)), 1f)
                val t = measurer.measure(fmt(v), label)
                drawText(t, topLeft = Offset(left - t.size.width - 6f, Y(v) - t.size.height / 2))
            }
            chart.band?.let { (lo, hi) ->
                val y1 = Y(minOf(hi, geo.yMax)); val y0 = Y(maxOf(lo, geo.yMin))
                drawRect(band, Offset(left, y1), Size(w, (y0 - y1).coerceAtLeast(0f)))
            }
            chart.refs.filter { it.value > geo.yMin && it.value < geo.yMax }.forEach { r ->
                drawLine(axis, Offset(left, Y(r.value)), Offset(left + w, Y(r.value)), 1.5f, pathEffect = PathEffect.dashPathEffect(floatArrayOf(8f, 6f)))
            }
            val sx = X(selected)
            drawLine(axis, Offset(sx, top), Offset(sx, top + h), 1f, pathEffect = PathEffect.dashPathEffect(floatArrayOf(6f, 6f)))
            chart.series.forEachIndexed { si, s ->
                val c = lineColors[si % lineColors.size]
                if (s.points.size > 1) {
                    val path = Path()
                    s.points.forEachIndexed { i, p -> if (i == 0) path.moveTo(X(p.minute), Y(p.value)) else path.lineTo(X(p.minute), Y(p.value)) }
                    drawPath(path, c, style = Stroke(width = 2.dp.toPx()))
                }
                val r = (if (dense) 2.5f else 4.5f).dp.toPx()
                s.points.forEach { p ->
                    val pc = if (p.out != 0) alert else c
                    val at = Offset(X(p.minute), Y(p.value))
                    drawCircle(surface, r + 1.5f.dp.toPx(), at)
                    drawCircle(pc, if (p.minute == selected) r + 1.dp.toPx() else r, at)
                    if (p.out != 0 && !dense) {
                        val g = measurer.measure(if (p.out > 0) "▲" else "▼", TextStyle(fontSize = 10.sp, color = alert))
                        drawText(g, topLeft = Offset(at.x - g.size.width / 2,
                            if (p.out > 0) at.y - 9.dp.toPx() - g.size.height else at.y + 6.dp.toPx()))
                    }
                }
            }
            val first = measurer.measure(axisLabel(geo.t0, geo.hours), label)
            drawText(first, topLeft = Offset(left, size.height - first.size.height))
            if (geo.times.size > 1) {
                val last = measurer.measure(axisLabel(geo.t1, geo.hours), label)
                drawText(last, topLeft = Offset(left + w - last.size.width, size.height - last.size.height))
            }
        }
    }
}

/** Every value of the tapped reading, so the chart can be read without guessing at the axis. */
@Composable
private fun SelectedReading(r: VitalReading, measure: VitalMeasure, unit: String) {
    val (value, lbl) = when (measure) {
        VitalMeasure.Bp -> "${r.systolic}/${r.diastolic} mmHg" to VitalLabels.bp[r.bpCategory]
        VitalMeasure.Pulse -> "${r.pulse} bpm" to VitalLabels.pulse[r.pulseLevel]
        VitalMeasure.Spo2 -> "${r.spo2}%" to VitalLabels.spo2[r.spo2Level]
        VitalMeasure.Temp -> formatTemp(r.temp(unit), unit) to VitalLabels.temp[r.tempLevel]
    }
    Column(Modifier.padding(top = 6.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(value, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            if (lbl != null) LevelBadge(lbl)
        }
        Text(
            listOfNotNull(
                formatWhen(r.takenAt),
                r.pulse?.takeIf { measure == VitalMeasure.Bp }?.let { "pulse $it" },
            ).joinToString(" · "),
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}

@Composable
private fun Legend(chart: VitalChart, lineColors: List<Color>, band: Color, axis: Color) {
    Row(Modifier.padding(top = 6.dp), horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
        if (chart.series.size > 1) chart.series.forEachIndexed { i, s -> Swatch(lineColors[i % lineColors.size], s.label, line = true) }
        if (chart.band != null) Swatch(band, "Normal range")
        chart.refs.firstOrNull()?.let { Swatch(axis, if (chart.measure == VitalMeasure.Bp) "130/80" else "Fever", line = true) }
    }
}

@Composable
private fun Swatch(color: Color, text: String, line: Boolean = false) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.width(14.dp).height(if (line) 3.dp else 10.dp).background(color))
        Box(Modifier.size(4.dp))
        Text(text, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}
