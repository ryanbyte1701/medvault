package com.medvault.android.ui.vitals

import android.content.ActivityNotFoundException
import android.content.Intent
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.MonitorHeart
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.medvault.android.data.AppContainer
import com.medvault.android.data.VitalInput
import com.medvault.android.data.VitalReading
import com.medvault.android.data.VitalsOverview
import com.medvault.android.data.crypto.FileVault
import com.medvault.android.data.crypto.SecureFileProvider
import com.medvault.android.ui.components.EmptyState
import com.medvault.android.ui.components.Loadable
import com.medvault.android.ui.components.userMessage
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.LocalDateTime

class VitalsViewModel(private val container: AppContainer, private val patientId: String) : ViewModel() {
    private val _state = MutableStateFlow<Loadable<VitalsOverview>>(Loadable.Loading)
    val state = _state.asStateFlow()

    /** °C or °F picked on this device; null until picked (then [unitFor] decides). */
    private val _savedUnit = MutableStateFlow(container.vitalsPrefs.getString(UNIT_KEY))
    val savedUnit = _savedUnit.asStateFlow()
    val messages = Channel<String>(Channel.BUFFERED)

    fun load() {
        if (_state.value !is Loadable.Loaded) _state.value = Loadable.Loading
        viewModelScope.launch {
            container.call { it.vitals(patientId) }
                .onSuccess { _state.value = Loadable.Loaded(it) }
                .onFailure { _state.value = Loadable.Failed(it.userMessage()) }
        }
    }

    fun setUnit(unit: String) {
        container.vitalsPrefs.putString(UNIT_KEY, unit)
        _savedUnit.value = unit
    }

    /** Adds a reading, or replaces [existing] with [input]. */
    suspend fun save(existing: VitalReading?, input: VitalInput): Result<VitalReading> =
        container.call { api -> if (existing == null) api.createVital(patientId, input) else api.updateVital(existing.id, input) }
            .onSuccess { load(); messages.trySend(if (existing == null) "Reading added" else "Reading saved") }

    suspend fun delete(reading: VitalReading): Result<Unit> =
        container.call { it.deleteVital(reading.id) }.onSuccess { load(); messages.trySend("Reading deleted") }

    /** Downloads the CSV into the encrypted vault and returns a link another app can read. */
    suspend fun exportCsv(patientName: String): Result<android.net.Uri> = container.call { api ->
        withContext(Dispatchers.IO) { container.vault.pruneShared(maxAgeMillis = 60 * 60_000L) }
        var entry: FileVault.Entry? = null
        api.exportVitalsCsv(patientId) { input -> entry = container.vault.store(input) }
        val safe = patientName.replace(Regex("[^A-Za-z0-9]+"), "-").trim('-').ifEmpty { "patient" }
        SecureFileProvider.share(container.context, entry!!, "$safe-vitals.csv", "text/csv")
    }

    companion object {
        private const val UNIT_KEY = "temp_unit"
    }
}

/** The unit temperatures show in, for this overview. */
fun unitFor(saved: String?, o: VitalsOverview): String = defaultTempUnit(saved, o.latest.temp)

/** The server's "now" (readings are in its local time), else this phone's. */
fun nowOf(o: VitalsOverview): LocalDateTime = parseTaken(o.now) ?: LocalDateTime.now()

/** Exports a patient's vitals as CSV and offers it to another app (Files, Drive, email…). */
fun exportVitals(
    context: android.content.Context,
    container: AppContainer,
    vm: VitalsViewModel,
    patientName: String,
    scope: kotlinx.coroutines.CoroutineScope,
    snackbar: SnackbarHostState,
) {
    scope.launch {
        vm.exportCsv(patientName).onSuccess { uri ->
            val send = Intent(Intent.ACTION_SEND).setType("text/csv").putExtra(Intent.EXTRA_STREAM, uri)
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            try {
                container.appLock.expectExternalTrip()
                context.startActivity(Intent.createChooser(send, "Export vitals"))
            } catch (e: ActivityNotFoundException) {
                snackbar.showSnackbar("No app can take a CSV file")
            }
        }.onFailure { snackbar.showSnackbar("Export failed: ${it.userMessage()}") }
    }
}

private const val SHOW_FIRST = 40

