// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — execute workflows through the FIFO queue, with approvals and history.
package org.kairos.agent.workflows

import kotlinx.coroutines.CancellationException
import org.kairos.agent.KairosApp
import org.kairos.agent.data.Workflow
import org.kairos.agent.data.WorkflowRun
import java.util.UUID

class WorkflowRunner(private val app: KairosApp) {
    /**
     * Creates a run record and executes it, or stops at an approval gate. Suspends until the run
     * finishes, so the WorkManager worker and the UI both see the final state.
     */
    suspend fun runNow(workflow: Workflow, trigger: String = "manual"): WorkflowRun? {
        val current = app.workflows.get(workflow.id) ?: return null
        val run = app.workflows.recordRun(
            WorkflowRun(
                id = UUID.randomUUID().toString().replace("-", "").take(12),
                workflowId = current.id,
                name = current.name,
                status = if (current.requireApproval) "awaiting_approval" else "running",
                trigger = trigger,
                started = System.currentTimeMillis(),
            ),
        )
        if (current.requireApproval) {
            WorkflowNotifications.approvalNeeded(app, run, app.settings.workflowNotifications)
            return run
        }
        return execute(run, current)
    }

    /** Approves an awaiting run and executes it. */
    suspend fun approve(runId: String): WorkflowRun? {
        val run = app.workflows.getRun(runId) ?: return null
        if (run.status != "awaiting_approval") return run
        val workflow = app.workflows.get(run.workflowId)
        if (workflow == null) {
            return app.workflows.updateRun(runId) {
                it.copy(status = "error", error = "Workflow was deleted.", finished = System.currentTimeMillis())
            }
        }
        val running = app.workflows.updateRun(runId) { it.copy(status = "running") } ?: return null
        return execute(running, workflow)
    }

    fun deny(runId: String): WorkflowRun? = app.workflows.updateRun(runId) { run ->
        if (run.status == "awaiting_approval")
            run.copy(status = "denied", finished = System.currentTimeMillis())
        else run
    }

    private suspend fun execute(run: WorkflowRun, workflow: Workflow): WorkflowRun {
        val finishedAt = { System.currentTimeMillis() }
        return try {
            val result = app.queued("workflow:${workflow.name}") {
                // Bind the shared memory adapter here; all jobs are FIFO.
                app.chatMemory.sessionId = app.settings.activeSessionId
                app.agent.runPlan(workflow.name, workflow.steps, "execute").text
            }
            app.workflows.markRun(workflow.id, finishedAt())
            val done = app.workflows.updateRun(run.id) {
                it.copy(status = "done", output = result.take(8000), finished = finishedAt())
            } ?: run
            WorkflowNotifications.finished(app, done, app.settings.workflowNotifications)
            done
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            app.workflows.markRun(workflow.id, finishedAt())
            val failed = app.workflows.updateRun(run.id) {
                it.copy(
                    status = "error",
                    error = (e.message ?: e.toString()).take(500),
                    finished = finishedAt(),
                )
            } ?: run
            WorkflowNotifications.failed(app, failed, app.settings.workflowNotifications)
            failed
        }
    }
}
