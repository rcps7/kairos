// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Developed by RC. Mission Control: queue, jobs, errors and local health.
package org.kairos.agent.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.kairos.agent.KairosApp
import org.kairos.agent.data.ErrorRecordEntity
import org.kairos.agent.data.JobRecordEntity
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

@Composable
fun OperationsScreen(app: KairosApp) {
    val scope = rememberCoroutineScope()
    var jobs by remember { mutableStateOf(emptyList<JobRecordEntity>()) }
    var errors by remember { mutableStateOf(emptyList<ErrorRecordEntity>()) }
    var storageBytes by remember { mutableStateOf(0L) }
    var sessionCount by remember { mutableStateOf(0) }
    var plans by remember { mutableStateOf(emptyList<org.kairos.agent.agent.Plan>()) }
    var usageBuckets by remember { mutableStateOf(emptyList<org.kairos.agent.data.UsageBucket>()) }
    var usageBudgets by remember { mutableStateOf(emptyList<org.kairos.agent.data.BudgetRule>()) }
    var usageTotal by remember { mutableStateOf(0L) }
    var golden by remember { mutableStateOf(app.goldenReports.last()) }
    var goldenBusy by remember { mutableStateOf(false) }
    var refreshing by remember { mutableStateOf(false) }
    var confirmKill by remember { mutableStateOf(false) }
    var status by remember { mutableStateOf("") }

    fun refresh() {
        if (refreshing) return
        refreshing = true
        scope.launch {
            runCatching {
                val data = withContext(Dispatchers.IO) {
                    Triple(
                        app.operations.recentJobs(50),
                        app.operations.recentErrors(30),
                        directorySize(app.filesDir),
                    )
                }
                jobs = data.first
                errors = data.second
                storageBytes = data.third
                sessionCount = withContext(Dispatchers.IO) { app.sessions.chatSessions().size }
                plans = withContext(Dispatchers.IO) { app.store.list(20) }
                usageBuckets = app.usage.buckets()
                usageBudgets = app.usage.budgets()
                usageTotal = app.usage.totalTokens()
            }.onFailure { status = "Health refresh failed: ${it.message}" }
            refreshing = false
        }
    }

    LaunchedEffect(Unit) {
        refresh()
        while (true) {
            delay(3000)
            // Lightweight queue/job refresh while the screen is open.
            jobs = withContext(Dispatchers.IO) { app.operations.recentJobs(50) }
        }
    }

    LazyColumn(
        Modifier.fillMaxSize().testTag("operations"),
        contentPadding = PaddingValues(12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        item {
            ScreenHeader(
                "Mission Control",
                "Local queue, durable jobs, plans, usage and errors. Nothing here is sent to a server.",
                trailing = {
                    TextButton(enabled = !refreshing, onClick = { refresh() },
                        modifier = Modifier.testTag("ops_refresh")) { Text("Refresh") }
                },
            )
        }
        item {
            SectionCard(title = "Health", subtitle = if (refreshing) "Refreshing…" else "Local device state") {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    StatTile("Queue", "${app.jobs.pending()} · ${if (app.jobs.isBusy()) "busy" else "idle"}",
                        Modifier.weight(1f), accent = app.jobs.isBusy())
                    StatTile("Conversations", "$sessionCount", Modifier.weight(1f))
                }
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    StatTile("Plans", "${plans.size}", Modifier.weight(1f))
                    StatTile("Storage", formatBytes(storageBytes), Modifier.weight(1f))
                }
                Spacer(Modifier.height(10.dp))
                HealthRow("PC pairing", if (app.remote() != null) "paired" else "not paired")
                HealthRow("Routing", app.lastLlmRoute ?: "no calls yet")
                HealthRow("Privacy", when {
                    app.settings.offlineMode -> "offline (local only, web off)"
                    app.settings.privacyMode -> "local/LAN only"
                    else -> "standard"
                })
                HealthRow("Telegram", org.kairos.agent.telegram.TelegramService.status)
                HealthRow("Last health check", formatTime(app.settings.lastHealthCheck))
                HealthRow("Recorded errors", "${errors.size} shown")
            }
        }
        item {
            SectionCard(
                title = "Quality checks",
                subtitle = golden?.let { "${it.passed}/${it.total} passed" } ?: "Not run yet",
            ) {
                if (golden == null) {
                    Text("The deterministic golden suite checks tool parsing, plan JSON, capability " +
                        "gating, RAG markers, budgets and the transfer guard. It never calls a model.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                } else {
                    val report = golden!!
                    Text("Last run: ${formatTime(report.whenMs)}",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    report.results.forEach { r ->
                        Row(verticalAlignment = androidx.compose.ui.Alignment.Top) {
                            Text(if (r.ok) "PASS" else "FAIL", Modifier.width(44.dp),
                                style = MaterialTheme.typography.labelSmall,
                                color = if (r.ok) MaterialTheme.colorScheme.primary
                                else MaterialTheme.colorScheme.error)
                            Text(goldenLabel(r.name), Modifier.weight(1f),
                                style = MaterialTheme.typography.bodySmall)
                        }
                        if (!r.ok) {
                            Text(r.error.orEmpty(), style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.error)
                        }
                    }
                }
                Row(horizontalArrangement = Arrangement.End, modifier = Modifier.fillMaxWidth()) {
                    TextButton(
                        enabled = !goldenBusy,
                        onClick = {
                            goldenBusy = true
                            scope.launch {
                                val report = withContext(Dispatchers.IO) {
                                    org.kairos.agent.agent.GoldenTasks.run(app.characters)
                                        .also { app.goldenReports.save(it) }
                                }
                                golden = report
                                goldenBusy = false
                            }
                        },
                        modifier = Modifier.testTag("golden_run"),
                    ) { Text(if (goldenBusy) "Running…" else "Run checks") }
                }
            }
        }
        item {
            SectionCard(
                title = "Usage Today",
                subtitle = "$usageTotal tokens · ${usageBuckets.size} model(s)",
            ) {
                if (usageBuckets.isEmpty()) {
                    Text("No completions recorded today.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                usageBuckets.forEach { b ->
                    val d = app.usage.evaluate(b.provider, b.model, app.settings.usageWarnPercent)
                    Column(Modifier.fillMaxWidth().padding(vertical = 3.dp)) {
                        Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                            Text("${b.provider}/${b.model}", Modifier.weight(1f),
                                style = MaterialTheme.typography.bodySmall, maxLines = 1,
                                overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                            Text("${b.total} tok", style = MaterialTheme.typography.labelSmall)
                        }
                        Text("${b.calls} call(s) · prompt ${b.promptTokens} · reply ${b.completionTokens}",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                        if (d.state != org.kairos.agent.data.BudgetState.UNLIMITED && d.limit > 0) {
                            LinearProgressIndicator(
                                progress = { (d.used.toFloat() / d.limit).coerceIn(0f, 1f) },
                                modifier = Modifier.fillMaxWidth().height(3.dp),
                            )
                            Text(
                                "Budget ${d.used}/${d.limit} · ${d.state.name.lowercase()}",
                                style = MaterialTheme.typography.labelSmall,
                                color = when (d.state) {
                                    org.kairos.agent.data.BudgetState.BLOCKED -> MaterialTheme.colorScheme.error
                                    org.kairos.agent.data.BudgetState.WARN -> MaterialTheme.colorScheme.tertiary
                                    else -> MaterialTheme.colorScheme.onSurfaceVariant
                                },
                            )
                        }
                    }
                }
                if (usageBudgets.isNotEmpty()) {
                    Text("Configured budgets", style = MaterialTheme.typography.labelMedium)
                    usageBudgets.forEach { r ->
                        Text("${r.provider}/${r.model}: ${r.dailyTokens} tokens/day",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }
        }
        item {
            SectionCard(title = "Plans (${plans.size})") {
                if (plans.isEmpty()) {
                    Text("No durable plans yet.", style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
        items(plans, key = { it.id }) { plan ->
            Card(
                Modifier.fillMaxWidth(),
                shape = MaterialTheme.shapes.medium,
                colors = CardDefaults.cardColors(
                    containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
            ) {
                Column(Modifier.padding(12.dp)) {
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        Text(plan.goal, Modifier.weight(1f), style = MaterialTheme.typography.titleSmall,
                            maxLines = 2, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                        Pill(plan.status)
                    }
                    val done = plan.steps.count { it.status == "done" }
                    Text("$done/${plan.steps.size} steps · ${plan.id}",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    if (plan.steps.isNotEmpty()) {
                        LinearProgressIndicator(
                            progress = { if (plan.steps.isEmpty()) 0f else done.toFloat() / plan.steps.size },
                            modifier = Modifier.fillMaxWidth().height(3.dp),
                        )
                    }
                }
            }
        }
        item {
            SectionCard(title = "Jobs (${jobs.size})") {
                if (jobs.isEmpty()) {
                    Text("No jobs recorded yet.", style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                if (status.isNotEmpty()) StatusLine(status, Modifier.testTag("ops_status"),
                    isError = status.startsWith("Health refresh failed"))
            }
        }
        items(jobs, key = { it.id }) { job ->
            Card(
                Modifier.fillMaxWidth(),
                shape = MaterialTheme.shapes.medium,
                colors = CardDefaults.cardColors(
                    containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
            ) {
                Column(Modifier.padding(12.dp)) {
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text(job.label, style = MaterialTheme.typography.titleSmall)
                            Text(job.id, style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        Pill(job.status)
                    }
                    if (job.progress.isNotBlank()) {
                        Text(job.progress.take(180), style = MaterialTheme.typography.bodySmall,
                            maxLines = 2, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    if (job.error.isNotBlank()) {
                        Text(job.error.take(200), style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.error, maxLines = 3)
                    }
                    if (job.status == "queued" || job.status == "running") {
                        TextButton(onClick = { app.jobs.cancel(job.id); refresh() },
                            modifier = Modifier.testTag("ops_cancel_${job.id}")) { Text("Cancel") }
                    }
                }
            }
        }
        item {
            SectionCard(title = "Errors (${errors.size})") {
                Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                    Text("Grouped by fingerprint; no prompts or secrets are stored.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.weight(1f))
                    TextButton(onClick = { app.operations.clearErrors(); refresh() },
                        modifier = Modifier.testTag("ops_clear_errors")) { Text("Clear") }
                }
            }
        }
        items(errors, key = { it.fingerprint }) { error ->
            Card(
                Modifier.fillMaxWidth(),
                shape = MaterialTheme.shapes.medium,
                colors = CardDefaults.cardColors(
                    containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
            ) {
                Column(Modifier.padding(12.dp)) {
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        Text(error.category, style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
                        Pill("×${error.count}")
                    }
                    Text(error.message, style = MaterialTheme.typography.bodySmall, maxLines = 3)
                    Text("${error.fingerprint} · ${formatTime(error.lastTs)}",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
        item {
            OutlinedButton(
                onClick = { confirmKill = true },
                colors = ButtonDefaults.outlinedButtonColors(contentColor = MaterialTheme.colorScheme.error),
                modifier = Modifier.testTag("ops_kill"),
            ) {
                Text("Emergency stop (Kill Switch)…")
            }
            Spacer(Modifier.height(8.dp))
        }
    }

    if (confirmKill) {
        AlertDialog(
            onDismissRequest = { confirmKill = false },
            title = { Text("Emergency stop?") },
            text = { Text("This stops Telegram, the job service and the KAIROS process. It does not delete conversations, memory or secrets; reopen the app to recover.") },
            confirmButton = {
                TextButton(onClick = { confirmKill = false; app.emergencyKill() }) { Text("Stop") }
            },
            dismissButton = { TextButton(onClick = { confirmKill = false }) { Text("Cancel") } },
        )
    }
}

private fun goldenLabel(name: String): String = when (name) {
    "tool_parse" -> "Tool parsing"
    "plan_json" -> "Plan JSON"
    "planner_prompt" -> "Planner prompt"
    "protocol_gating" -> "Capability gating"
    "citation_markers" -> "RAG citations"
    "budget_guard" -> "Budget hard stop"
    "transfer_guard" -> "PC transfer guard"
    "routing_privacy" -> "Privacy routing"
    "skill_manifest" -> "Skill signatures"
    "plan_store" -> "Plan store"
    else -> name.replace('_', ' ')
}

@Composable
private fun HealthRow(label: String, value: String) {
    Row(
        Modifier.fillMaxWidth().padding(vertical = 2.dp),
        verticalAlignment = androidx.compose.ui.Alignment.CenterVertically,
    ) {
        Text(label, Modifier.weight(1f), style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1,
            overflow = TextOverflow.Ellipsis)
        Text(value, Modifier.weight(1f), style = MaterialTheme.typography.bodySmall,
            maxLines = 1, overflow = TextOverflow.Ellipsis, textAlign = TextAlign.End)
    }
}

private fun directorySize(file: File): Long =
    if (!file.exists()) 0L else file.walkTopDown().filter { it.isFile }.sumOf { it.length() }

private fun formatBytes(bytes: Long): String = when {
    bytes < 1024 -> "$bytes B"
    bytes < 1024 * 1024 -> String.format(Locale.US, "%.1f KB", bytes / 1024.0)
    else -> String.format(Locale.US, "%.1f MB", bytes / 1024.0 / 1024.0)
}

private fun formatTime(ts: Long): String =
    if (ts <= 0) "never" else SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.US).format(Date(ts))