/**
 * The Vitals tab of a patient record: what is out of range, the latest of each measure with
 * its label, a chart per measure over a chosen time range, and every reading (tap to edit).
 * The add button lives in [com.medvault.android.ui.patients.PatientDetailScreen].
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun VitalsTabContent(
    o: VitalsOverview,
    unit: String,
    onUnit: (String) -> Unit,
    onEdit: (VitalReading) -> Unit,
) {
    var range by rememberSaveable { mutableStateOf(VitalRange.Quarter) }
    var showAll by rememberSaveable { mutableStateOf(false) }
    val rs = o.readings
    if (rs.isEmpty()) {
        EmptyState("No vitals recorded yet. Add blood pressure from a home cuff, oxygen from a pulse oximeter or a temperature, and see how they change over time.")
        return
    }
    val now = nowOf(o)
    LazyColumn(contentPadding = PaddingValues(bottom = 96.dp)) {
        item {
            Row(Modifier.fillMaxWidth().padding(16.dp, 12.dp, 16.dp, 4.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(
                    "${rs.size} ${if (rs.size == 1) "reading" else "readings"} · last ${formatWhen(rs.first().takenAt)}",
                    Modifier.weight(1f),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                SingleChoiceSegmentedButtonRow(Modifier.semantics { contentDescription = "Temperature unit" }) {
                    listOf("F", "C").forEachIndexed { i, u ->
                        SegmentedButton(
                            selected = unit == u,
                            onClick = { onUnit(u) },
                            shape = SegmentedButtonDefaults.itemShape(i, 2),
                            icon = {},
                        ) { Text("°$u") }
                    }
                }
            }
        }
        if (o.alerts.isNotEmpty()) item {
            Card(
                Modifier.fillMaxWidth().padding(16.dp, 8.dp),
                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer),
            ) {
                Row(Modifier.padding(16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Icon(Icons.Default.Warning, null, tint = MaterialTheme.colorScheme.onErrorContainer)
                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text("Latest out of range: ${o.alerts.joinToString(", ")}.", fontWeight = FontWeight.SemiBold,
                            color = MaterialTheme.colorScheme.onErrorContainer)
                        Text("One reading is not a diagnosis; take it again, and call your doctor if it stays out of range or you feel unwell.",
                            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onErrorContainer)
                    }
                }
            }
        }
        item { Tiles(o, unit) }
        item { SectionTitle("Over time") }
        item {
            LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                items(VitalRange.entries) { r ->
                    FilterChip(selected = r == range, onClick = { range = r }, label = { Text(r.label) })
                }
            }
        }
        val charts = vitalCharts(inRange(rs, range, now), unit)
        items(charts, key = { "chart-" + it.measure.name }) { c ->
            Card(Modifier.fillMaxWidth().padding(16.dp, 6.dp)) {
                Column(Modifier.padding(12.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(c.measure.title, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
                        Text("  ${c.unit}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    if (c.isEmpty) {
                        Text(
                            "No ${c.measure.title.lowercase().replace("spo2", "SpO2")} readings ${if (range == VitalRange.All) "yet" else "in this time range"}.",
                            Modifier.padding(vertical = 12.dp),
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    } else {
                        VitalChartView(c, unit)
                    }
                }
            }
        }
        item { SectionTitle("All readings") }
        val shown = if (showAll) rs else rs.take(SHOW_FIRST)
        items(shown, key = { it.id }) { r -> ReadingRow(r, unit) { onEdit(r) } }
        if (!showAll && rs.size > SHOW_FIRST) item {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.Center) {
                TextButton(onClick = { showAll = true }) { Text("Show all ${rs.size} readings") }
            }
        }
        item {
            Text(
                "Ranges are for adults at rest. Blood pressure: ${VitalLabels.RANGES_BP} (American Heart Association, 2025). " +
                    "SpO2: ${VitalLabels.RANGES_SPO2}. Temperature: ${VitalLabels.RANGES_TEMP}. Pulse: ${VitalLabels.RANGES_PULSE}. " +
                    "Your doctor may set different targets for you.",
                Modifier.padding(16.dp),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

@Composable
private fun Tiles(o: VitalsOverview, unit: String) {
    val l = o.latest
    val a = o.avg30
    Column(Modifier.padding(horizontal = 12.dp, vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Tile(
                Modifier.weight(1f), "Blood pressure", l.bp?.let { "${it.systolic}/${it.diastolic}" }, "mmHg",
                VitalLabels.bp[l.bp?.bpCategory], l.bp,
                if (a.bpCount > 1 && a.systolic != null && a.diastolic != null) "30-day average ${Math.round(a.systolic)}/${Math.round(a.diastolic)}" else null,
            )
            Tile(Modifier.weight(1f), "Pulse", l.pulse?.pulse?.toString(), "bpm", VitalLabels.pulse[l.pulse?.pulseLevel], l.pulse)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Tile(Modifier.weight(1f), "SpO2 (oxygen)", l.spo2?.spo2?.toString(), "%", VitalLabels.spo2[l.spo2?.spo2Level], l.spo2)
            Tile(
                Modifier.weight(1f), "Temperature", l.temp?.temp(unit)?.let(::oneDecimal), "°$unit",
                VitalLabels.temp[l.temp?.tempLevel], l.temp, l.temp?.tempSite?.let { VitalLabels.tempSites[it] },
            )
        }
    }
}

@Composable
private fun Tile(modifier: Modifier, title: String, value: String?, unit: String, label: VitalLabel?, r: VitalReading?, extra: String? = null) {
    Card(modifier) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(title, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            if (r == null || value == null) {
                Text("–", style = MaterialTheme.typography.headlineSmall)
                Text("No reading yet", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            } else {
                Row(verticalAlignment = Alignment.Bottom) {
                    Text(value, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.SemiBold)
                    Text(" $unit", Modifier.padding(bottom = 3.dp), style = MaterialTheme.typography.bodySmall)
                }
                if (label != null) LevelBadge(label)
                Text(listOfNotNull(formatWhen(r.takenAt), extra).joinToString(" · "),
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}

/** A range label: its word, ▲/▼ when out of range, and a tone color (never color alone). */
@Composable
fun LevelBadge(label: VitalLabel) {
    val (bg, fg) = toneColors(label.tone)
    Surface(color = bg, contentColor = fg, shape = MaterialTheme.shapes.small) {
        Text(
            listOf(label.glyph, label.text).filter { it.isNotEmpty() }.joinToString(" "),
            Modifier.padding(horizontal = 6.dp, vertical = 2.dp),
            style = MaterialTheme.typography.labelSmall,
        )
    }
}

