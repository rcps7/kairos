// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Developed by RC. Local WorkManager health check; no cloud/network.
package org.kairos.agent

import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import java.util.concurrent.TimeUnit

class KairosHealthWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val app = applicationContext as? KairosApp ?: return Result.success()
        return runCatching {
            val now = System.currentTimeMillis()
            app.settings.lastHealthCheck = now
            val errors = app.operations.recentErrors(20)
            val lastCrash = errors.filter { it.category == "uncaught" }.maxOfOrNull { it.lastTs } ?: 0L
            if (lastCrash > app.settings.lastHealthNotified &&
                now - lastCrash < TimeUnit.DAYS.toMillis(1)
            ) {
                notifyCrash(lastCrash)
                app.settings.lastHealthNotified = now
            }
            Result.success()
        }.getOrDefault(Result.success())
    }

    private fun notifyCrash(lastCrash: Long) {
        val nm = applicationContext.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(
            CHANNEL, "KAIROS health", NotificationManager.IMPORTANCE_DEFAULT,
        ))
        val n = android.app.Notification.Builder(applicationContext, CHANNEL)
            .setContentTitle("KAIROS recovery notice")
            .setContentText("A crash was recorded. Open Operations to review the local report.")
            .setSmallIcon(android.R.drawable.stat_notify_error)
            .setWhen(lastCrash)
            .setAutoCancel(true)
            .build()
        runCatching { nm.notify(ID, n) }
    }

    private companion object {
        const val CHANNEL = "kairos_health"
        const val ID = 7003
    }
}
