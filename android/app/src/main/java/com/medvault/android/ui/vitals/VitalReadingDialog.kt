package com.medvault.android.ui.vitals

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowDropDown
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.medvault.android.data.VitalInput
import com.medvault.android.ui.components.GuardDialogTouches
import com.medvault.android.ui.components.userMessage
import kotlinx.coroutines.launch

/**
 * Add or edit one reading: fill in what was measured, the rest stays empty. Simple checks
 * happen here; the server checks plausible ranges and says what is wrong.
 */
@Composable
fun VitalReadingDialog(
    initial: VitalForm,
    editing: Boolean,
    onDismiss: () -> Unit,
    onSave: suspend (VitalInput) -> Result<Unit>,
    onDelete: (suspend () -> Result<Unit>)? = null,
) {
    // Saveable, so a rotation keeps what was typed.
    var takenAt by rememberSaveable { mutableStateOf(initial.takenAt.replace('T', ' ')) }
    var systolic by rememberSaveable { mutableStateOf(initial.systolic) }
    var diastolic by rememberSaveable { mutableStateOf(initial.diastolic) }
    var pulse by rememberSaveable { mutableStateOf(initial.pulse) }
    var spo2 by rememberSaveable { mutableStateOf(initial.spo2) }
    var temp by rememberSaveable { mutableStateOf(initial.temp) }
    var tempUnit by rememberSaveable { mutableStateOf(initial.tempUnit) }
    var tempSite by rememberSaveable { mutableStateOf(initial.tempSite) }
    var arm by rememberSaveable { mutableStateOf(initial.arm) }
    var position by rememberSaveable { mutableStateOf(initial.position) }
    var notes by rememberSaveable { mutableStateOf(initial.notes) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var confirmDelete by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val num = KeyboardOptions(keyboardType = KeyboardType.Number)

    fun form() = VitalForm(takenAt, systolic, diastolic, pulse, spo2, temp, tempUnit, tempSite, arm, position, notes, initial.device)

    AlertDialog(
        onDismissRequest = { if (!busy) onDismiss() },
        title = { GuardDialogTouches(); Text(if (editing) "Edit reading" else "Add a reading") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(takenAt, { takenAt = it }, label = { Text("When (YYYY-MM-DD HH:MM)") }, singleLine = true,
                    modifier = Modifier.fillMaxWidth())
                Text("Blood pressure", style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.primary)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(systolic, { systolic = it }, label = { Text("Top") }, placeholder = { Text("120") },
                        singleLine = true, keyboardOptions = num, modifier = Modifier.weight(1f))
                    OutlinedTextField(diastolic, { diastolic = it }, label = { Text("Bottom") }, placeholder = { Text("80") },
                        singleLine = true, keyboardOptions = num, modifier = Modifier.weight(1f))
                    OutlinedTextField(pulse, { pulse = it }, label = { Text("Pulse") }, placeholder = { Text("70") },
                        singleLine = true, keyboardOptions = num, modifier = Modifier.weight(1f))
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Choice("Arm", VitalLabels.arms, arm, { arm = it }, Modifier.weight(1f))
                    Choice("Position", VitalLabels.positions, position, { position = it }, Modifier.weight(1f))
                }
                Text("Oxygen and temperature", style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.primary)
                OutlinedTextField(spo2, { spo2 = it }, label = { Text("SpO2 (oxygen, %)") }, placeholder = { Text("98") },
                    singleLine = true, keyboardOptions = num, modifier = Modifier.fillMaxWidth())
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    OutlinedTextField(temp, { temp = it }, label = { Text("Temperature") }, placeholder = { Text(if (tempUnit == "F") "98.6" else "37.0") },
                        singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal), modifier = Modifier.weight(1f))
                    SingleChoiceSegmentedButtonRow {
                        listOf("F", "C").forEachIndexed { i, u ->
                            SegmentedButton(selected = tempUnit == u, onClick = { tempUnit = u },
                                shape = SegmentedButtonDefaults.itemShape(i, 2), icon = {}) { Text("°$u") }
                        }
                    }
                }
                Choice("Taken in", VitalLabels.tempSites, tempSite, { tempSite = it }, Modifier.fillMaxWidth())
                OutlinedTextField(notes, { notes = it }, label = { Text("Notes (how you felt, medication)") }, minLines = 2,
                    modifier = Modifier.fillMaxWidth())
                Text("Fill in what you measured; the rest can stay empty.", style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
            }
        },
        confirmButton = {
            TextButton(enabled = !busy, onClick = {
                val input = parseVitalForm(form()).getOrElse { error = it.message; return@TextButton }
                busy = true; error = null
                scope.launch {
                    onSave(input).onSuccess { onDismiss() }.onFailure { error = it.userMessage() }
                    busy = false
                }
            }) { Text("Save") }
        },
        dismissButton = {
            Row {
                if (onDelete != null) TextButton(enabled = !busy, onClick = { confirmDelete = true }) {
                    Text("Delete", color = MaterialTheme.colorScheme.error)
                }
                TextButton(onClick = onDismiss, enabled = !busy) { Text("Cancel") }
            }
        },
    )

    if (confirmDelete && onDelete != null) {
        AlertDialog(
            onDismissRequest = { confirmDelete = false },
            title = { GuardDialogTouches(); Text("Delete this reading?") },
            text = { Text("The reading from ${formatWhen(initial.takenAt)} is removed. Existing backups keep their copy.") },
            confirmButton = {
                TextButton(onClick = {
                    confirmDelete = false
                    busy = true
                    scope.launch {
                        onDelete().onSuccess { onDismiss() }.onFailure { error = it.userMessage() }
                        busy = false
                    }
                }) { Text("Delete", color = MaterialTheme.colorScheme.error) }
            },
            dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("Cancel") } },
        )
    }
}

/** A small picker for one of a few named choices, or "Not recorded". */
@Composable
private fun Choice(label: String, options: Map<String, String>, value: String?, onChange: (String?) -> Unit, modifier: Modifier) {
    var open by remember { mutableStateOf(false) }
    Box(modifier) {
        OutlinedButton(onClick = { open = true }, modifier = Modifier.fillMaxWidth()) {
            Text("$label: ${options[value] ?: "Not recorded"}", Modifier.weight(1f), maxLines = 1)
            Icon(Icons.Default.ArrowDropDown, null)
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            DropdownMenuItem(text = { Text("Not recorded") }, onClick = { onChange(null); open = false })
            options.forEach { (k, v) -> DropdownMenuItem(text = { Text(v) }, onClick = { onChange(k); open = false }) }
        }
    }
}
