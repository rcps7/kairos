// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — local notifications for workflow approvals, run results and briefings.
package org.kairos.agent.workflows

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import org.kairos.agent.data.WorkflowRun
import org.kairos.agent.ui.MainActivity

object WorkflowNotifications {
    const val CHANNEL = "kairos_workflows"
    const val BRIEFING_CHANNEL = "kairos_briefing"
    const val EXTRA_TAB = "kairos_tab"
    const val TAB_AUTOMATIONS = 15

    fun ensureChannels(context: Context) {
        val nm = context.getSystemService(NotificationManager::class.java) ?: return
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL, "KAIROS workflows", NotificationManager.IMPORTANCE_DEFAULT),
        )
        nm.createNotificationChannel(
            NotificationChannel(BRIEFING_CHANNEL, "KAIROS briefing", NotificationManager.IMPORTANCE_DEFAULT),
        )
    }

    fun approvalNeeded(context: Context, run: WorkflowRun, enabled: Boolean = true) {
        if (!enabled) return
        post(context, idFor(run), "Workflow needs approval",
            "${run.name} is waiting. Open KAIROS → Automations to approve or deny.")
    }

    fun finished(context: Context, run: WorkflowRun, enabled: Boolean = true) {
        if (!enabled) return
        post(context, 7200 + (run.name.hashCode() and 0x3ff),
            "Workflow finished: ${run.name}",
            run.output.take(200).ifBlank { "Completed." })
    }

    fun failed(context: Context, run: WorkflowRun, enabled: Boolean = true) {
        if (!enabled) return
        post(context, 7300 + (run.name.hashCode() and 0x3ff),
            "Workflow failed: ${run.name}",
            run.error.take(200).ifBlank { "Open Operations to review." })
    }

    fun briefing(context: Context, text: String) {
        post(context, 7400, "KAIROS daily briefing", text.take(300))
    }

    private fun idFor(run: WorkflowRun): Int = 7100 + (run.id.hashCode() and 0x3ff)

    private fun post(context: Context, id: Int, title: String, text: String) {
        ensureChannels(context)
        val nm = context.getSystemService(NotificationManager::class.java) ?: return
        val intent = Intent(context, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP
            putExtra(EXTRA_TAB, TAB_AUTOMATIONS)
        }
        val pending = PendingIntent.getActivity(
            context, id, intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notification: Notification = Notification.Builder(context, CHANNEL)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(Notification.BigTextStyle().bigText(text))
            .setSmallIcon(android.R.drawable.stat_notify_chat)
            .setContentIntent(pending)
            .setAutoCancel(true)
            .build()
        runCatching { nm.notify(id, notification) }
    }
}
