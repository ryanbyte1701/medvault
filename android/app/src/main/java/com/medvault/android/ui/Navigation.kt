package com.medvault.android.ui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import com.medvault.android.ui.components.LockScreen
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument
import com.medvault.android.data.AppContainer
import com.medvault.android.data.SessionState
import com.medvault.android.ui.components.UnlockDialog
import com.medvault.android.ui.activity.ActivityScreen
import com.medvault.android.ui.compare.ComparePickScreen
import com.medvault.android.ui.compare.CompareScreen
import com.medvault.android.ui.files.ImageViewerScreen
import com.medvault.android.ui.labs.LabReviewScreen
import com.medvault.android.ui.labs.LabTrendScreen
import com.medvault.android.ui.login.LoginScreen
import com.medvault.android.ui.patients.PatientDetailScreen
import com.medvault.android.ui.patients.PatientTab
import androidx.navigation.NavHostController
import com.medvault.android.ui.patients.PatientsScreen
import com.medvault.android.ui.health.HealthConnectScreen
import com.medvault.android.ui.settings.SettingsScreen
import com.medvault.android.ui.studies.AiExplainScreen
import com.medvault.android.ui.studies.StudyScreen

// Navigation decodes path arguments itself, so only encode here.
private fun enc(s: String): String = android.net.Uri.encode(s)

