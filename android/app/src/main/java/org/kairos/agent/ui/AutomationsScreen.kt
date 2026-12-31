// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Automations: daily briefing, workflows, approvals and run history.
package org.kairos.agent.ui

import android.Manifest
import android.content.pm.PackageManager
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.kairos.agent.KairosApp
import org.kairos.agent.data.Briefing
import org.kairos.agent.data.CalendarEvent
import org.kairos.agent.data.CalendarReader
import org.kairos.agent.data.Workflow
import org.kairos.agent.data.WorkflowStore
import org.kairos.agent.workflows.WorkflowNotifications
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

@Composable
fun AutomationsScreen(app: KairosApp) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    var briefings by remember { mutableStateOf(app.briefings.last()) }
    var events by remember { mutableStateOf<List<CalendarEvent>>(emptyList()) }
    var hasCalendar by remember { mutableStateOf(CalendarReader.hasPermission(ctx)) }
    var briefingEnabled by remember { mutableStateOf(app.settings.briefingEnabled) }
    var briefingTime by remember { mutableStateOf(app.settings.briefingTime) }
    var briefingBusy by remember { mutableStateOf(false) }
    var workflows by remember { mutableStateOf(app.workflows.list()) }
    var runs by remember { mutableStateOf(app.workflows.runs(20)) }
    var pending by remember { mutableStateOf(app.workflows.pendingApprovals()) }
    var status by remember { mutableStateOf("") }
    var busyWorkflowId by remember { mutableStateOf<String?>(null) }
    var showNew by remember { mutableStateOf(false) }
    var newName by remember(showNew) { mutableStateOf("") }
    var newSteps by remember(showNew) { mutableStateOf("") }
    var newTrigger by remember(showNew) { mutableStateOf("manual") }
    var newTime by remember(showNew) { mutableStateOf("08:00") }
    var newInterval by remember(showNew) { mutableStateOf("60") }
    var newApproval by remember(showNew) { mutableStateOf(false) }

    val notificationsLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { granted -> if (!granted) status = "Notifications are off; briefings stay in the app." }
    val calendarLauncher = rememberLauncherForActivityResult(
        ActivityResultContracts.RequestPermission(),
    ) { granted ->
        hasCalendar = granted
        status = if (granted) "Calendar access granted." else "Calendar access denied."
        if (granted) events = CalendarReader.today(ctx)
    }

    fun refresh() {
        workflows = app.workflows.list()
        runs = app.workflows.runs(20)
        pending = app.workflows.pendingApprovals()
        briefings = app.briefings.last()
    }

    LaunchedEffect(Unit) {
        WorkflowNotifications.ensureChannels(ctx)
        events = withContext(Dispatchers.IO) { CalendarReader.today(ctx) }
        hasCalendar = CalendarReader.hasPermission(ctx)
    }
    LaunchedEffect(Unit) {
        while (true) {
            kotlinx.coroutines.delay(4000)
            workflows = app.workflows.list()
            runs = app.workflows.runs(20)
            pending = app.workflows.pendingApprovals()
        }
    }

    fun askNotifications() {
        if (Build.VERSION.SDK_INT >= 33 &&
            ctx.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            notificationsLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }

    fun runWorkflow(w: Workflow) {
        if (busyWorkflowId != null) return
        busyWorkflowId = w.id
        status = "Running \"${w.name}\"…"
        scope.launch {
            val result = runCatching { app.workflowRunner.runNow(w) }.getOrNull()
            busyWorkflowId = null
            refresh()
            status = when (result?.status) {
                "awaiting_approval" -> "\"${w.name}\" is waiting for approval."
                "done" -> "\"${w.name}\" finished."
                "error" -> "\"${w.name}\" failed: ${result.error}"
                null -> "Workflow could not start."
                else -> "\"${w.name}\": ${result.status}"
            }
        }
    }

    LazyColumn(
        Modifier.fillMaxSize().testTag("automations"),
        contentPadding = PaddingValues(12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        item {
            ScreenHeader("Workflows & Proactivity",
                "Briefings and scheduled workflows run on this phone. Android checks every 15 minutes " +
                    "and may drift by a few minutes.")
            if (status.isNotEmpty()) {
                StatusLine(status, Modifier.testTag("automation_status"),
                    isError = status.contains("failed", true) || status.contains("denied", true))
            }
        }

        item {
            SectionCard(title = "Daily briefing",
                subtitle = briefings?.let { "Last: ${formatStamp(it.whenMs)} · ${it.source}" }
                    ?: "Not generated yet") {
                Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                    Text("Enabled", Modifier.weight(1f), style = MaterialTheme.typography.bodySmall)
                    Switch(briefingEnabled, {
                        briefingEnabled = it
                        app.settings.briefingEnabled = it
                        if (it) {
                            askNotifications()
                            status = "Briefing enabled at ${app.settings.briefingTime}."
                        } else status = "Briefing disabled."
                    }, modifier = Modifier.testTag("briefing_enabled"))
                }
                if (briefingEnabled) {
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        OutlinedTextField(briefingTime, {
                            briefingTime = it.take(5)
                        }, label = { Text("Time (HH:MM)") }, singleLine = true,
                            modifier = Modifier.weight(1f).testTag("briefing_time"))
                        Spacer(Modifier.width(8.dp))
                        TextButton(
                            enabled = WorkflowStore.normalizeTime(briefingTime) != null,
                            onClick = {
                                app.settings.briefingTime = briefingTime
                                briefingTime = app.settings.briefingTime
                                status = "Briefing time saved."
                            },
                            modifier = Modifier.testTag("briefing_time_save"),
                        ) { Text("Save") }
                    }
                }
                ActionRow {
                    Button(
                        enabled = !briefingBusy,
                        onClick = {
                            briefingBusy = true
                            status = "Building the briefing…"
                            scope.launch {
                                val b: Briefing? = runCatching {
                                    app.briefingService.generate(deliver = false)
                                }.getOrNull()
                                briefings = b ?: app.briefings.last()
                                briefingBusy = false
                                status = if (b != null) "Briefing ready." else "Briefing failed."
                            }
                        },
                        modifier = Modifier.testTag("briefing_generate"),
                    ) { Text(if (briefingBusy) "Working…" else "Generate now") }
                    if (!hasCalendar) {
                        OutlinedButton(
                            onClick = { calendarLauncher.launch(Manifest.permission.READ_CALENDAR) },
                            modifier = Modifier.testTag("calendar_permission"),
                        ) { Text("Allow calendar") }
                    }
                }
                val b = briefings
                if (b != null) {
                    Spacer(Modifier.height(6.dp))
                    androidx.compose.foundation.text.selection.SelectionContainer {
                        Text(b.text, Modifier.testTag("briefing_text"),
                            style = MaterialTheme.typography.bodySmall)
                    }
                }
                if (b?.events?.isNotEmpty() == true) {
                    Text("Events used: ${b.events.size}", style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                if (hasCalendar) {
                    Text("Today's calendar (${events.size})", style = MaterialTheme.typography.labelMedium)
                    events.take(6).forEach { e ->
                        Text((if (e.allDay) "All day · " else "") + e.title,
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2)
                    }
                }
            }
        }

        if (pending.isNotEmpty()) {
            item { SectionLabel("Waiting for approval (${pending.size})") }
            items(pending, key = { "ap-${it.id}" }) { run ->
                Card(
                    Modifier.fillMaxWidth().testTag("approval_${run.id}"),
                    shape = MaterialTheme.shapes.medium,
                    colors = CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
                    border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                ) {
                    Column(Modifier.padding(12.dp)) {
                        Text(run.name, style = MaterialTheme.typography.titleSmall)
                        Text("Trigger: ${run.trigger} · ${formatStamp(run.started)}",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                            TextButton(
                                enabled = busyWorkflowId == null,
                                onClick = {
                                    busyWorkflowId = run.workflowId
                                    scope.launch {
                                        val result = app.workflowRunner.approve(run.id)
                                        busyWorkflowId = null
                                        refresh()
                                        status = when (result?.status) {
                                            "done" -> "\"${run.name}\" approved and finished."
                                            "error" -> "\"${run.name}\" failed: ${result.error}"
                                            else -> "Approval handled."
                                        }
                                    }
                                },
                                modifier = Modifier.testTag("approve_${run.id}"),
                            ) { Text("Approve") }
                            TextButton(
                                enabled = busyWorkflowId == null,
                                onClick = {
                                    app.workflowRunner.deny(run.id)
                                    refresh()
                                    status = "\"${run.name}\" denied."
                                },
                                modifier = Modifier.testTag("deny_${run.id}"),
                            ) { Text("Deny") }
                        }
                    }
                }
            }
        }

        item {
            Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                SectionLabel("Workflows (${workflows.size})", Modifier.weight(1f))
                TextButton(onClick = { showNew = true },
                    modifier = Modifier.testTag("workflow_new")) { Text("New") }
            }
            if (workflows.isEmpty()) {
                Text("No workflows yet. Add one with a goal broken into steps; run it manually or " +
                    "on a daily/interval schedule.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        items(workflows, key = { "wf-${it.id}" }) { w ->
            Card(
                Modifier.fillMaxWidth().testTag("workflow_${w.id}"),
                shape = MaterialTheme.shapes.medium,
                colors = CardDefaults.cardColors(
                    containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
            ) {
                Column(Modifier.padding(12.dp)) {
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        Text(w.name, Modifier.weight(1f), style = MaterialTheme.typography.titleSmall,
                            maxLines = 2, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                        Switch(w.enabled, {
                            app.workflows.update(w.copy(enabled = it))
                            refresh()
                        }, modifier = Modifier.testTag("workflow_enabled_${w.id}"))
                    }
                    Text(triggerLabel(w), style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Text("${w.steps.size} step(s)" +
                        if (w.requireApproval) " · needs approval" else "",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    if (w.lastRun != null) {
                        Text("Last run: ${formatStamp(w.lastRun!!)}",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                        TextButton(
                            enabled = busyWorkflowId == null && w.steps.isNotEmpty(),
                            onClick = { runWorkflow(w) },
                            modifier = Modifier.testTag("workflow_run_${w.id}"),
                        ) { Text(if (busyWorkflowId == w.id) "Running…" else "Run") }
                        TextButton(
                            enabled = busyWorkflowId == null,
                            onClick = {
                                app.workflows.delete(w.id)
                                refresh()
                                status = "Deleted \"${w.name}\"."
                            },
                            modifier = Modifier.testTag("workflow_delete_${w.id}"),
                        ) { Text("Delete") }
                    }
                }
            }
        }

        item { SectionLabel("Run history (${runs.size})") }
        if (runs.isEmpty()) {
            item {
                Text("Runs appear here with their status, duration and output.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        items(runs, key = { "run-${it.id}" }) { run ->
            Card(
                Modifier.fillMaxWidth(),
                shape = MaterialTheme.shapes.medium,
                colors = CardDefaults.cardColors(
                    containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
            ) {
                Column(Modifier.padding(12.dp)) {
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        Text(run.name, Modifier.weight(1f),
                            style = MaterialTheme.typography.bodyMedium, maxLines = 1,
                            overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                        Pill(run.status)
                    }
                    Text("${formatStamp(run.started)}" +
                        (run.finished?.let { " · ${(it - run.started) / 1000}s" } ?: "") +
                        " · ${run.trigger}",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    when {
                        run.error.isNotBlank() -> Text(run.error, style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.error)
                        run.output.isNotBlank() -> Text(run.output.take(280),
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }
        }
    }

    if (showNew) {
        val timeOk = WorkflowStore.normalizeTime(newTime) != null
        val intervalOk = (newInterval.toIntOrNull() ?: 0) in 5..1440
        val valid = newName.isNotBlank() && newSteps.lines().any { it.isNotBlank() } &&
            (newTrigger != "daily" || timeOk) && (newTrigger != "interval" || intervalOk)
        AlertDialog(
            onDismissRequest = { showNew = false },
            title = { Text("New workflow") },
            text = {
                Column(
                    Modifier.heightIn(max = 460.dp).verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    OutlinedTextField(newName, { newName = it.take(120) },
                        label = { Text("Name") }, singleLine = true,
                        modifier = Modifier.testTag("workflow_name"))
                    OutlinedTextField(newSteps, { newSteps = it },
                        label = { Text("Steps (one per line)") },
                        minLines = 3, maxLines = 6,
                        modifier = Modifier.testTag("workflow_steps"))
                    ActionRow(spacing = 6.dp) {
                        listOf("manual" to "Manual", "daily" to "Daily", "interval" to "Interval")
                            .forEach { (id, label) ->
                                FilterChip(selected = newTrigger == id,
                                    onClick = { newTrigger = id },
                                    label = { Text(label) })
                            }
                    }
                    if (newTrigger == "daily") {
                        OutlinedTextField(newTime, { newTime = it.take(5) },
                            label = { Text("Time (HH:MM)") }, singleLine = true,
                            isError = !timeOk,
                            modifier = Modifier.testTag("workflow_time"))
                    }
                    if (newTrigger == "interval") {
                        OutlinedTextField(newInterval, { newInterval = it.filter(Char::isDigit) },
                            label = { Text("Every N minutes (5–1440)") }, singleLine = true,
                            isError = !intervalOk,
                            modifier = Modifier.testTag("workflow_interval"))
                    }
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        Text("Ask before running", Modifier.weight(1f),
                            style = MaterialTheme.typography.bodySmall)
                        Switch(newApproval, { newApproval = it },
                            modifier = Modifier.testTag("workflow_approval"))
                    }
                }
            },
            confirmButton = {
                TextButton(enabled = valid, onClick = {
                    app.workflows.add(
                        name = newName, steps = newSteps.lines(),
                        trigger = newTrigger, time = newTime,
                        intervalMinutes = newInterval.toIntOrNull() ?: 60,
                        requireApproval = newApproval,
                    )
                    refresh()
                    showNew = false
                    status = "Workflow saved."
                }, modifier = Modifier.testTag("workflow_save")) { Text("Save") }
            },
            dismissButton = { TextButton(onClick = { showNew = false }) { Text("Cancel") } },
        )
    }
}

private fun triggerLabel(w: Workflow): String = when (w.trigger) {
    "daily" -> "Daily at ${w.time}"
    "interval" -> "Every ${w.intervalMinutes} min"
    else -> "Manual"
}

private fun formatStamp(ts: Long): String =
    if (ts <= 0) "never" else SimpleDateFormat("MMM d, HH:mm", Locale.US).format(Date(ts))
