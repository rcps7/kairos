// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — daily briefing composition and durable storage.
// The deterministic composer is used as-is when the LLM is unavailable or over budget.
package org.kairos.agent.data

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import org.kairos.agent.agent.Plan
import java.io.File
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

private const val MAX_BYTES = 4L * 1024 * 1024

@Serializable
data class Briefing(
    val whenMs: Long,
    val text: String,
    /** "local" or "model". */
    val source: String = "local",
    val events: List<CalendarEvent> = emptyList(),
)

class BriefingStore(private val file: File) {
    private val json = Json { ignoreUnknownKeys = true; prettyPrint = true }

    @Synchronized
    fun last(): Briefing? = runCatching {
        if (file.exists() && file.length() <= MAX_BYTES) {
            json.decodeFromString<Briefing>(file.readText())
        } else null
    }.getOrNull()

    @Synchronized
    fun save(briefing: Briefing) {
        runCatching {
            file.parentFile?.mkdirs()
            val temp = File(file.parentFile, "${file.name}.tmp")
            temp.writeText(json.encodeToString(Briefing.serializer(), briefing))
            if (!temp.renameTo(file)) {
                temp.copyTo(file, overwrite = true)
                temp.delete()
            }
        }
    }
}

object BriefingComposer {
    private val clock = DateTimeFormatter.ofPattern("HH:mm")

    /**
     * A factual, deterministic briefing. [plans] are the durable plans; unfinished steps are
     * listed. [budgetNotes] are pre-rendered usage/budget lines from the caller.
     */
    fun compose(
        nowMs: Long,
        plans: List<Plan>,
        events: List<CalendarEvent>,
        approvals: List<WorkflowRun>,
        usageTotal: Long,
        budgetNotes: List<String> = emptyList(),
        zone: ZoneId = ZoneId.systemDefault(),
    ): String {
        val sb = StringBuilder()
        val date = Instant.ofEpochMilli(nowMs).atZone(zone).toLocalDate()
        sb.append("Daily briefing — ").append(date).append('\n')

        sb.append('\n')
        if (events.isEmpty()) {
            sb.append("Calendar: no events today.\n")
        } else {
            sb.append("Calendar (").append(events.size).append("):\n")
            events.take(10).forEach { e ->
                sb.append("  • ")
                if (e.allDay) {
                    sb.append("All day — ")
                } else {
                    val start = Instant.ofEpochMilli(e.start).atZone(zone)
                    val end = Instant.ofEpochMilli(e.end).atZone(zone)
                    val minutes = ((e.end - e.start) / 60_000).coerceAtLeast(0)
                    sb.append(clock.format(start)).append('–').append(clock.format(end))
                        .append(" (").append(minutes).append("m) — ")
                }
                sb.append(e.title)
                if (e.location.isNotBlank()) sb.append(" @ ").append(e.location.take(80))
                sb.append('\n')
            }
        }

        val open = plans.filter { p ->
            p.status.lowercase() !in setOf("done", "complete", "completed", "cancelled", "canceled")
        }
        sb.append('\n')
        if (open.isEmpty()) {
            sb.append("Plans: none in progress.\n")
        } else {
            sb.append("Plans in progress (").append(open.size).append("):\n")
            open.take(5).forEach { p ->
                val done = p.steps.count { it.status == "done" }
                sb.append("  • ").append(p.goal.take(90))
                sb.append(" (").append(done).append('/').append(p.steps.size).append(" steps)")
                if (p.status.isNotBlank()) sb.append(" [").append(p.status).append(']')
                sb.append('\n')
            }
        }

        if (approvals.isNotEmpty()) {
            sb.append('\n').append("Waiting for approval (").append(approvals.size).append("):\n")
            approvals.take(5).forEach { sb.append("  • ").append(it.name.take(90)).append('\n') }
        }

        sb.append('\n').append("Usage today: ").append(usageTotal).append(" tokens.")
        if (budgetNotes.isNotEmpty()) {
            sb.append('\n')
            budgetNotes.forEach { sb.append("  • ").append(it).append('\n') }
        }
        return sb.toString().trimEnd()
    }
}
