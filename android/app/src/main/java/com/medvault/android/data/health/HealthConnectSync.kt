package com.medvault.android.data.health

import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.HealthConnectFeatures
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.records.BloodPressureRecord
import androidx.health.connect.client.records.BodyTemperatureMeasurementLocation
import androidx.health.connect.client.records.BodyTemperatureRecord
import androidx.health.connect.client.records.OxygenSaturationRecord
import androidx.health.connect.client.records.Record
import androidx.health.connect.client.records.RestingHeartRateRecord
import androidx.health.connect.client.records.metadata.Metadata
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import com.medvault.android.data.AppContainer
import com.medvault.android.data.VitalsSyncRequest
import com.medvault.android.data.VitalsSyncResult
import com.medvault.android.data.crypto.EncryptedPrefs
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.time.Instant
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.temporal.ChronoUnit
import kotlin.reflect.KClass

/** Which patient this phone's Health Connect data goes to, and how the last sync went. Kept encrypted. */
@Serializable
data class HealthSyncSettings(
    val patientId: String,
    val patientName: String,
    val auto: Boolean = true,
    val lastSyncMillis: Long? = null,
    val lastResult: String? = null,
    val lastError: String? = null,
)

/**
 * Reads blood pressure, SpO2, body temperature and resting heart rate from Health Connect and
 * sends them to the linked patient's Vitals. Everything that reaches Health Connect counts:
 * Samsung Health (Galaxy Watch, Galaxy Ring), Fitbit and Pixel Watch, Garmin Connect, Oura,
 * Ultrahuman, RingConn, Withings, OMRON connect and others.
 *
 * Read only: MedVault never writes to Health Connect. Nothing read is stored on the phone; it
 * goes straight to the server, which dedupes, so a sync can always be repeated safely.
 */
class HealthConnectSync(private val context: Context, private val container: AppContainer) {
    private val prefs = EncryptedPrefs(context, "health_sync")
    private val json = Json { ignoreUnknownKeys = true }

    private val _settings = MutableStateFlow(load())
    val settings: StateFlow<HealthSyncSettings?> = _settings.asStateFlow()

    private val _running = MutableStateFlow(false)
    val running: StateFlow<Boolean> = _running.asStateFlow()

    private fun load(): HealthSyncSettings? =
        prefs.getString(KEY)?.let { runCatching { json.decodeFromString(HealthSyncSettings.serializer(), it) }.getOrNull() }

    private fun save(s: HealthSyncSettings?) {
        prefs.putString(KEY, s?.let { json.encodeToString(HealthSyncSettings.serializer(), it) })
        _settings.value = s
    }

    fun link(patientId: String, patientName: String) {
        val cur = _settings.value
        // Another patient starts over: their record has none of this phone's history yet.
        save(if (cur?.patientId == patientId) cur.copy(patientName = patientName) else HealthSyncSettings(patientId, patientName))
        HealthSyncWorker.schedule(context, _settings.value?.auto == true)
    }

    fun setAuto(on: Boolean) {
        _settings.value?.let { save(it.copy(auto = on)) }
        HealthSyncWorker.schedule(context, on)
    }

    /** Stops syncing. Readings already sent stay in the patient's record. */
    fun unlink() {
        save(null)
        HealthSyncWorker.schedule(context, false)
    }

    /** On sign-out: the next account may be someone else's vault. */
    fun clear() = unlink()

    fun status(): Int = HealthConnectClient.getSdkStatus(context, PROVIDER)

    val available: Boolean get() = status() == HealthConnectClient.SDK_AVAILABLE

    private val client: HealthConnectClient get() = HealthConnectClient.getOrCreate(context)

    /** The read permissions to ask for; history and background only where Health Connect supports them. */
    suspend fun wantedPermissions(): Set<String> {
        val out = READ.toMutableSet()
        val features = client.features
        if (features.getFeatureStatus(HealthConnectFeatures.FEATURE_READ_HEALTH_DATA_HISTORY) == HealthConnectFeatures.FEATURE_STATUS_AVAILABLE) {
            out += HealthPermission.PERMISSION_READ_HEALTH_DATA_HISTORY
        }
        if (features.getFeatureStatus(HealthConnectFeatures.FEATURE_READ_HEALTH_DATA_IN_BACKGROUND) == HealthConnectFeatures.FEATURE_STATUS_AVAILABLE) {
            out += HealthPermission.PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
        }
        return out
    }