@Composable
fun MedVaultNavHost(container: AppContainer) {
    val nav = rememberNavController()
    val session by container.session.collectAsStateWithLifecycle()
    val startDestination = remember { if (session == SessionState.SignedOut) "login" else "patients" }

    // Single sign-on comes back from the browser; finish it wherever the user is.
    val ssoCallback by container.ssoCallbacks.collectAsStateWithLifecycle()
    LaunchedEffect(ssoCallback) {
        val result = ssoCallback ?: return@LaunchedEffect
        container.ssoCallbacks.value = null
        container.completeSso(result)
    }

    LaunchedEffect(session) {
        if (session != SessionState.SignedOut && nav.currentDestination?.route == "login") {
            nav.navigate("patients") { popUpTo("login") { inclusive = true } }
        }
        if (session == SessionState.Ready) container.syncThemeFromServer()
        if (session == SessionState.SignedOut && nav.currentDestination?.route != "login") {
            nav.navigate("login") { popUpTo(0) { inclusive = true } }
        }
    }

    val appLocked by container.appLock.locked.collectAsStateWithLifecycle()
    val showLock = appLocked && session != SessionState.SignedOut

    if (session == SessionState.Locked && !showLock) {
        UnlockDialog(container)
    }

    // While locked, the screens are not composed at all, so no dialog they opened (such as
    // "Delete patient?") stays usable above the lock, and nothing can take keyboard or
    // accessibility focus. Their saved state and view models are kept for after the unlock.
    val saveable = rememberSaveableStateHolder()
    Box(Modifier.fillMaxSize()) {
    if (!showLock) saveable.SaveableStateProvider("screens") {
    NavHost(
        navController = nav,
        startDestination = startDestination,
    ) {
        composable("login") {
            LoginScreen(container, onOpenSettings = { nav.navigate("settings") }) {
                nav.navigate("patients") { popUpTo("login") { inclusive = true } }
            }
        }
        composable("patients") {
            PatientsScreen(
                container,
                onOpen = { nav.navigate("patient/${enc(it)}") },
                onOpenVitals = { nav.navigate("vitals/${enc(it)}") },
                onOpenSettings = { nav.navigate("settings") },
                onOpenActivity = { nav.navigate("activity") },
            )
        }
        composable(
            "activity?patient={patient}&study={study}&title={title}",
            arguments = listOf(
                navArgument("patient") { type = NavType.StringType; nullable = true; defaultValue = null },
                navArgument("study") { type = NavType.StringType; nullable = true; defaultValue = null },
                navArgument("title") { type = NavType.StringType; nullable = true; defaultValue = null },
            ),
        ) { entry ->
            ActivityScreen(
                container,
                patientId = entry.arguments?.getString("patient"),
                studyId = entry.arguments?.getString("study"),
                title = entry.arguments?.getString("title"),
                onBack = { nav.popBackStack() },
            )
        }
        composable(
            "health/{id}?name={name}",
            arguments = listOf(
                navArgument("id") { type = NavType.StringType },
                navArgument("name") { type = NavType.StringType; nullable = true; defaultValue = null },
            ),
        ) { entry ->
            HealthConnectScreen(
                container,
                patientId = entry.arguments!!.getString("id")!!,
                patientName = entry.arguments?.getString("name")?.ifBlank { null } ?: "this patient",
                onBack = { nav.popBackStack() },
            )
        }
        composable("settings") {
            SettingsScreen(container, onBack = { nav.popBackStack() })
        }
        composable(
            "patient/{id}",
            arguments = listOf(navArgument("id") { type = NavType.StringType }),
        ) { entry ->
            val id = entry.arguments!!.getString("id")!!
            PatientRecord(nav, container, id, PatientTab.Scans)
        }
        // The Labs tab of the same record, for links that open a patient's lab results.
        composable(
            "labs/{id}",
            arguments = listOf(navArgument("id") { type = NavType.StringType }),
        ) { entry ->
            PatientRecord(nav, container, entry.arguments!!.getString("id")!!, PatientTab.Labs)
        }
        // The Vitals tab, for the out-of-range alerts on the patient list.
        composable(
            "vitals/{id}",
            arguments = listOf(navArgument("id") { type = NavType.StringType }),
        ) { entry ->
            PatientRecord(nav, container, entry.arguments!!.getString("id")!!, PatientTab.Vitals)
        }
        composable(
            "labreport/{id}",
            arguments = listOf(navArgument("id") { type = NavType.StringType }),
        ) { entry ->
            LabReviewScreen(container, entry.arguments!!.getString("id")!!, onDone = { nav.popBackStack() })
        }
        composable(
            "labtrend/{pid}/{key}",
            arguments = listOf(navArgument("pid") { type = NavType.StringType }, navArgument("key") { type = NavType.StringType }),
        ) { entry ->
            LabTrendScreen(
                container, entry.arguments!!.getString("pid")!!, entry.arguments!!.getString("key")!!,
                onBack = { nav.popBackStack() },
            )
        }
        composable(
            "study/{id}",
            arguments = listOf(navArgument("id") { type = NavType.StringType }),
        ) { entry ->
            val id = entry.arguments!!.getString("id")!!
            StudyScreen(
                container, id,
                onBack = { nav.popBackStack() },
                onOpenImage = { fileId, name, isDicom ->
                    nav.navigate("image/${enc(fileId)}/${enc(name)}?dicom=$isDicom")
                },
                onOpenActivity = { title -> nav.navigate("activity?study=${enc(id)}&title=${enc(title)}") },
                onExplain = { nav.navigate("ai/${enc(id)}") },
                onCompare = { nav.navigate("compare/${enc(id)}") },
            )
        }
        composable(
            "compare/{id}",
            arguments = listOf(navArgument("id") { type = NavType.StringType }),
        ) { entry ->
            val id = entry.arguments!!.getString("id")!!
            ComparePickScreen(
                container, id,
                onBack = { nav.popBackStack() },
                onPick = { other -> nav.navigate("compare/${enc(id)}/${enc(other)}") },
            )
        }
        composable(
            "compare/{a}/{b}",
            arguments = listOf(
                navArgument("a") { type = NavType.StringType },
                navArgument("b") { type = NavType.StringType },
            ),
        ) { entry ->
            CompareScreen(
                container,
                firstId = entry.arguments!!.getString("a")!!,
                secondId = entry.arguments!!.getString("b")!!,
                onBack = { nav.popBackStack() },
            )
        }
        composable(
            "ai/{id}",
            arguments = listOf(navArgument("id") { type = NavType.StringType }),
        ) { entry ->
            AiExplainScreen(container, entry.arguments!!.getString("id")!!, onBack = { nav.popBackStack() })
        }
        composable(
            "image/{id}/{name}?dicom={dicom}",
            arguments = listOf(
                navArgument("id") { type = NavType.StringType },
                navArgument("name") { type = NavType.StringType },
                navArgument("dicom") { type = NavType.BoolType; defaultValue = false },
            ),
        ) { entry ->
            ImageViewerScreen(
                container,
                fileId = entry.arguments!!.getString("id")!!,
                name = entry.arguments!!.getString("name")!!,
                isDicom = entry.arguments!!.getBoolean("dicom"),
                onBack = { nav.popBackStack() },
            )
        }
    }
    }
    if (showLock) LockScreen(container.appLock)
    }
}

/** A patient's record: their scans, lab results and vitals, as tabs of one screen. */
@Composable
private fun PatientRecord(nav: NavHostController, container: AppContainer, id: String, tab: PatientTab) {
    PatientDetailScreen(
        container, id,
        onBack = { nav.popBackStack() },
        onOpenStudy = { nav.navigate("study/${enc(it)}") },
        onOpenActivity = { name -> nav.navigate("activity?patient=${enc(id)}&title=${enc(name)}") },
        initialTab = tab,
        onOpenLabReport = { nav.navigate("labreport/${enc(it)}") },
        onOpenLabTrend = { nav.navigate("labtrend/${enc(id)}/${enc(it)}") },
        onOpenHealthConnect = { name -> nav.navigate("health/${enc(id)}?name=${enc(name)}") },
    )
}
