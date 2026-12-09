// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — durable workflows with schedules, approvals and run history.
// Mirrors the parts of kairos/workflows.py that fit a phone: manual/daily/interval
// triggers, agent steps, an approval gate and a bounded run log.
package org.kairos.agent.data

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.io.File
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.util.UUID

private const val MAX_BYTES = 4L * 1024 * 1024

@Serializable
data class Workflow(
    val id: String,
    val name: String,
    val steps: List<String> = emptyList(),
    /** manual | daily | interval */
    val trigger: String = "manual",
    /** HH:MM in local time, used by `daily`. */
    val time: String = "08:00",
    val intervalMinutes: Int = 60,
    val requireApproval: Boolean = false,
    val enabled: Boolean = true,
    val created: Long = 0,
    val lastRun: Long? = null,
)

@Serializable
data class WorkflowRun(
    val id: String,
    val workflowId: String,
    val name: String,
    /** awaiting_approval | running | done | error | denied */
    val status: String,
    val trigger: String = "manual",
    val started: Long = 0,
    val finished: Long? = null,
    val output: String = "",
    val error: String = "",
)

@Serializable
private data class WorkflowsDoc(
    val workflows: List<Workflow> = emptyList(),
    val runs: List<WorkflowRun> = emptyList(),
)

class WorkflowStore(
    private val file: File,
    private val clock: () -> Long = System::currentTimeMillis,
) {
    private val json = Json { ignoreUnknownKeys = true; prettyPrint = true }
    private var doc: WorkflowsDoc = load()

    @Synchronized
    fun list(): List<Workflow> = doc.workflows

    @Synchronized
    fun get(id: String): Workflow? = doc.workflows.firstOrNull { it.id == id }

    @Synchronized
    fun add(
        name: String,
        steps: List<String>,
        trigger: String = "manual",
        time: String = "08:00",
        intervalMinutes: Int = 60,
        requireApproval: Boolean = false,
        enabled: Boolean = true,
    ): Workflow {
        val item = Workflow(
            id = UUID.randomUUID().toString().replace("-", "").take(12),
            name = name.trim().ifEmpty { "Workflow" }.take(MAX_NAME),
            steps = steps.map { it.trim() }.filter { it.isNotEmpty() }.take(MAX_STEPS)
                .map { it.take(MAX_STEP) },
            trigger = trigger.takeIf { it in TRIGGERS } ?: "manual",
            time = normalizeTime(time) ?: "08:00",
            intervalMinutes = intervalMinutes.coerceIn(5, 24 * 60),
            requireApproval = requireApproval,
            enabled = enabled,
            created = clock(),
        )
        doc = doc.copy(workflows = (doc.workflows + item).takeLast(MAX_WORKFLOWS))
        save()
        return item
    }

    @Synchronized
    fun update(workflow: Workflow): Workflow? {
        val existing = get(workflow.id) ?: return null
        val clean = workflow.copy(
            name = workflow.name.trim().ifEmpty { existing.name }.take(MAX_NAME),
            steps = workflow.steps.map { it.trim() }.filter { it.isNotEmpty() }
                .take(MAX_STEPS).map { it.take(MAX_STEP) },
            trigger = workflow.trigger.takeIf { it in TRIGGERS } ?: existing.trigger,
            time = normalizeTime(workflow.time) ?: existing.time,
            intervalMinutes = workflow.intervalMinutes.coerceIn(5, 24 * 60),
        )
        doc = doc.copy(workflows = doc.workflows.map { if (it.id == clean.id) clean else it })
        save()
        return clean
    }

    @Synchronized
    fun delete(id: String): Boolean {
        val kept = doc.workflows.filterNot { it.id == id }
        if (kept.size == doc.workflows.size) return false
        doc = doc.copy(
            workflows = kept,
            runs = doc.runs.filterNot { it.workflowId == id },
        )
        save()
        return true
    }

    @Synchronized
    fun markRun(id: String, ts: Long = clock()) {
        doc = doc.copy(workflows = doc.workflows.map {
            if (it.id == id) it.copy(lastRun = ts) else it
        })
        save()
    }

    @Synchronized
    fun recordRun(run: WorkflowRun): WorkflowRun {
        doc = doc.copy(runs = (doc.runs + run).takeLast(MAX_RUNS))
        save()
        return run
    }

    @Synchronized
    fun updateRun(id: String, change: (WorkflowRun) -> WorkflowRun): WorkflowRun? {
        val existing = doc.runs.firstOrNull { it.id == id } ?: return null
        val updated = change(existing)
        doc = doc.copy(runs = doc.runs.map { if (it.id == id) updated else it })
        save()
        return updated
    }

    @Synchronized
    fun getRun(id: String): WorkflowRun? = doc.runs.firstOrNull { it.id == id }

    /** Newest first. */
    @Synchronized
    fun runs(limit: Int = 50): List<WorkflowRun> =
        doc.runs.sortedByDescending { it.started }.take(limit.coerceIn(1, MAX_RUNS))

    @Synchronized
    fun pendingApprovals(): List<WorkflowRun> =
        doc.runs.filter { it.status == "awaiting_approval" }.sortedByDescending { it.started }

    @Synchronized
    fun count(): Int = doc.workflows.size

    private fun load(): WorkflowsDoc = runCatching {
        if (file.exists() && file.length() <= MAX_BYTES) {
            json.decodeFromString<WorkflowsDoc>(file.readText())
        } else WorkflowsDoc()
    }.getOrDefault(WorkflowsDoc())

    private fun save() {
        runCatching {
            file.parentFile?.mkdirs()
            val temp = File(file.parentFile, "${file.name}.tmp")
            temp.writeText(json.encodeToString(WorkflowsDoc.serializer(), doc))
            if (!temp.renameTo(file)) {
                temp.copyTo(file, overwrite = true)
                temp.delete()
            }
        }
    }

    companion object {
        val TRIGGERS = setOf("manual", "daily", "interval")
        const val MAX_NAME = 120
        const val MAX_STEP = 500
        const val MAX_STEPS = 20
        const val MAX_WORKFLOWS = 100
        const val MAX_RUNS = 200

        /** Accepts `H:MM` or `HH:MM` and returns `HH:MM`, or null. */
        fun normalizeTime(value: String): String? {
            val parts = value.trim().split(":")
            if (parts.size != 2) return null
            val hour = parts[0].toIntOrNull() ?: return null
            val minute = parts[1].toIntOrNull() ?: return null
            if (hour !in 0..23 || minute !in 0..59) return null
            return "%02d:%02d".format(hour, minute)
        }
    }
}

