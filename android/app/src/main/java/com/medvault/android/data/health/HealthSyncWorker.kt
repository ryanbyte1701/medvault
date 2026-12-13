package com.medvault.android.data.health

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import com.medvault.android.MedVaultApp
import com.medvault.android.data.SessionState
import java.util.concurrent.TimeUnit

/**
 * Syncs Health Connect a few times a day while the app is closed. Runs only when the user turned
 * on automatic sync, is signed in with the vault unlocked, and Health Connect allows background
 * reads; otherwise it does nothing and the app syncs when it is opened.
 */
class HealthSyncWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val container = (applicationContext as MedVaultApp).container
        val sync = container.healthSync
        val s = sync.settings.value ?: return Result.success()
        if (!s.auto || container.session.value != SessionState.Ready || !sync.available) return Result.success()
        if (!runCatching { sync.canSyncInBackground() }.getOrDefault(false)) return Result.success()
        sync.syncNow()
        return Result.success() // a failure is shown in the app; the next run tries again
    }

    companion object {
        private const val NAME = "health-connect-sync"

        fun schedule(context: Context, on: Boolean) {
            val wm = runCatching { WorkManager.getInstance(context) }.getOrNull() ?: return
            if (!on) {
                wm.cancelUniqueWork(NAME)
                return
            }
            val req = PeriodicWorkRequestBuilder<HealthSyncWorker>(6, TimeUnit.HOURS)
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build()
            wm.enqueueUniquePeriodicWork(NAME, ExistingPeriodicWorkPolicy.KEEP, req)
        }
    }
}
