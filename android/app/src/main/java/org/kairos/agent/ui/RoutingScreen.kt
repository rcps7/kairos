// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Routing: local/LAN providers, privacy/offline mode and fallback chain.
package org.kairos.agent.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.kairos.agent.KairosApp
import org.kairos.agent.llm.Providers
import org.kairos.agent.llm.Routing

@Composable
fun RoutingScreen(app: KairosApp) {
    val s = app.settings
    val scope = rememberCoroutineScope()
    var offline by remember { mutableStateOf(s.offlineMode) }
    var privacy by remember { mutableStateOf(s.privacyMode) }
    var mode by remember { mutableStateOf(s.routingMode) }
    var chain by remember { mutableStateOf(s.fallbackChain) }
    var latency by remember {
        mutableStateOf(Providers.PRESETS.filter { it.local }.associate { it.id to s.latency(it.id) })
    }
    var status by remember { mutableStateOf("") }
    var probing by remember { mutableStateOf<String?>(null) }
    var edit by remember { mutableStateOf<org.kairos.agent.llm.ProviderPreset?>(null) }
    var editUrl by remember(edit) {
        mutableStateOf(edit?.let { s.apiUrl(it.id) } ?: "")
    }
    var editModel by remember(edit) {
        mutableStateOf(edit?.let { s.model(it.id) } ?: "")
    }

    fun refreshChain() {
        chain = s.fallbackChain
    }

    fun probe(pid: String) {
        if (probing != null) return
        probing = pid
        status = "Testing $pid…"
        scope.launch {
            val url = s.apiUrl(pid)
            val key = app.secrets.get(org.kairos.agent.data.SecureStore.apiKeyName(pid)).orEmpty()
            val ms = app.llm.latency(url, key, requireKey = !Providers.isLocal(pid, url))
            probing = null
            if (ms == null) {
                status = "$pid is unreachable at ${url.ifBlank { "(no URL)" }}."
            } else {
                s.setLatency(pid, ms)
                latency = latency + (pid to ms)
                status = "$pid answered in ${ms} ms."
            }
        }
    }

    val active = s.activeProvider
    val preset = Providers.byId(active)
    val chainNow = app.providerChain()

    LazyColumn(
        Modifier.fillMaxSize().testTag("routing"),
        contentPadding = PaddingValues(12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        item {
            Text("Routing", style = MaterialTheme.typography.titleMedium)
            Text("Choose where prompts go. Privacy and offline mode only allow local/LAN model servers.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
            if (status.isNotEmpty()) {
                StatusLine(status, Modifier.testTag("routing_status"),
                    isError = status.contains("unreachable", true) || status.contains("failed", true))
            }
        }

        item {
            SectionCard(title = "Active route",
                subtitle = "${preset?.name ?: active} · ${s.model(active)}") {
                Text("Last answer: ${app.lastLlmRoute ?: "none yet"}",
                    style = MaterialTheme.typography.bodySmall)
                Text("Eligible chain (${chainNow.size}): " +
                    (chainNow.joinToString(" → ").ifEmpty { "none" }),
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (chainNow.isEmpty()) {
                    Text("No provider is eligible with the current mode. Add a local server below or " +
                        "turn privacy/offline mode off.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.error)
                }
            }
        }

        item {
            SectionCard(title = "Privacy") {
                Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("Offline mode", style = MaterialTheme.typography.bodyMedium)
                        Text("Only local/LAN models and no web tools.",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    Switch(offline, {
                        offline = it
                        s.offlineMode = it
                        status = if (it) "Offline mode on." else "Offline mode off."
                    }, modifier = Modifier.testTag("offline_mode"))
                }
                Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("Privacy mode", style = MaterialTheme.typography.bodyMedium)
                        Text("Keep prompts on local/LAN models, but web tools stay available.",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    Switch(privacy, {
                        privacy = it
                        s.privacyMode = it
                        status = if (it) "Privacy mode on." else "Privacy mode off."
                    }, modifier = Modifier.testTag("privacy_mode"))
                }
                Text("Ordering", style = MaterialTheme.typography.labelMedium)
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf(
                        Routing.MODE_MANUAL to "As configured",
                        Routing.MODE_LOCAL_FIRST to "Local first",
                        Routing.MODE_LATENCY to "Fastest",
                    ).forEach { (id, label) ->
                        FilterChip(selected = mode == id, onClick = {
                            mode = id
                            s.routingMode = id
                        }, label = { Text(label) })
                    }
                }
            }
        }

        item {
            SectionCard(title = "Local and LAN servers",
                subtitle = "Edit the address to your PC, e.g. http://192.168.1.20:11434/…") {
                Providers.PRESETS.filter { it.local }.forEach { p ->
                    val url = s.apiUrl(p.id)
                    val ms = latency[p.id] ?: 0L
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text(p.name + if (p.id == active) " · active" else "",
                                style = MaterialTheme.typography.bodyMedium)
                            Text(url.ifBlank { "no URL" },
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                maxLines = 1,
                                overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                            Text("model ${s.model(p.id)}" +
                                if (ms > 0) " · ${ms} ms" else " · not probed",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        TextButton(
                            enabled = probing == null,
                            onClick = { probe(p.id) },
                            contentPadding = PaddingValues(horizontal = 6.dp),
                            modifier = Modifier.testTag("probe_${p.id}"),
                        ) { Text(if (probing == p.id) "…" else "Test") }
                        TextButton(onClick = { edit = p },
                            contentPadding = PaddingValues(horizontal = 6.dp),
                            modifier = Modifier.testTag("edit_${p.id}")) { Text("Edit") }
                        TextButton(onClick = {
                            s.activeProvider = p.id
                            status = "Active provider: ${p.name}."
                        }, contentPadding = PaddingValues(horizontal = 6.dp),
                            modifier = Modifier.testTag("use_${p.id}")) { Text("Use") }
                    }
                }
            }
        }

        item {
            SectionCard(title = "Fallback chain",
                subtitle = "Tried in order when the active provider fails") {
                if (chain.isEmpty()) {
                    Text("No fallbacks. If the active provider fails, the turn fails.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                chain.forEachIndexed { index, pid ->
                    val name = Providers.byId(pid)?.name ?: pid
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        Text("${index + 1}. $name", Modifier.weight(1f),
                            style = MaterialTheme.typography.bodySmall)
                        TextButton(enabled = index > 0, onClick = {
                            chain = chain.toMutableList().also {
                                val v = it.removeAt(index); it.add(index - 1, v)
                            }
                            s.fallbackChain = chain
                        }, contentPadding = PaddingValues(horizontal = 4.dp)) { Text("↑") }
                        TextButton(enabled = index < chain.size - 1, onClick = {
                            chain = chain.toMutableList().also {
                                val v = it.removeAt(index); it.add(index + 1, v)
                            }
                            s.fallbackChain = chain
                        }, contentPadding = PaddingValues(horizontal = 4.dp)) { Text("↓") }
                        TextButton(onClick = {
                            chain = chain - pid
                            s.fallbackChain = chain
                        }, contentPadding = PaddingValues(horizontal = 4.dp),
                            modifier = Modifier.testTag("chain_remove_$pid")) { Text("Remove") }
                    }
                }
                Text("Add", style = MaterialTheme.typography.labelMedium)
                Column {
                    Providers.PRESETS.filter { it.id != "custom" && it.id !in chain }.chunked(2).forEach { row ->
                        Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                            row.forEach { p ->
                                TextButton(onClick = {
                                    chain = chain + p.id
                                    s.fallbackChain = chain
                                }, contentPadding = PaddingValues(horizontal = 6.dp),
                                    modifier = Modifier.testTag("chain_add_${p.id}")) {
                                    Text("+ ${p.name.take(18)}", style = MaterialTheme.typography.labelSmall)
                                }
                            }
                        }
                    }
                }
                Text("A provider that fails after streaming text has already been shown is not " +
                    "retried, to avoid duplicate output.",
                    style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }

    edit?.let { p ->
        AlertDialog(
            onDismissRequest = { edit = null },
            title = { Text("${p.name} address") },
            text = {
                Column(
                    Modifier.heightIn(max = 420.dp).verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Text("On a phone, 127.0.0.1 is the phone itself. Use your PC's LAN address.",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    OutlinedTextField(editUrl, { editUrl = it.trim() },
                        label = { Text("Chat completions URL") },
                        modifier = Modifier.testTag("routing_url"))
                    OutlinedTextField(editModel, { editModel = it.trim() },
                        label = { Text("Model") }, singleLine = true,
                        modifier = Modifier.testTag("routing_model"))
                    if (editUrl.isNotBlank()) {
                        Text(if (Providers.isLocalUrl(editUrl)) "Detected: local/LAN"
                        else "Warning: this looks like a public endpoint.",
                            style = MaterialTheme.typography.labelSmall,
                            color = if (Providers.isLocalUrl(editUrl)) MaterialTheme.colorScheme.primary
                            else MaterialTheme.colorScheme.error)
                    }
                }
            },
            confirmButton = {
                TextButton(enabled = editUrl.isNotBlank(), onClick = {
                    s.setApiUrl(p.id, editUrl)
                    if (editModel.isNotBlank()) s.setModel(p.id, editModel)
                    status = "Saved ${p.name}."
                    edit = null
                }, modifier = Modifier.testTag("routing_save")) { Text("Save") }
            },
            dismissButton = { TextButton(onClick = { edit = null }) { Text("Cancel") } },
        )
    }
}
