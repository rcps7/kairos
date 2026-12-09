// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — 15-minute WorkManager tick: due workflows and the daily briefing.
// Everything is local; no data is sent anywhere except the user's configured LLM provider.
package org.kairos.agent

import android.content.Context
import androidx.work.CoroutineWorker
import androidx.work.WorkerParameters
import org.kairos.agent.data.WorkflowSchedule
import org.kairos.agent.workflows.WorkflowNotifications

class KairosWorkflowWorker(context: Context, params: WorkerParameters) :
    CoroutineWorker(context, params) {

    override suspend fun doWork(): Result {
        val app = applicationContext as? KairosApp ?: return Result.success()
        WorkflowNotifications.ensureChannels(app)
        val started = System.currentTimeMillis()
        runCatching { runDueWorkflows(app, started) }
        runCatching { maybeBriefing(app) }
        return Result.success()
    }

    private suspend fun runDueWorkflows(app: KairosApp, started: Long) {
        val now = System.currentTimeMillis()
        val active = app.workflows.runs(50)
            .filter { it.status == "running" || it.status == "awaiting_approval" }
            .map { it.workflowId }
            .toSet()
        for (workflow in app.workflows.list()) {
            if (System.currentTimeMillis() - started > MAX_TICK_MS) break
            if (workflow.id in active) continue
            if (!WorkflowSchedule.isDue(workflow, now)) continue
            app.workflowRunner.runNow(workflow, trigger = workflow.trigger)
        }
    }

    private suspend fun maybeBriefing(app: KairosApp) {
        if (!app.settings.briefingEnabled) return
        val now = System.currentTimeMillis()
        val scheduled = WorkflowSchedule.dailyInstant(app.settings.briefingTime, now) ?: return
        if (now < scheduled) return
        // Once per day: lastBriefing stores the moment the briefing was produced.
        if (app.settings.lastBriefing >= scheduled) return
        app.briefingService.generate(deliver = true)
    }

    private companion object {
        /** Leave time for WorkManager's 10-minute budget. */
        const val MAX_TICK_MS = 8 * 60_000L
    }
}