    suspend fun grantedPermissions(): Set<String> = client.permissionController.getGrantedPermissions()

    suspend fun canSyncInBackground(): Boolean = HealthPermission.PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND in grantedPermissions()

    /**
     * Reads the last [days] days (the first sync: up to a year where history access is granted,
     * else the 30 days Health Connect allows) and sends them. Later syncs re-read from two days
     * before the last one, so daily averages that grew overnight are brought up to date.
     */
    suspend fun syncNow(fullHistory: Boolean = false): Result<VitalsSyncResult> {
        val s = _settings.value ?: return Result.failure(IllegalStateException("Choose a patient to sync to first"))
        if (!available) return Result.failure(IllegalStateException("Health Connect isn't available on this phone"))
        if (_running.value) return Result.failure(IllegalStateException("A sync is already running"))
        _running.value = true
        try {
            val granted = grantedPermissions()
            if (granted.intersect(READ).isEmpty()) return fail(s, "Allow MedVault to read your vitals in Health Connect first")
            val now = Instant.now()
            val history = HealthPermission.PERMISSION_READ_HEALTH_DATA_HISTORY in granted
            val start = when {
                !fullHistory && s.lastSyncMillis != null -> Instant.ofEpochMilli(s.lastSyncMillis).minus(2, ChronoUnit.DAYS)
                history -> now.minus(365, ChronoUnit.DAYS)
                else -> now.minus(30, ChronoUnit.DAYS)
            }
            val filter = TimeRangeFilter.between(start, now)
            val samples = mutableListOf<HealthSample>()
            if (READ_BP in granted) read(BloodPressureRecord::class, filter).forEach { r ->
                samples += HealthSample.BloodPressure(
                    r.metadata.id, local(r.time, r.zoneOffset), r.systolic.inMillimetersOfMercury.toInt(), r.diastolic.inMillimetersOfMercury.toInt(),
                    arm = arm(r.measurementLocation), position = position(r.bodyPosition), app = app(r.metadata), device = device(r.metadata),
                )
            }
            if (READ_SPO2 in granted) read(OxygenSaturationRecord::class, filter).forEach { r ->
                if (r.percentage.value in 50.0..100.0) samples += HealthSample.OxygenSaturation(
                    r.metadata.id, local(r.time, r.zoneOffset), r.percentage.value, app(r.metadata), device(r.metadata),
                )
            }
            if (READ_TEMP in granted) read(BodyTemperatureRecord::class, filter).forEach { r ->
                // Wrist and finger readings from watches and rings are skin temperature, not body temperature.
                if (r.measurementLocation in SKIN) return@forEach
                samples += HealthSample.BodyTemperature(
                    r.metadata.id, local(r.time, r.zoneOffset), r.temperature.inCelsius, site(r.measurementLocation), app(r.metadata), device(r.metadata),
                )
            }
            if (READ_RHR in granted) read(RestingHeartRateRecord::class, filter).forEach { r ->
                if (r.beatsPerMinute in 20..250) samples += HealthSample.RestingHeartRate(
                    r.metadata.id, local(r.time, r.zoneOffset), r.beatsPerMinute.toInt(), app(r.metadata), device(r.metadata),
                )
            }
            val readings = VitalsMapper.summarize(samples)
            var total = VitalsSyncResult()
            for (batch in readings.chunked(BATCH)) {
                val r = container.call { it.syncVitals(s.patientId, VitalsSyncRequest("health_connect", batch)) }
                    .getOrElse { return fail(s, it.message ?: "The server couldn't be reached") }
                total = VitalsSyncResult(
                    total.added + r.added, total.updated + r.updated, total.unchanged + r.unchanged,
                    total.duplicate + r.duplicate, total.ignored + r.ignored, total.invalid + r.invalid,
                )
            }
            val msg = when {
                readings.isEmpty() -> "No new vitals in Health Connect"
                total.added + total.updated == 0 -> "Up to date"
                else -> listOfNotNull(
                    total.added.takeIf { it > 0 }?.let { "$it new" },
                    total.updated.takeIf { it > 0 }?.let { "$it updated" },
                ).joinToString(", ") + if (total.added + total.updated == 1) " reading" else " readings"
            }
            _settings.value?.let { save(it.copy(lastSyncMillis = now.toEpochMilli(), lastResult = msg, lastError = null)) }
            return Result.success(total)
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: SecurityException) {
            return fail(s, "Health Connect permission was taken away; allow it again")
        } catch (e: Exception) {
            return fail(s, e.message ?: "Sync failed")
        } finally {
            _running.value = false
        }
    }