/** Pure schedule math, so the worker and tests agree. */
object WorkflowSchedule {
    fun isDue(
        workflow: Workflow,
        nowMs: Long,
        zone: ZoneId = ZoneId.systemDefault(),
    ): Boolean {
        if (!workflow.enabled) return false
        return when (workflow.trigger) {
            "interval" -> {
                val interval = workflow.intervalMinutes.coerceAtLeast(5) * 60_000L
                workflow.lastRun == null || nowMs - workflow.lastRun >= interval
            }
            "daily" -> {
                val scheduled = dailyInstant(workflow.time, nowMs, zone) ?: return false
                nowMs >= scheduled &&
                    (workflow.lastRun == null || workflow.lastRun < scheduled)
            }
            else -> false
        }
    }

    /** Today's local HH:MM as epoch millis, or null for an invalid time. */
    fun dailyInstant(time: String, nowMs: Long, zone: ZoneId = ZoneId.systemDefault()): Long? {
        val normalized = WorkflowStore.normalizeTime(time) ?: return null
        val hour = normalized.substring(0, 2).toInt()
        val minute = normalized.substring(3, 5).toInt()
        val date = Instant.ofEpochMilli(nowMs).atZone(zone).toLocalDate()
        return date.atTime(hour, minute).atZone(zone).toInstant().toEpochMilli()
    }
}
