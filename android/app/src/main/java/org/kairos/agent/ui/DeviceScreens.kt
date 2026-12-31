// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Developed by RC. Browser (shared agent WebView) and USB serial screens.
package org.kairos.agent.ui

import android.view.ViewGroup
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.kairos.agent.KairosApp
import org.kairos.agent.serial.PortInfo
import org.kairos.agent.serial.SerialText

/** The agent's browser, shown live. The user can browse and solve CAPTCHAs here. */
@Composable
fun BrowserScreen(app: KairosApp) {
    val scope = rememberCoroutineScope()
    val current by app.browserPage.urlFlow.collectAsState()
    var address by remember(current) { mutableStateOf(if (current == "about:blank") "" else current) }
    var note by remember { mutableStateOf("") }
    val canUseAgent = app.characters.can("browser_control")
    Column(Modifier.fillMaxSize().testTag("browser")) {
        Column(Modifier.padding(start = 12.dp, end = 12.dp, top = 10.dp, bottom = 4.dp)) {
            ScreenHeader("Browser Agent",
                "Browser automation uses this shared view. Watch every step; solve CAPTCHAs yourself.")
        }
        Surface(color = MaterialTheme.colorScheme.surfaceContainerLow, modifier = Modifier.fillMaxWidth()) {
            Column(Modifier.padding(horizontal = 12.dp, vertical = 6.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    OutlinedTextField(
                        address, { address = it },
                        Modifier.weight(1f).testTag("browser_url"),
                        singleLine = true,
                        placeholder = { Text("https://…") },
                        shape = MaterialTheme.shapes.small,
                        textStyle = MaterialTheme.typography.bodyMedium,
                    )
                    Spacer(Modifier.width(8.dp))
                    Button(onClick = {
                        scope.launch {
                            note = runCatching { app.browserAgent.goto(address); "" }
                                .getOrElse { "Error: ${it.message}" }
                        }
                    }, modifier = Modifier.testTag("browser_go")) { Text("Go") }
                }
                ActionRow(spacing = 6.dp) {
                    OutlinedButton(
                        onClick = { scope.launch { app.browserPage.back() } },
                        modifier = Modifier.semantics { contentDescription = "Back" },
                    ) { Text("Back") }
                    OutlinedButton(
                        onClick = { scope.launch { app.browserPage.forward() } },
                        modifier = Modifier.semantics { contentDescription = "Forward" },
                    ) { Text("Forward") }
                    OutlinedButton(onClick = { scope.launch { app.browserPage.reload() } }) {
                        Text("Reload")
                    }
                    OutlinedButton(onClick = { scope.launch { note = app.browserAgent.captcha() } }) {
                        Text("Check CAPTCHA")
                    }
                }
                if (!canUseAgent) {
                    InfoNote("The active character cannot use browser automation; you can still browse here.")
                }
                if (note.isNotEmpty()) {
                    StatusLine(note, Modifier.testTag("browser_note"),
                        isError = note.startsWith("Error"))
                }
            }
        }
        HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
        AndroidView(factory = { _ ->
            app.browserPage.view().also { v ->
                (v.parent as? ViewGroup)?.removeView(v)
                v.layoutParams = ViewGroup.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
            }
        }, modifier = Modifier.weight(1f).fillMaxWidth().testTag("browser_view"),
            onRelease = { v -> (v.parent as? ViewGroup)?.removeView(v) })
    }
}