@Composable
internal fun toneColors(tone: Tone): Pair<Color, Color> = with(MaterialTheme.colorScheme) {
    when (tone) {
        Tone.Ok -> secondaryContainer to onSecondaryContainer
        Tone.Warn -> tertiaryContainer to onTertiaryContainer
        Tone.Err -> errorContainer to onErrorContainer
    }
}

@Composable
private fun ReadingRow(r: VitalReading, unit: String, onClick: () -> Unit) {
    ListItem(
        leadingContent = { Icon(Icons.Default.MonitorHeart, null) },
        overlineContent = { Text(if (r.kind == "daily") "${formatWhen(r.takenAt).substringBeforeLast(' ')} · daily average" else formatWhen(r.takenAt)) },
        headlineContent = {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                if (r.hasBp) MeasureLine("${r.systolic}/${r.diastolic} mmHg", VitalLabels.bp[r.bpCategory])
                val others = listOfNotNull(
                    r.pulse?.let { (if (r.kind == "daily") "Resting pulse $it bpm" else "Pulse $it bpm") to VitalLabels.pulse[r.pulseLevel].takeIf { r.pulseLevel != "normal" } },
                    r.spo2?.let { "SpO2 $it%${r.spo2Min?.let { m -> " (lowest $m%)" } ?: ""}" to VitalLabels.spo2[r.spo2Level].takeIf { r.spo2Level != "normal" } },
                    r.temp(unit)?.let { formatTemp(it, unit) to VitalLabels.temp[r.tempLevel].takeIf { r.tempLevel != "normal" } },
                )
                others.forEach { (text, label) -> MeasureLine(text, label) }
            }
        },
        supportingContent = {
            val details = listOfNotNull(
                listOfNotNull(VitalLabels.arms[r.arm], VitalLabels.positions[r.position]).joinToString(" · ").ifEmpty { null },
                r.tempSite?.let { VitalLabels.tempSites[it] }?.let { "Temperature: $it" },
                sourceLine(r), r.device?.takeIf { r.app?.contains(it) != true }, r.notes,
            )
            if (details.isNotEmpty()) Text(details.joinToString("\n"))
        },
        modifier = Modifier.clickable(onClickLabel = "Edit reading", onClick = onClick),
    )
    HorizontalDivider()
}

@Composable
private fun MeasureLine(text: String, label: VitalLabel?) {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(text, fontWeight = FontWeight.SemiBold)
        if (label != null) {
            Spacer(Modifier.width(6.dp))
            LevelBadge(label)
        }
    }
}

@Composable
internal fun SectionTitle(text: String) {
    Text(
        text,
        Modifier.padding(start = 16.dp, end = 16.dp, top = 20.dp, bottom = 6.dp),
        style = MaterialTheme.typography.titleSmall,
        color = MaterialTheme.colorScheme.primary,
    )
}

private val SOURCE_NAMES = mapOf(
    "health_connect" to "Health Connect",
    "healthkit" to "Apple Health",
    "apple_health_export" to "Apple Health",
    "csv" to "CSV file",
    "other" to "another app",
)

/** "Oura via Health Connect" for an imported reading; null for one typed in. */
internal fun sourceLine(r: VitalReading): String? {
    val via = SOURCE_NAMES[r.source ?: return null] ?: return null
    return if (r.app != null && r.app != via) "${r.app} via $via" else via
}