    private fun fail(s: HealthSyncSettings, msg: String): Result<VitalsSyncResult> {
        _settings.value?.takeIf { it.patientId == s.patientId }?.let { save(it.copy(lastError = msg)) }
        return Result.failure(IllegalStateException(msg))
    }

    private suspend fun <T : Record> read(type: KClass<T>, filter: TimeRangeFilter): List<T> {
        val out = mutableListOf<T>()
        var token: String? = null
        do {
            val page = client.readRecords(ReadRecordsRequest(type, filter, pageSize = 1000, pageToken = token))
            out += page.records
            token = page.pageToken
        } while (!token.isNullOrEmpty() && out.size < MAX_RECORDS)
        return out
    }

    private fun local(time: Instant, offset: ZoneOffset?): LocalDateTime =
        LocalDateTime.ofInstant(time, offset ?: ZoneId.systemDefault())

    private val labels = mutableMapOf<String, String?>()

    private fun app(m: Metadata): String? {
        val pkg = m.dataOrigin.packageName
        val label = labels.getOrPut(pkg) {
            runCatching {
                val pm = context.packageManager
                val info = if (Build.VERSION.SDK_INT >= 33) pm.getApplicationInfo(pkg, PackageManager.ApplicationInfoFlags.of(0))
                else @Suppress("DEPRECATION") pm.getApplicationInfo(pkg, 0)
                pm.getApplicationLabel(info).toString()
            }.getOrNull()
        }
        return VitalsMapper.appName(pkg, label)
    }

    private fun device(m: Metadata): String? =
        m.device?.let { d -> listOfNotNull(d.manufacturer, d.model).joinToString(" ").ifBlank { null } }?.take(120)

    private fun arm(loc: Int): String? = when (loc) {
        BloodPressureRecord.MEASUREMENT_LOCATION_LEFT_UPPER_ARM -> "left"
        BloodPressureRecord.MEASUREMENT_LOCATION_RIGHT_UPPER_ARM -> "right"
        BloodPressureRecord.MEASUREMENT_LOCATION_LEFT_WRIST, BloodPressureRecord.MEASUREMENT_LOCATION_RIGHT_WRIST -> "wrist"
        else -> null
    }

    private fun position(p: Int): String? = when (p) {
        BloodPressureRecord.BODY_POSITION_SITTING_DOWN -> "sitting"
        BloodPressureRecord.BODY_POSITION_STANDING_UP -> "standing"
        BloodPressureRecord.BODY_POSITION_LYING_DOWN, BloodPressureRecord.BODY_POSITION_RECLINING -> "lying"
        else -> null
    }

    private fun site(loc: Int): String? = when (loc) {
        BodyTemperatureMeasurementLocation.MEASUREMENT_LOCATION_MOUTH -> "oral"
        BodyTemperatureMeasurementLocation.MEASUREMENT_LOCATION_EAR -> "ear"
        BodyTemperatureMeasurementLocation.MEASUREMENT_LOCATION_FOREHEAD,
        BodyTemperatureMeasurementLocation.MEASUREMENT_LOCATION_TEMPORAL_ARTERY -> "forehead"
        BodyTemperatureMeasurementLocation.MEASUREMENT_LOCATION_ARMPIT -> "armpit"
        BodyTemperatureMeasurementLocation.MEASUREMENT_LOCATION_RECTUM -> "rectal"
        else -> null
    }

    companion object {
        const val PROVIDER = "com.google.android.apps.healthdata"
        private const val KEY = "settings"
        private const val BATCH = 1000
        private const val MAX_RECORDS = 200_000
        val READ_BP = HealthPermission.getReadPermission(BloodPressureRecord::class)
        val READ_SPO2 = HealthPermission.getReadPermission(OxygenSaturationRecord::class)
        val READ_TEMP = HealthPermission.getReadPermission(BodyTemperatureRecord::class)
        val READ_RHR = HealthPermission.getReadPermission(RestingHeartRateRecord::class)
        val READ = setOf(READ_BP, READ_SPO2, READ_TEMP, READ_RHR)
        const val BACKGROUND = HealthPermission.PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND
        private val SKIN = setOf(
            BodyTemperatureMeasurementLocation.MEASUREMENT_LOCATION_WRIST,
            BodyTemperatureMeasurementLocation.MEASUREMENT_LOCATION_FINGER,
        )
    }
}