/** USB OTG serial terminal (CDC-ACM, CP210x, CH34x, FTDI). */
@Composable
fun SerialScreen(app: KairosApp) {
    val scope = rememberCoroutineScope()
    var ports by remember { mutableStateOf<List<PortInfo>>(emptyList()) }
    var selected by remember { mutableStateOf<String?>(null) }
    var baud by remember { mutableStateOf("115200") }
    var line by remember { mutableStateOf("") }
    var newline by remember { mutableStateOf(true) }
    var log by remember { mutableStateOf("") }
    // The open port is tracked by id, so changing the selection never leaves a stale port open.
    var connectedId by remember { mutableStateOf<String?>(null) }
    var status by remember { mutableStateOf("") }
    var allowWrite by remember { mutableStateOf(app.settings.serialWriteAllowed) }
    val allowed = app.characters.can("peripherals")
    val connected = connectedId != null && connectedId == selected

    fun refresh() {
        ports = runCatching { app.serialPorts.list() }.getOrDefault(emptyList())
        if (selected !in ports.map { it.id }) selected = ports.firstOrNull()?.id
    }
    LaunchedEffect(Unit) { refresh() }
    // Live read from the connected port only, paused while an agent job uses it.
    LaunchedEffect(connectedId) {
        val id = connectedId ?: return@LaunchedEffect
        while (isActive) {
            if (app.jobs.isBusy()) { delay(120); continue }
            val b = withContext(Dispatchers.IO) {
                runCatching { app.serialPorts.read(id, 250) }.getOrDefault(ByteArray(0))
            }
            if (b.isNotEmpty()) log = (log + SerialText.show(b)).takeLast(20_000)
            delay(60)
        }
    }
    LazyColumn(
        Modifier.fillMaxSize().testTag("serial"),
        contentPadding = PaddingValues(12.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        item {
            ScreenHeader("USB Peripherals",
                "Plug an ESP32, Arduino or Pico in with a USB OTG adapter. Supported chips: CDC-ACM, CP210x, CH34x, FTDI.")
        }
        if (!allowed) {
            item {
                StatusLine("The active character is not permitted to use serial peripherals.",
                    isError = true)
            }
        }
        item {
            SectionCard(title = "Agent Write Access") {
                SettingRow(
                    title = "Allow agent serial writes",
                    checked = allowWrite,
                    onCheckedChange = { allowWrite = it; app.settings.serialWriteAllowed = it },
                    modifier = Modifier.testTag("serial_allow_write"),
                    description = "Off by default: an agent must not silently drive a connected board.",
                )
            }
        }
        item {
            Row(verticalAlignment = Alignment.CenterVertically) {
                SectionLabel("Devices (${ports.size})")
                Spacer(Modifier.weight(1f))
                TextButton(onClick = { refresh() }, modifier = Modifier.testTag("serial_refresh")) {
                    Text("Refresh")
                }
            }
        }
        if (ports.isEmpty()) {
            item {
                EmptyState("U", "No USB serial devices",
                    "Connect a board with a USB OTG adapter and tap Refresh.",
                    modifier = Modifier.testTag("serial_none"))
            }
        }
        items(ports, key = { it.id }) { p ->
            val picked = selected == p.id
            Card(
                onClick = { selected = p.id },
                modifier = Modifier.fillMaxWidth(),
                shape = MaterialTheme.shapes.medium,
                colors = CardDefaults.cardColors(
                    containerColor = if (picked) MaterialTheme.colorScheme.surfaceContainerHigh
                    else MaterialTheme.colorScheme.surfaceContainerLow),
                border = BorderStroke(
                    1.dp, if (picked) MaterialTheme.colorScheme.primary
                    else MaterialTheme.colorScheme.outlineVariant),
            ) {
                Row(
                    Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    RadioButton(selected = picked, onClick = { selected = p.id })
                    Column(Modifier.weight(1f)) {
                        Text(p.description, style = MaterialTheme.typography.titleSmall)
                        Text(
                            (p.chip?.label ?: "unknown chip") +
                                if (p.permitted) "" else " · needs permission",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    if (connectedId == p.id) {
                        Pill("Open", MaterialTheme.colorScheme.primary, MaterialTheme.colorScheme.onPrimary)
                        Spacer(Modifier.width(6.dp))
                    }
                }
            }
        }
        item {
            SectionCard(title = "Terminal") {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    OutlinedTextField(
                        baud, { baud = it.filter(Char::isDigit) },
                        Modifier.width(120.dp), label = { Text("Baud") }, singleLine = true,
                        shape = MaterialTheme.shapes.small,
                    )
                    Spacer(Modifier.width(8.dp))
                    Button(
                        enabled = allowed && selected != null,
                        onClick = click@{
                            val id = selected ?: return@click
                            if (connected) {
                                scope.launch {
                                    withContext(Dispatchers.IO) {
                                        runCatching { app.serialPorts.close(id) }
                                    }
                                    connectedId = null; status = "Disconnected."
                                }
                                return@click
                            }
                            scope.launch {
                                val r = withContext(Dispatchers.IO) {
                                    runCatching { app.serialPorts.open(id, baud.toIntOrNull() ?: 115200) }
                                        .getOrElse { "Error: ${it.message}" }
                                }
                                status = r
                                if (r.startsWith("Opened") || r.startsWith("Port")) connectedId = id
                                refresh()
                            }
                        },
                        modifier = Modifier.testTag("serial_connect"),
                    ) { Text(if (connected) "Disconnect" else "Connect") }
                }
                if (status.isNotEmpty()) {
                    StatusLine(status, Modifier.testTag("serial_status"),
                        isError = status.startsWith("Error"))
                }
                Spacer(Modifier.height(6.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    OutlinedTextField(
                        line, { line = it }, Modifier.weight(1f),
                        label = { Text("Send (\\n, \\xNN escapes)") }, singleLine = true,
                        shape = MaterialTheme.shapes.small,
                    )
                    Spacer(Modifier.width(4.dp))
                    Checkbox(checked = newline, onCheckedChange = { newline = it })
                    Text("\\n", style = MaterialTheme.typography.labelSmall)
                    Spacer(Modifier.width(4.dp))
                    Button(enabled = connected, onClick = click@{
                        val id = selected ?: return@click
                        val data = SerialText.unescape(if (newline) line + "\\n" else line); line = ""
                        scope.launch {
                            withContext(Dispatchers.IO) { runCatching { app.serialPorts.write(id, data) } }
                        }
                    }) { Text("Send") }
                }
            }
        }
        item {
            Row(verticalAlignment = Alignment.CenterVertically) {
                SectionLabel("Log")
                Spacer(Modifier.weight(1f))
                TextButton(onClick = { log = "" }) { Text("Clear") }
            }
            Surface(
                shape = MaterialTheme.shapes.medium,
                color = MaterialTheme.colorScheme.surfaceContainerLowest,
                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant),
                modifier = Modifier.fillMaxWidth().heightIn(min = 120.dp),
            ) {
                SelectionContainer {
                    Text(
                        log.ifEmpty { "(no data yet)" },
                        Modifier.padding(10.dp).testTag("serial_log"),
                        fontFamily = FontFamily.Monospace,
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
            }
            Spacer(Modifier.height(8.dp))
        }
    }
}
