package com.medvault.android.data.health

import com.medvault.android.data.SyncReading
import java.security.MessageDigest
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter
import kotlin.math.roundToInt

/** A vital sign read from Health Connect, before it is summarized for the server. */
sealed interface HealthSample {
    val id: String
    val time: LocalDateTime
    val app: String?
    val device: String?

    data class BloodPressure(
        override val id: String, override val time: LocalDateTime, val systolic: Int, val diastolic: Int,
        val arm: String? = null, val position: String? = null,
        override val app: String? = null, override val device: String? = null,
    ) : HealthSample

    data class OxygenSaturation(
        override val id: String, override val time: LocalDateTime, val percent: Double,
        override val app: String? = null, override val device: String? = null,
    ) : HealthSample

    data class BodyTemperature(
        override val id: String, override val time: LocalDateTime, val celsius: Double, val site: String? = null,
        override val app: String? = null, override val device: String? = null,
    ) : HealthSample

    data class RestingHeartRate(
        override val id: String, override val time: LocalDateTime, val bpm: Int,
        override val app: String? = null, override val device: String? = null,
    ) : HealthSample
}

/**
 * Turns Health Connect samples into the readings the server keeps, the same way the server
 * summarizes an Apple Health export (server/app/vitalimport.py):
 *  - blood pressure and body temperature: every reading;
 *  - SpO2: each spot check when an app has [SPOT_SPO2_PER_DAY] or fewer in a day, else one daily
 *    average for that app (watches and rings measure all night);
 *  - resting heart rate: one daily value per app, merged into that day's average.
 */
object VitalsMapper {
    const val SPOT_SPO2_PER_DAY = 4
    private val MINUTE: DateTimeFormatter = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm")

    fun summarize(samples: List<HealthSample>): List<SyncReading> {
        val out = mutableListOf<SyncReading>()
        val spo2 = samples.filterIsInstance<HealthSample.OxygenSaturation>().groupBy { it.time.toLocalDate() to (it.app ?: "") }
        val rhr = samples.filterIsInstance<HealthSample.RestingHeartRate>().groupBy { it.time.toLocalDate() to (it.app ?: "") }
        samples.forEach { s ->
            when (s) {
                is HealthSample.BloodPressure -> if (s.systolic > s.diastolic) out += SyncReading(
                    externalId = s.id, takenAt = s.time.format(MINUTE), systolic = s.systolic, diastolic = s.diastolic,
                    arm = s.arm, position = s.position, app = s.app, device = s.device,
                )
                is HealthSample.BodyTemperature -> out += SyncReading(
                    externalId = s.id, takenAt = s.time.format(MINUTE), temp = (s.celsius * 100).roundToInt() / 100.0,
                    tempUnit = "C", tempSite = s.site, app = s.app, device = s.device,
                )
                else -> Unit
            }
        }
        val daily = linkedMapOf<Pair<java.time.LocalDate, String>, SyncReading>()
        fun day(key: Pair<java.time.LocalDate, String>, first: HealthSample) = daily.getOrPut(key) {
            SyncReading(
                externalId = "daily|${key.first}|${hash(key.second)}", takenAt = "${key.first}T00:00", kind = "daily",
                app = key.second.ifEmpty { null }, device = first.device,
            )
        }
        spo2.forEach { (key, list) ->
            if (list.size <= SPOT_SPO2_PER_DAY) {
                list.forEach { s ->
                    out += SyncReading(externalId = s.id, takenAt = s.time.format(MINUTE), spo2 = s.percent.roundToInt(), app = s.app, device = s.device)
                }
            } else {
                val v = list.map { it.percent }
                daily[key] = day(key, list.first()).copy(spo2 = v.average().roundToInt(), spo2Min = v.min().roundToInt(), spo2Samples = v.size)
            }
        }
        rhr.forEach { (key, list) ->
            daily[key] = day(key, list.first()).copy(pulse = list.map { it.bpm }.average().roundToInt())
        }
        out += daily.values
        return out.sortedBy { it.takenAt }
    }

    private fun hash(s: String): String =
        MessageDigest.getInstance("SHA-256").digest("health_connect|$s".toByteArray()).take(8).joinToString("") { "%02x".format(it) }

    /** Friendly names for the apps that most often write vitals to Health Connect. */
    private val APPS = mapOf(
        "com.sec.android.app.shealth" to "Samsung Health",
        "com.google.android.apps.fitness" to "Google Fit",
        "com.google.android.apps.healthdata" to "Health Connect",
        "com.fitbit.FitbitMobile" to "Fitbit",
        "com.google.android.apps.wear.companion" to "Pixel Watch",
        "com.garmin.android.apps.connectmobile" to "Garmin Connect",
        "com.ouraring.oura" to "Oura",
        "com.ultrahuman.android" to "Ultrahuman",
        "com.ringconn.android" to "RingConn",
        "com.withings.wiscale2" to "Withings",
        "jp.co.omron.healthcare.omron_connect" to "OMRON connect",
        "com.qardio.android" to "Qardio",
        "com.xiaomi.wearable" to "Mi Fitness",
        "com.huami.watch.hmwatchmanager" to "Zepp",
        "com.polar.beat" to "Polar Beat",
        "fi.polar.polarflow" to "Polar Flow",
        "com.whoop.android" to "WHOOP",
        "com.amazfit.watch" to "Amazfit",
    )

    fun appName(packageName: String?, label: String? = null): String? {
        if (packageName.isNullOrBlank()) return label
        return APPS[packageName] ?: label ?: packageName
    }
}
