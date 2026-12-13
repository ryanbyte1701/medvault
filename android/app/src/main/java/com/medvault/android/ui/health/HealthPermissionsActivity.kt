package com.medvault.android.ui.health

import android.os.Bundle
import android.view.WindowManager
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.medvault.android.MedVaultApp
import com.medvault.android.ui.theme.MedVaultTheme

/**
 * What MedVault does with Health Connect data, shown from Health Connect's permission screen.
 * Static text only: no patient data, nothing to tap but Close.
 */
class HealthPermissionsActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        window.setFlags(WindowManager.LayoutParams.FLAG_SECURE, WindowManager.LayoutParams.FLAG_SECURE)
        super.onCreate(savedInstanceState)
        val theme = (application as MedVaultApp).container.theme
        setContent {
            val settings by theme.settings.collectAsStateWithLifecycle()
            MedVaultTheme(settings) {
                Surface(Modifier.fillMaxSize()) {
                    Column(
                        Modifier.systemBarsPadding().verticalScroll(rememberScrollState()).padding(20.dp),
                        verticalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        Text("How MedVault uses Health Connect", style = MaterialTheme.typography.headlineSmall)
                        Text(
                            "MedVault reads blood pressure, blood oxygen (SpO2), body temperature and resting heart rate from Health Connect " +
                                "and sends them to the Vitals tab of the patient you chose, on your own MedVault server.",
                        )
                        Text(
                            "It only reads. It never writes to Health Connect, never shares the data with anyone else, and keeps no copy on the phone. " +
                                "On the server, readings are encrypted with your vault's key like the rest of the record.",
                        )
                        Text(
                            "History access lets the first sync bring in up to a year of readings. Background access lets MedVault sync every few " +
                                "hours while closed; without it, syncing happens when you open the app.",
                        )
                        Text("Turn access off any time in Health Connect, or choose Stop syncing in MedVault.")
                        TextButton(onClick = { finish() }) { Text("Close") }
                    }
                }
            }
        }
    }
}
