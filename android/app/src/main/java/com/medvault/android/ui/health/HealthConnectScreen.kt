package com.medvault.android.ui.health

import android.content.Intent
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Sync
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.PermissionController
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.medvault.android.data.AppContainer
import com.medvault.android.data.health.HealthConnectSync
import kotlinx.coroutines.launch
import java.text.DateFormat
import java.util.Date

/** Links this phone's Health Connect data to one patient's Vitals, and syncs it. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun HealthConnectScreen(container: AppContainer, patientId: String, patientName: String, onBack: () -> Unit) {
    val sync = container.healthSync
    val context = LocalContext.current
    val settings by sync.settings.collectAsStateWithLifecycle()
    val running by sync.running.collectAsStateWithLifecycle()
    val scope = rememberCoroutineScope()
    var status by remember { mutableIntStateOf(sync.status()) }
    var granted by remember { mutableStateOf<Set<String>>(emptySet()) }
    var wanted by remember { mutableStateOf<Set<String>>(HealthConnectSync.READ) }
    var message by remember { mutableStateOf<String?>(null) }
    val linkedHere = settings?.patientId == patientId

    suspend fun refresh() {
        status = sync.status()
        if (status == HealthConnectClient.SDK_AVAILABLE) {
            granted = runCatching { sync.grantedPermissions() }.getOrDefault(emptySet())
            wanted = runCatching { sync.wantedPermissions() }.getOrDefault(HealthConnectSync.READ)
        }
    }
    LaunchedEffect(Unit) { refresh() }

    val askPermissions = rememberLauncherForActivityResult(PermissionController.createRequestPermissionResultContract()) { result ->
        granted = result
        if (result.intersect(HealthConnectSync.READ).isNotEmpty()) {
            if (!linkedHere) sync.link(patientId, patientName)
            scope.launch { message = sync.syncNow().fold({ null }, { it.message }) }
        } else {
            message = "MedVault can't read anything until you allow at least one kind of reading."
        }
    }
    val canRead = granted.intersect(HealthConnectSync.READ).isNotEmpty()

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Health Connect") },
                navigationIcon = { IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, "Back") } },
            )
        },
    ) { padding ->
        Column(
            Modifier.fillMaxSize().padding(padding).verticalScroll(rememberScrollState()).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Text(
                "Bring blood pressure, blood oxygen (SpO2), body temperature and resting heart rate from your watch, ring, " +
                    "cuff or health apps into $patientName's Vitals.",
                style = MaterialTheme.typography.bodyLarge,
            )
            when (status) {
                HealthConnectClient.SDK_AVAILABLE -> Unit
                HealthConnectClient.SDK_UNAVAILABLE_PROVIDER_UPDATE_REQUIRED -> {
                    Card(Modifier.fillMaxWidth()) {
                        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text("Health Connect needs to be installed or updated", style = MaterialTheme.typography.titleMedium)
                            Button(onClick = {
                                container.appLock.expectExternalTrip()
                                runCatching {
                                    context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(
                                        "market://details?id=${HealthConnectSync.PROVIDER}&url=healthconnect%3A%2F%2Fonboarding",
                                    )).setPackage("com.android.vending"))
                                }
                            }) { Text("Open Play Store") }
                            TextButton(onClick = { scope.launch { refresh() } }) { Text("Check again") }
                        }
                    }
                    return@Column
                }
                else -> {
                    Text("Health Connect isn't available on this phone (it needs Android 9 or newer).", color = MaterialTheme.colorScheme.error)
                    return@Column
                }
            }

            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    when {
                        settings == null -> Text("Not syncing yet", style = MaterialTheme.typography.titleMedium)
                        linkedHere -> Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Default.CheckCircle, null, tint = MaterialTheme.colorScheme.primary)
                            Spacer(Modifier.width(8.dp))
                            Text("Syncing to $patientName", style = MaterialTheme.typography.titleMedium)
                        }
                        else -> Text(
                            "This phone syncs to ${settings?.patientName}. A phone syncs to one patient; switching sends this phone's data to $patientName from now on.",
                            style = MaterialTheme.typography.bodyMedium,
                        )
                    }
                    if (linkedHere) {
                        settings?.lastSyncMillis?.let {
                            Text(
                                "Last sync ${DateFormat.getDateTimeInstance(DateFormat.MEDIUM, DateFormat.SHORT).format(Date(it))}" +
                                    (settings?.lastResult?.let { r -> ": $r" } ?: ""),
                                style = MaterialTheme.typography.bodyMedium,
                            )
                        }
                        settings?.lastError?.let { err ->
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Icon(Icons.Default.Warning, null, tint = MaterialTheme.colorScheme.error, modifier = Modifier.size(18.dp))
                                Spacer(Modifier.width(6.dp))
                                Text(err, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodyMedium)
                            }
                        }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                        if (!canRead || (granted != wanted && !granted.containsAll(wanted))) {
                            Button(onClick = {
                                container.appLock.expectExternalTrip()
                                askPermissions.launch(wanted)
                            }) { Text(if (canRead) "Allow more" else "Allow access") }
                        }
                        if (canRead) {
                            Button(
                                enabled = !running,
                                onClick = {
                                    if (!linkedHere) sync.link(patientId, patientName)
                                    scope.launch { message = sync.syncNow().fold({ null }, { it.message }) }
                                },
                            ) {
                                if (running) CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                                else Icon(Icons.Default.Sync, null)
                                Spacer(Modifier.width(8.dp))
                                Text(if (linkedHere) "Sync now" else "Sync to $patientName")
                            }
                        }
                    }
                    message?.let { Text(it, color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodyMedium) }
                }
            }

            if (linkedHere) {
                Card(Modifier.fillMaxWidth()) {
                    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text("Sync automatically", style = MaterialTheme.typography.titleMedium)
                                Text(
                                    if (HealthConnectSync.BACKGROUND in granted) "When you open MedVault, and every few hours in the background."
                                    else "When you open MedVault. Allow background access in Health Connect to sync while the app is closed.",
                                    style = MaterialTheme.typography.bodySmall,
                                )
                            }
                            Switch(checked = settings?.auto == true, onCheckedChange = { sync.setAuto(it) })
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedButton(enabled = !running, onClick = {
                                scope.launch { message = sync.syncNow(fullHistory = true).fold({ null }, { it.message }) }
                            }) { Text("Sync full history") }
                            TextButton(onClick = { sync.unlink(); message = null }) { Text("Stop syncing") }
                        }
                    }
                }
            }

            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("What is synced", style = MaterialTheme.typography.titleSmall)
                Text(
                    "Anything your apps share with Health Connect: Samsung Health (Galaxy Watch, Galaxy Ring), Fitbit and Pixel Watch, " +
                        "Garmin Connect, Oura, Ultrahuman, RingConn, Withings, OMRON connect and others. Each app decides what it shares; " +
                        "turn sharing on in that app's settings.",
                    style = MaterialTheme.typography.bodySmall,
                )
                Text(
                    "Every blood pressure and body temperature reading is kept. Watches and rings that measure SpO2 all night become one " +
                        "daily average (with the lowest value); resting heart rate is kept once a day. Skin temperature from rings and watches " +
                        "is left out, since it is a change from your baseline, not a body temperature. Syncing again never adds a reading twice, " +
                        "and readings you delete in MedVault stay deleted.",
                    style = MaterialTheme.typography.bodySmall,
                )
                Text(
                    "MedVault only reads from Health Connect and never writes to it. Readings go straight to your server and are not stored on this phone.",
                    style = MaterialTheme.typography.bodySmall,
                )
                TextButton(onClick = {
                    container.appLock.expectExternalTrip()
                    runCatching { context.startActivity(Intent(HealthConnectClient.ACTION_HEALTH_CONNECT_SETTINGS)) }
                }) { Text("Open Health Connect settings") }
            }
        }
    }
}
