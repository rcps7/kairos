// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Developed by RC. Main UI (desktop: kairos/gui/main_window.py).
package org.kairos.agent.ui

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.viewModels
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.kairos.agent.KairosApp
import org.kairos.agent.R
import org.kairos.agent.data.ChatSessionEntity
import org.kairos.agent.data.SecureStore
import org.kairos.agent.llm.Providers

data class UiMsg(
    val role: String,
    val text: String,
    val citations: List<org.kairos.agent.agent.Citation> = emptyList(),
)

class MainViewModel(app: android.app.Application) : AndroidViewModel(app) {
    private val k = app as KairosApp
    val messages = mutableStateListOf<UiMsg>()
    private val main = android.os.Handler(android.os.Looper.getMainLooper())
    var busy by mutableStateOf(false); private set
    var status by mutableStateOf(""); private set
    var sessions by mutableStateOf<List<ChatSessionEntity>>(emptyList()); private set
    var currentSessionId by mutableStateOf(""); private set
    var currentSessionName by mutableStateOf(""); private set
    var sessionReady by mutableStateOf(false); private set
    /** A validated kairos://pair link opened from another app, waiting for the PC screen. */
    var pendingPairLink by mutableStateOf<String?>(null); private set
    /** A tab requested by a notification (e.g. Automations), consumed once by the root UI. */
    var pendingTab by mutableStateOf(-1); private set

    fun openTabFromIntent(tab: Int) { if (tab in 0..16) pendingTab = tab }
    fun consumeTab() { pendingTab = -1 }

    private var _mode by mutableStateOf(k.settings.agentMode)
    var mode: String
        get() = _mode
        set(v) { _mode = v; k.settings.agentMode = v }

    private var _target by mutableStateOf(k.settings.chatTarget)
    var target: String
        get() = _target
        set(v) {
            _target = if (v == "pc") "pc" else "local"
            k.settings.chatTarget = _target
        }

    /**
     * Changes when the visible conversation is cleared. Streaming callbacks capture the epoch they
     * started in, so a job that finishes after Clear cannot write into a new/empty list.
     */
    @Volatile private var chatEpoch = 0

    private suspend fun loadSession(id: String) {
        val session = withContext(Dispatchers.IO) { k.sessions.session(id) } ?: return
        val loaded = withContext(Dispatchers.IO) { k.sessions.recent(id, 100) }
        val list = withContext(Dispatchers.IO) { k.sessions.chatSessions() }
        val characterId = session.characterId.takeIf { k.characters.get(it) != null }
            ?: k.characters.activeId
        currentSessionId = session.id
        currentSessionName = session.name
        sessions = list
        k.settings.activeSessionId = session.id
        k.settings.activeCharacter = characterId
        k.characters.activeId = characterId
        k.chatMemory.sessionId = session.id
        messages.clear()
        messages.addAll(loaded.map { UiMsg(it.role, it.content) })
        sessionReady = true
    }

    private fun refreshSessions() {
        viewModelScope.launch {
            sessions = withContext(Dispatchers.IO) { k.sessions.chatSessions() }
        }
    }

    fun switchSession(id: String) {
        if (!sessionReady || busy || id == currentSessionId) return
        viewModelScope.launch { runCatching { loadSession(id) }.onFailure { status = "Session error: ${it.message}" } }
    }

    fun newSession() {
        if (!sessionReady || busy) return
        viewModelScope.launch {
            runCatching {
                val created = withContext(Dispatchers.IO) {
                    k.sessions.newSession(k.characters.activeId)
                }
                loadSession(created.id)
            }.onFailure { status = "Could not create a session: ${it.message}" }
        }
    }

    fun forgetSession() {
        if (!sessionReady || busy || currentSessionId.isBlank()) return
        viewModelScope.launch {
            runCatching {
                val next = withContext(Dispatchers.IO) { k.sessions.forget(currentSessionId) }
                loadSession(next)
            }.onFailure { status = "Could not forget the session: ${it.message}" }
        }
    }

    /** Every turn goes through the FIFO job queue, so the user can keep typing while one runs. */
    fun send(text: String) {
        val prompt = text.trim()
        if (prompt.isEmpty()) return
        if (!sessionReady || currentSessionId.isBlank()) {
            status = "Conversation is still loading…"
            return
        }
        val epoch = chatEpoch
        val m = mode
        val usePc = target == "pc"
        val sessionId = currentSessionId
        val characterId = k.characters.activeId
        val shown = if (m == "chat") prompt else "[$m] $prompt"
        messages.add(UiMsg("user", shown))
        val idx = messages.size
        messages.add(UiMsg("assistant", ""))
        busy = true
        k.budgetNotice = null
        // Filled by the local turn and attached to the assistant bubble when it finishes.
        val turnCitations = mutableListOf<org.kairos.agent.agent.Citation>()
        k.jobs.submit(org.kairos.agent.jobs.Job(label = if (usePc) "pc-chat" else "chat",
            onProgress = { _, p -> if (epoch == chatEpoch) main.post { status = p } },
            onDone = { _, r -> main.post {
                if (epoch == chatEpoch) {
                    messages[idx] = UiMsg("assistant", r as String, turnCitations.toList())
                    k.budgetNotice?.let { status = it; k.budgetNotice = null }
                    if (k.settings.speakReplies) k.speaker.speak(r)
                    refreshSessions()
                }
            } },
            onError = { _, e -> main.post {
                if (epoch == chatEpoch) messages[idx] = UiMsg("error", e.message ?: e.toString())
                refreshSessions()
            } },
        ) { _, progress ->
            // All jobs are FIFO, so binding the shared memory adapter here cannot race another turn.
            k.chatMemory.sessionId = sessionId
            k.sessions.setCharacter(sessionId, characterId)
            if (!usePc) k.compactSessionIfNeeded(sessionId) { progress(it) }
            if (usePc) {
                val pc = k.remote() ?: throw IllegalStateException(
                    "No PC is paired. Open PC remote, pair a desktop, then try again.")
                k.sessions.append(sessionId, "user", shown)
                if (m == "chat") {
                    progress("Running on the paired PC…")
                    val answer = pc.chat(prompt).ifBlank { "(no reply)" }
                    k.sessions.append(sessionId, "assistant", answer)
                    answer
                } else {
                    val job = pc.runJob(prompt, m,
                        onUpdate = { u ->
                            progress(u.progress.ifBlank { "PC job ${u.id}: ${u.status}" })
                        },
                        onEvent = { event ->
                            if (event.text.isNotBlank())
                                progress("PC ${event.type}: ${event.text}".trim())
                        })
                    if (job.status != "done") throw IllegalStateException(
                        job.error ?: "PC job ${job.id} ended with status '${job.status}'.")
                    val answer = job.result.orEmpty().ifBlank { "(no reply)" }
                    k.sessions.append(sessionId, "assistant", answer)
                    answer
                }
            } else {
                val result = k.agent.run(prompt, m, progress) { d ->
                    // Deltas arrive on a worker thread; apply them on the main thread in order.
                    if (epoch == chatEpoch) main.post {
                        if (epoch == chatEpoch && idx in messages.indices)
                            messages[idx] = messages[idx].copy(text = messages[idx].text + d)
                    }
                }
                turnCitations += result.citations
                result.text
            }
        })
    }

    init {
        viewModelScope.launch { k.jobs.pendingFlow.collect { n -> busy = n > 0; if (n == 0) status = "" } }
        viewModelScope.launch {
            runCatching {
                val id = withContext(Dispatchers.IO) { k.sessions.bootstrap() }
                loadSession(id)
            }.onFailure {
                status = "Could not load conversations: ${it.message}"
            }
        }
    }

    /** Clear only the current session; the confirmation is handled by the Chat screen. */
    fun clear() {
        if (currentSessionId.isBlank()) return
        val id = currentSessionId
        chatEpoch++
        messages.clear()
        viewModelScope.launch {
            withContext(Dispatchers.IO) { k.sessions.clear(id) }
            refreshSessions()
        }
    }
    fun clearStatus() { status = "" }

    /** Accept a kairos://pair deep link but leave the actual Save to the user. */
    fun acceptPairLink(raw: String?) {
        val link = raw?.trim().orEmpty()
        if (link.isEmpty() || link.length > 4096) return
        if (runCatching { org.kairos.agent.remote.PairingLink.parse(link) }.isFailure) return
        pendingPairLink = link
    }

    fun consumePairLink() { pendingPairLink = null }

    var speak by mutableStateOf(k.settings.speakReplies); private set
    fun toggleSpeak() { speak = !speak; k.settings.speakReplies = speak; if (!speak) k.speaker.stop() }

    fun refreshModels(pid: String, onDone: (List<String>) -> Unit) = viewModelScope.launch {
        status = "Fetching models…"
        status = try {
            val url = k.settings.apiUrl(pid)
            val models = k.llm.listModels(url,
                k.secrets.get(SecureStore.apiKeyName(pid)).orEmpty(),
                requireKey = !Providers.isLocal(pid, url))
            k.settings.setCachedModels(pid, models); onDone(models)
            if (models.isEmpty()) "No models reported by this endpoint" else "${models.size} models"
        } catch (e: Exception) {
            // Always release the caller (the UI disables its button while waiting).
            onDone(k.settings.cachedModels(pid))
            "Model list failed: ${e.message}"
        }
    }
}

class MainActivity : ComponentActivity() {
    private val vm: MainViewModel by viewModels()
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val app = application as KairosApp
        setContent { KairosTheme { KairosRoot(vm, app) } }
        vm.acceptPairLink(intent?.data?.toString())
        vm.openTabFromIntent(intent?.getIntExtra(
            org.kairos.agent.workflows.WorkflowNotifications.EXTRA_TAB, -1) ?: -1)
    }

    override fun onNewIntent(intent: android.content.Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        vm.acceptPairLink(intent.data?.toString())
        vm.openTabFromIntent(intent.getIntExtra(
            org.kairos.agent.workflows.WorkflowNotifications.EXTRA_TAB, -1))
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun KairosRoot(vm: MainViewModel, app: KairosApp) {
    var tab by remember { mutableIntStateOf(0) }
    // Five tabs fit a narrow phone; the rest live under "More". Indices map to the screens below.
    val primary = listOf(
        Triple(0, "Chat", R.drawable.ic_tab_chat),
        Triple(1, "LLM", R.drawable.ic_tab_sliders),
        Triple(2, "Agents", R.drawable.ic_tab_agents),
        Triple(4, "Docs", R.drawable.ic_tab_docs),
        Triple(5, "Plans", R.drawable.ic_tab_plans),
    )
    val primaryTags = listOf("Chat", "Provider", "Characters", "Library", "Plans")
    val secondary = listOf(6 to "Connect", 7 to "Skills", 8 to "Git", 9 to "Media", 10 to "PC",
        11 to "Browser", 12 to "Serial", 15 to "Automations", 16 to "Routing", 14 to "Operations",
        3 to "Memory", 13 to "Update")
    val secondaryLabel = mapOf("Memory" to "Memory", "Connect" to "Email & Telegram",
        "Skills" to "Skills", "Git" to "Git", "Media" to "Media & Voice",
        "PC" to "PC remote", "Browser" to "Browser agent", "Serial" to "USB serial",
        "Update" to "App update", "Operations" to "Operations", "Automations" to "Automations",
        "Routing" to "Model routing")
    var confirmClear by remember { mutableStateOf(false) }
    LaunchedEffect(vm.pendingPairLink) {
        if (vm.pendingPairLink != null) tab = 10
    }
    LaunchedEffect(vm.pendingTab) {
        val requested = vm.pendingTab
        if (requested >= 0) {
            tab = requested
            vm.consumeTab()
        }
    }
    Scaffold(
        containerColor = MaterialTheme.colorScheme.background,
        topBar = {
            var more by remember { mutableStateOf(false) }
            Column {
                TopAppBar(
                    title = {
                        Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                            Surface(
                                shape = RoundedCornerShape(10.dp),
                                color = MaterialTheme.colorScheme.primary.copy(alpha = 0.14f),
                                modifier = Modifier.size(34.dp),
                            ) {
                                Box(contentAlignment = androidx.compose.ui.Alignment.Center) {
                                    Text("K", color = MaterialTheme.colorScheme.primary,
                                        fontWeight = FontWeight.Bold,
                                        style = MaterialTheme.typography.titleMedium)
                                }
                            }
                            Spacer(Modifier.width(10.dp))
                            Column {
                                Text("KAIROS", fontWeight = FontWeight.Bold,
                                    style = MaterialTheme.typography.titleLarge)
                                Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                                    Box(Modifier.padding(end = 6.dp).size(6.dp)
                                        .background(MaterialTheme.colorScheme.primary,
                                            androidx.compose.foundation.shape.CircleShape))
                                    Text("${app.characters.active().name} \u00B7 ${app.settings.activeProvider}",
                                        style = MaterialTheme.typography.labelSmall,
                                        color = MaterialTheme.colorScheme.primary,
                                        maxLines = 1,
                                        overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                                }
                            }
                        }
                    },
                    actions = {
                        if (tab == 0) {
                            TextButton(onClick = { confirmClear = true },
                                enabled = !vm.busy && vm.sessionReady,
                                modifier = Modifier.testTag("clear_chat")) { Text("Clear") }
                        }
                        TextButton(onClick = { more = true }, modifier = Modifier.testTag("more")) {
                            Text("More \u25BE")
                        }
                        DropdownMenu(expanded = more, onDismissRequest = { more = false }) {
                            val glyphs = mapOf("Memory" to "\uD83E\uDDE0", "Connect" to "\u2709",
                                "Skills" to "\u2699", "Git" to "\uD83C\uDF33", "Media" to "\u25B6",
                                "PC" to "\uD83D\uDCBB", "Browser" to "\uD83C\uDF10",
                                "Serial" to "\uD83D\uDD0C", "Update" to "\u21BB",
                                "Operations" to "\u25A3", "Automations" to "\u23F0",
                                "Routing" to "\u21C4")
                            secondary.forEach { (i, t) ->
                                DropdownMenuItem(
                                    text = { Text(secondaryLabel[t] ?: t) },
                                    leadingIcon = { Text(glyphs[t].orEmpty()) },
                                    onClick = { tab = i; more = false },
                                    modifier = Modifier.testTag("tab_$t"))
                            }
                        }
                    },
                    colors = TopAppBarDefaults.topAppBarColors(
                        containerColor = MaterialTheme.colorScheme.background,
                        titleContentColor = MaterialTheme.colorScheme.onBackground,
                    ),
                )
                HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                if (vm.busy) LinearProgressIndicator(Modifier.fillMaxWidth().height(2.dp))
            }
        },
        bottomBar = {
            NavigationBar(containerColor = MaterialTheme.colorScheme.surfaceContainerLow, tonalElevation = 0.dp) {
                primary.forEachIndexed { i, (idx, label, glyph) ->
                    NavigationBarItem(
                        selected = tab == idx,
                        onClick = { tab = idx },
                        icon = { Icon(painterResource(glyph), contentDescription = label) },
                        label = { Text(label, maxLines = 1,
                            style = MaterialTheme.typography.labelSmall) },
                        modifier = Modifier.testTag("tab_${primaryTags[i]}"))
                }
            }
        },
    ) { pad ->
        Column(Modifier.padding(pad).fillMaxSize().background(MaterialTheme.colorScheme.background)) {
            if (tab == 3 || tab >= 6) {
                val name = secondary.firstOrNull { it.first == tab }?.second ?: "KAIROS"
                Row(Modifier.fillMaxWidth().padding(start = 12.dp, end = 4.dp, top = 4.dp, bottom = 2.dp),
                    verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                    Text(secondaryLabel[name] ?: name,
                        style = MaterialTheme.typography.titleMedium,
                        modifier = Modifier.weight(1f))
                    TextButton(onClick = { tab = 0 }, modifier = Modifier.testTag("home")) {
                        Text("\u2190 Chat")
                    }
                }
            }
            Box(Modifier.weight(1f).fillMaxWidth()) {
                when (tab) {
                    0 -> ChatScreen(vm)
                    1 -> ProviderScreen(vm, app)
                    2 -> CharacterScreen(app)
                    3 -> MemoryScreen(app)
                    4 -> LibraryScreen(app)
                    5 -> PlansScreen(app)
                    6 -> ConnectScreen(app)
                    7 -> SkillsScreen(app)
                    8 -> GitScreen(app)
                    9 -> MediaScreen(app)
                    10 -> PcScreen(app, vm.pendingPairLink, vm::consumePairLink)
                    11 -> BrowserScreen(app)
                    12 -> SerialScreen(app)
                    13 -> UpdateScreen()
                    14 -> OperationsScreen(app)
                    15 -> AutomationsScreen(app)
                    16 -> RoutingScreen(app)
                    else -> OperationsScreen(app)
                }
            }
        }
    }
    if (confirmClear) {
        AlertDialog(
            onDismissRequest = { confirmClear = false },
            title = { Text("Clear current conversation?") },
            text = { Text("This removes the messages in the current session on this device. Other sessions, memory, plans and the library are kept.") },
            confirmButton = {
                TextButton(onClick = { vm.clear(); confirmClear = false },
                    modifier = Modifier.testTag("confirm_clear")) { Text("Clear") }
            },
            dismissButton = { TextButton(onClick = { confirmClear = false }) { Text("Cancel") } },
        )
    }
}

@Composable
private fun SessionBar(vm: MainViewModel, app: KairosApp) {
    var menu by remember { mutableStateOf(false) }
    var confirmForget by remember { mutableStateOf(false) }
    var showBudget by remember { mutableStateOf(false) }
    var showUsage by remember { mutableStateOf(false) }
    var maxMessages by remember(showBudget) { mutableStateOf(app.settings.contextMaxMessages.toString()) }
    var maxChars by remember(showBudget) { mutableStateOf(app.settings.contextMaxChars.toString()) }
    var keepRecent by remember(showBudget) { mutableStateOf(app.settings.contextKeepRecent.toString()) }
    val budgetValid = (maxMessages.toIntOrNull() ?: 0) in 20..500 &&
        (maxChars.toIntOrNull() ?: 0) in 2000..200_000 &&
        (keepRecent.toIntOrNull() ?: 0) in 4..80
    Row(
        Modifier.fillMaxWidth().horizontalScroll(rememberScrollState())
            .padding(horizontal = 8.dp, vertical = 2.dp),
        horizontalArrangement = Arrangement.spacedBy(4.dp),
        verticalAlignment = androidx.compose.ui.Alignment.CenterVertically,
    ) {
        Text(
            vm.currentSessionName.ifBlank { "Loading conversations…" },
            style = MaterialTheme.typography.labelMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            maxLines = 1,
            overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
            modifier = Modifier.widthIn(max = 150.dp).testTag("session_name"),
        )
        Box {
            TextButton(enabled = vm.sessionReady && !vm.busy, onClick = { menu = true },
                contentPadding = PaddingValues(horizontal = 8.dp),
                modifier = Modifier.testTag("session_menu")) { Text("Sessions") }
            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                vm.sessions.forEach { session ->
                    DropdownMenuItem(
                        text = {
                            Text(
                                session.name + if (session.id == vm.currentSessionId) " · current" else "",
                                maxLines = 1,
                                overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
                            )
                        },
                        onClick = { menu = false; vm.switchSession(session.id) },
                    )
                }
                DropdownMenuItem(
                    text = { Text("Context budget…") },
                    onClick = { menu = false; showBudget = true },
                    modifier = Modifier.testTag("context_budget"),
                )
                DropdownMenuItem(
                    text = { Text("Usage & budgets…") },
                    onClick = { menu = false; showUsage = true },
                    modifier = Modifier.testTag("usage_budgets"),
                )
            }
        }
        TextButton(enabled = vm.sessionReady && !vm.busy, onClick = { vm.newSession() },
            contentPadding = PaddingValues(horizontal = 8.dp),
            modifier = Modifier.testTag("session_new")) { Text("New") }
        TextButton(enabled = vm.sessionReady && !vm.busy, onClick = { confirmForget = true },
            contentPadding = PaddingValues(horizontal = 8.dp),
            modifier = Modifier.testTag("session_forget")) { Text("Forget") }
    }
    if (confirmForget) {
        AlertDialog(
            onDismissRequest = { confirmForget = false },
            title = { Text("Forget this session?") },
            text = { Text("This permanently removes the current session and all its messages. Other sessions and retained memory are kept.") },
            confirmButton = {
                TextButton(onClick = { confirmForget = false; vm.forgetSession() },
                    modifier = Modifier.testTag("confirm_forget")) { Text("Forget") }
            },
            dismissButton = { TextButton(onClick = { confirmForget = false }) { Text("Cancel") } },
        )
    }
    if (showBudget) {
        AlertDialog(
            onDismissRequest = { showBudget = false },
            title = { Text("Context compaction") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("Older turns are summarized when these limits are exceeded. Recent turns stay verbatim.",
                        style = MaterialTheme.typography.bodySmall)
                    OutlinedTextField(maxMessages, { maxMessages = it.filter(Char::isDigit) },
                        label = { Text("Max messages") }, singleLine = true,
                        modifier = Modifier.testTag("context_max_messages"))
                    OutlinedTextField(maxChars, { maxChars = it.filter(Char::isDigit) },
                        label = { Text("Max characters") }, singleLine = true,
                        modifier = Modifier.testTag("context_max_chars"))
                    OutlinedTextField(keepRecent, { keepRecent = it.filter(Char::isDigit) },
                        label = { Text("Keep recent messages") }, singleLine = true,
                        modifier = Modifier.testTag("context_keep_recent"))
                }
            },
            confirmButton = {
                TextButton(enabled = budgetValid, onClick = {
                    app.settings.contextMaxMessages = maxMessages.toInt()
                    app.settings.contextMaxChars = maxChars.toInt()
                    app.settings.contextKeepRecent = keepRecent.toInt()
                    showBudget = false
                }, modifier = Modifier.testTag("context_save")) { Text("Save") }
            },
            dismissButton = { TextButton(onClick = { showBudget = false }) { Text("Cancel") } },
        )
    }
    if (showUsage) {
        val pid = app.settings.activeProvider
        val model = app.settings.model(pid)
        var warnText by remember(showUsage) { mutableStateOf(app.settings.usageWarnPercent.toString()) }
        var wildcard by remember(showUsage) { mutableStateOf(false) }
        var ruleRows by remember(showUsage) { mutableStateOf(app.usage.budgets()) }
        var limitText by remember(showUsage) {
            mutableStateOf(app.usage.budgetFor(pid, model)?.dailyTokens?.toString().orEmpty())
        }
        val total = app.usage.totalTokens()
        val buckets = app.usage.buckets()
        val limitValid = limitText.isEmpty() || (limitText.toIntOrNull() ?: -1) > 0
        val warnValid = (warnText.toIntOrNull() ?: 0) in 10..99
        AlertDialog(
            onDismissRequest = { showUsage = false },
            title = { Text("Usage & budgets") },
            text = {
                Column(
                    Modifier.heightIn(max = 460.dp).verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Text("Today: $total tokens across ${buckets.size} provider/model bucket(s).",
                        style = MaterialTheme.typography.bodySmall)
                    if (ruleRows.isEmpty()) {
                        Text("No daily budget set; calls are unlimited.",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    ruleRows.forEach { rule ->
                        Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                            Text("${rule.provider}/${rule.model} · ${rule.dailyTokens} tokens/day",
                                Modifier.weight(1f), style = MaterialTheme.typography.bodySmall)
                            TextButton(
                                onClick = {
                                    app.usage.removeBudget(rule.provider, rule.model)
                                    ruleRows = app.usage.budgets()
                                },
                                contentPadding = PaddingValues(horizontal = 6.dp),
                            ) { Text("Remove") }
                        }
                    }
                    buckets.forEach { b ->
                        Text("${b.provider}/${b.model}: ${b.total} tokens · ${b.calls} call(s)",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    Spacer(Modifier.height(4.dp))
                    Text("Daily budget for $pid", style = MaterialTheme.typography.labelMedium)
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        FilterChip(selected = !wildcard, onClick = { wildcard = false },
                            label = { Text("This model") })
                        FilterChip(selected = wildcard, onClick = { wildcard = true },
                            label = { Text("All models") })
                    }
                    OutlinedTextField(limitText, { limitText = it.filter(Char::isDigit) },
                        label = { Text("Tokens per day (empty = no limit)") }, singleLine = true,
                        modifier = Modifier.testTag("usage_limit"))
                    OutlinedTextField(warnText, { warnText = it.filter(Char::isDigit) },
                        label = { Text("Warn at % of budget") }, singleLine = true,
                        modifier = Modifier.testTag("usage_warn"))
                }
            },
            confirmButton = {
                TextButton(enabled = limitValid && warnValid, onClick = {
                    app.settings.usageWarnPercent = warnText.toInt()
                    limitText.toIntOrNull()?.let {
                        app.usage.setBudget(pid, if (wildcard) "*" else model, it)
                    }
                    ruleRows = app.usage.budgets()
                    showUsage = false
                }, modifier = Modifier.testTag("usage_save")) { Text("Save") }
            },
            dismissButton = { TextButton(onClick = { showUsage = false }) { Text("Close") } },
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ChatScreen(vm: MainViewModel) {
    var input by remember { mutableStateOf("") }
    val ctx = androidx.compose.ui.platform.LocalContext.current
    var listening by remember { mutableStateOf(false) }
    var level by remember { mutableFloatStateOf(0f) }
    var voiceMsg by remember { mutableStateOf("") }
    val app = ctx.applicationContext as KairosApp
    val system = remember {
        org.kairos.agent.voice.Listener(ctx,
            onLevel = { level = it },
            onPartial = { input = it },
            onResult = { input = it; listening = false; voiceMsg = "" },
            onError = { voiceMsg = it; listening = false })
    }
    var vosk by remember { mutableStateOf<org.kairos.agent.voice.VoskListener?>(null) }
    // Pick the recognizer: the system one, or offline Vosk when chosen or when there is no system service.
    val listener = remember {
        object {
            fun start() {
                val model = org.kairos.agent.voice.VoskModels.installed(java.io.File(app.filesDir, "vosk"))
                val engine = app.settings.voiceEngine
                val useVosk = model != null && (engine == "vosk" || (engine == "auto" && !system.available()))
                if (useVosk) {
                    (vosk ?: org.kairos.agent.voice.VoskListener(model!!,
                        level = { level = it }, partial = { input = it },
                        result = { input = it; listening = false; voiceMsg = "" },
                        fail = { voiceMsg = it; listening = false }).also { vosk = it }).start()
                } else if (engine == "vosk") { voiceMsg = "Download an offline speech model in Media & Voice first."; listening = false }
                else system.start()
            }
            fun stop() { system.stop(); vosk?.stop() }
        }
    }
    DisposableEffect(Unit) { onDispose { listener.stop() } }
    val micPermission = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.RequestPermission()) { ok ->
        if (ok) { listening = true; voiceMsg = "Listening…"; listener.start() } else voiceMsg = "Microphone permission is needed for Talk."
    }
    val list = rememberLazyListState()
    val scope = rememberCoroutineScope()
    LaunchedEffect(vm.messages.size) {
        if (vm.messages.isNotEmpty()) list.animateScrollToItem(vm.messages.lastIndex)
    }
    // Offer a quick way back to the newest message after scrolling up through history.
    val showJump = remember {
        derivedStateOf {
            val last = list.layoutInfo.visibleItemsInfo.lastOrNull()
            vm.messages.isNotEmpty() && (last == null || last.index < vm.messages.lastIndex)
        }
    }
    Column(Modifier.fillMaxSize()) {
        SessionBar(vm, app)
        Box(Modifier.weight(1f).fillMaxWidth()) {
            LazyColumn(
                Modifier.fillMaxSize().testTag("messages"),
                state = list,
                contentPadding = PaddingValues(horizontal = 10.dp, vertical = 10.dp),
            ) {
                items(vm.messages) { m -> MessageBubble(m) }
            }
            if (vm.messages.isEmpty()) {
                EmptyState(
                    glyph = "\uD83D\uDCAC",
                    title = "Hi, I'm Kairos",
                    body = "Ask a question, describe a task, or pick Plan / Execute mode to let me break it into steps.",
                    modifier = Modifier.align(androidx.compose.ui.Alignment.Center),
                    action = {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            AssistChip(onClick = { input = "Plan a small task" },
                                label = { Text("Plan a task") })
                            AssistChip(onClick = { input = "Explain this error" },
                                label = { Text("Explain an error") })
                        }
                    },
                )
            }
            if (showJump.value) {
                SmallFloatingActionButton(
                    onClick = { scope.launch { list.animateScrollToItem(vm.messages.lastIndex) } },
                    modifier = Modifier.align(androidx.compose.ui.Alignment.BottomEnd)
                        .padding(12.dp).testTag("scroll_bottom"),
                ) { Text("\u2193") }
            }
        }
        Column(Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.surfaceContainerLow)) {
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            Row(
                Modifier.fillMaxWidth().horizontalScroll(rememberScrollState())
                    .padding(horizontal = 12.dp, vertical = 6.dp),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalAlignment = androidx.compose.ui.Alignment.CenterVertically,
            ) {
                Text("Run on", style = MaterialTheme.typography.labelSmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                val pcPaired = app.remote() != null
                FilterChip(selected = vm.target == "local", onClick = { vm.target = "local" },
                    label = { Text("This phone") }, modifier = Modifier.testTag("target_local"))
                FilterChip(
                    selected = vm.target == "pc",
                    enabled = pcPaired,
                    onClick = { vm.target = "pc" },
                    label = { Text(if (pcPaired) "Paired PC" else "PC (not paired)") },
                    modifier = Modifier.testTag("target_pc"),
                )
                Spacer(Modifier.width(6.dp))
                listOf("chat" to "Chat", "plan" to "Plan", "execute" to "Execute").forEach { (id, label) ->
                    FilterChip(selected = vm.mode == id, onClick = { vm.mode = id },
                        label = { Text(label) }, modifier = Modifier.testTag("mode_$id"))
                }
                FilterChip(selected = vm.speak, onClick = { vm.toggleSpeak() },
                    label = { Text("Speak") }, modifier = Modifier.testTag("speak"))
            }
            Row(
                Modifier.fillMaxWidth().padding(start = 10.dp, end = 10.dp, bottom = 8.dp),
                verticalAlignment = androidx.compose.ui.Alignment.Bottom,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Surface(
                    shape = RoundedCornerShape(22.dp),
                    color = MaterialTheme.colorScheme.surfaceContainerHigh,
                    border = androidx.compose.foundation.BorderStroke(
                        1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.7f)),
                    modifier = Modifier.weight(1f),
                ) {
                    TextField(
                        input,
                        { input = it },
                        Modifier.fillMaxWidth().testTag("input"),
                        placeholder = { Text("Message Kairos…",
                            style = MaterialTheme.typography.bodyMedium) },
                        maxLines = 4,
                        shape = RoundedCornerShape(22.dp),
                        textStyle = MaterialTheme.typography.bodyMedium,
                        colors = TextFieldDefaults.colors(
                            focusedContainerColor = Color.Transparent,
                            unfocusedContainerColor = Color.Transparent,
                            disabledContainerColor = Color.Transparent,
                            focusedIndicatorColor = Color.Transparent,
                            unfocusedIndicatorColor = Color.Transparent,
                            disabledIndicatorColor = Color.Transparent,
                        ),
                        keyboardOptions = androidx.compose.foundation.text.KeyboardOptions(
                            imeAction = androidx.compose.ui.text.input.ImeAction.Send),
                        keyboardActions = androidx.compose.foundation.text.KeyboardActions(
                            onSend = { if (input.isNotBlank()) { vm.send(input); input = "" } }),
                    )
                }
                FilledTonalIconButton(
                    onClick = {
                        if (listening) { listener.stop(); listening = false; voiceMsg = "" }
                        else micPermission.launch(android.Manifest.permission.RECORD_AUDIO)
                    },
                    modifier = Modifier.size(46.dp).testTag("talk").semantics {
                        contentDescription = if (listening) "Stop dictation" else "Dictate"
                    },
                ) {
                    Icon(painterResource(R.drawable.ic_mic),
                        contentDescription = null,
                        tint = if (listening) MaterialTheme.colorScheme.error
                        else MaterialTheme.colorScheme.onSecondaryContainer)
                }
                FilledIconButton(
                    onClick = { vm.send(input); input = "" },
                    enabled = input.isNotBlank() && vm.sessionReady,
                    modifier = Modifier.size(46.dp).testTag("send"),
                ) {
                    Icon(painterResource(R.drawable.ic_send), contentDescription = "Send")
                }
            }
            if (listening) {
                LinearProgressIndicator(progress = { level },
                    modifier = Modifier.fillMaxWidth().padding(horizontal = 12.dp).testTag("voice_meter"))
            }
            if (voiceMsg.isNotEmpty() || vm.status.isNotEmpty()) {
                Column(Modifier.padding(horizontal = 12.dp, vertical = 2.dp)) {
                    if (voiceMsg.isNotEmpty()) StatusLine(voiceMsg, Modifier.testTag("voice_msg"))
                    if (vm.status.isNotEmpty()) StatusLine(vm.status)
                }
            }
        }
    }
}

/** One chat bubble: user turns are tinted and end-aligned, agent turns sit on the surface. */
@Composable
private fun MessageBubble(m: UiMsg) {
    val mine = m.role == "user"
    val isError = m.role == "error"
    var open by remember { mutableStateOf<org.kairos.agent.agent.Citation?>(null) }
    Column(
        Modifier.fillMaxWidth().padding(vertical = 4.dp),
        horizontalAlignment = if (mine) androidx.compose.ui.Alignment.End
        else androidx.compose.ui.Alignment.Start,
    ) {
        Row(
            verticalAlignment = androidx.compose.ui.Alignment.Top,
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            if (!mine) {
                Surface(
                    shape = RoundedCornerShape(12.dp),
                    color = if (isError) MaterialTheme.colorScheme.errorContainer
                    else MaterialTheme.colorScheme.primaryContainer,
                    modifier = Modifier.size(28.dp),
                ) {
                    Box(contentAlignment = androidx.compose.ui.Alignment.Center) {
                        Text("K", style = MaterialTheme.typography.labelMedium,
                            fontWeight = FontWeight.Bold,
                            color = if (isError) MaterialTheme.colorScheme.onErrorContainer
                            else MaterialTheme.colorScheme.onPrimaryContainer)
                    }
                }
            }
            Column(
                Modifier.widthIn(max = 320.dp),
                horizontalAlignment = if (mine) androidx.compose.ui.Alignment.End
                else androidx.compose.ui.Alignment.Start,
            ) {
                Text(
                    if (isError) "Error" else if (mine) "You" else "Kairos",
                    style = MaterialTheme.typography.labelSmall,
                    color = if (isError) MaterialTheme.colorScheme.error
                    else MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(start = 4.dp, end = 4.dp, bottom = 3.dp),
                )
                Surface(
                    shape = RoundedCornerShape(
                        topStart = if (mine) 18.dp else 6.dp,
                        topEnd = if (mine) 6.dp else 18.dp,
                        bottomStart = 18.dp,
                        bottomEnd = 18.dp,
                    ),
                    color = when {
                        isError -> MaterialTheme.colorScheme.errorContainer
                        mine -> MaterialTheme.colorScheme.primaryContainer
                        else -> MaterialTheme.colorScheme.surfaceContainerHigh
                    },
                    border = if (isError) null else androidx.compose.foundation.BorderStroke(
                        1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.45f)),
                ) {
                    androidx.compose.foundation.text.selection.SelectionContainer {
                        Text(
                            m.text.ifEmpty { "\u2026" },
                            Modifier.padding(horizontal = 13.dp, vertical = 9.dp),
                            color = when {
                                isError -> MaterialTheme.colorScheme.onErrorContainer
                                mine -> MaterialTheme.colorScheme.onPrimaryContainer
                                else -> MaterialTheme.colorScheme.onSurface
                            },
                            style = MaterialTheme.typography.bodyMedium,
                        )
                    }
                }
                if (m.citations.isNotEmpty()) {
                    Text(
                        "Sources",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(start = 2.dp, top = 5.dp),
                    )
                    Row(
                        Modifier.horizontalScroll(rememberScrollState()).testTag("citations"),
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        m.citations.forEach { c ->
                            AssistChip(
                                onClick = { open = c },
                                label = {
                                    Text("${c.id} · ${c.title.take(30)}", maxLines = 1,
                                        overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                                },
                            )
                        }
                    }
                }
            }
        }
    }
    open?.let { c ->
        AlertDialog(
            onDismissRequest = { open = null },
            title = { Text("${c.id} · ${c.kind}") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(c.title, style = MaterialTheme.typography.titleSmall)
                    androidx.compose.foundation.text.selection.SelectionContainer {
                        Text(c.snippet, style = MaterialTheme.typography.bodySmall)
                    }
                }
            },
            confirmButton = { TextButton(onClick = { open = null }) { Text("Close") } },
        )
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ProviderScreen(vm: MainViewModel, app: KairosApp) {
    val s = app.settings
    var pid by remember { mutableStateOf(s.activeProvider) }
    var url by remember(pid) { mutableStateOf(s.apiUrl(pid)) }
    var key by remember(pid) { mutableStateOf(app.secrets.get(SecureStore.apiKeyName(pid)).orEmpty()) }
    var model by remember(pid) { mutableStateOf(s.model(pid)) }
    var models by remember(pid) { mutableStateOf(s.cachedModels(pid)) }
    var saved by remember { mutableStateOf("") }
    var refreshing by remember { mutableStateOf(false) }
    var showModels by remember { mutableStateOf(false) }
    var modelFilter by remember { mutableStateOf("") }
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).testTag("provider").padding(12.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        ScreenHeader("LLM provider",
            "Any OpenAI-compatible endpoint. Keys stay on the device.")
        Providers.PRESETS.forEach { p ->
            val picked = pid == p.id
            Card(
                onClick = { if (pid != p.id) { pid = p.id; saved = ""; vm.clearStatus() } },
                modifier = Modifier.fillMaxWidth().testTag("provider_card_${p.id}"),
                colors = CardDefaults.cardColors(
                    containerColor = if (picked) MaterialTheme.colorScheme.primaryContainer
                    else MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.4f)),
            ) {
                Row(
                    Modifier.fillMaxWidth().padding(horizontal = 6.dp, vertical = 4.dp),
                    verticalAlignment = androidx.compose.ui.Alignment.CenterVertically,
                ) {
                    RadioButton(selected = picked, onClick = { pid = p.id })
                    Column(Modifier.weight(1f)) {
                        Text(p.name, style = MaterialTheme.typography.titleSmall)
                        if (s.activeProvider == p.id) {
                            Text("Active", style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.primary)
                        }
                    }
                    if (picked) Text("\u2713", color = MaterialTheme.colorScheme.primary)
                    Spacer(Modifier.width(8.dp))
                }
            }
        }
        SectionLabel("Connection")
        OutlinedTextField(url, { url = it }, Modifier.fillMaxWidth().testTag("api_url"),
            label = { Text("API URL") }, singleLine = true, shape = MaterialTheme.shapes.small)
        OutlinedTextField(key, { key = it }, Modifier.fillMaxWidth().testTag("api_key"),
            label = { Text("API key") }, singleLine = true,
            visualTransformation = PasswordVisualTransformation(), shape = MaterialTheme.shapes.small)
        OutlinedTextField(model, { model = it }, Modifier.fillMaxWidth().testTag("model_field"),
            label = { Text("Model") }, singleLine = true, shape = MaterialTheme.shapes.small,
            trailingIcon = {
                TextButton(onClick = { showModels = true }, modifier = Modifier.testTag("choose_model")) {
                    Text("\u25BE")
                }
            })
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            Button(enabled = url.isNotBlank() && model.isNotBlank(), onClick = {
                s.setApiUrl(pid, url); s.setModel(pid, model); app.secrets.put(SecureStore.apiKeyName(pid), key)
                s.activeProvider = pid; saved = "Saved. Active provider: $pid"
            }, modifier = Modifier.testTag("save_provider")) { Text("Save & activate") }
            OutlinedButton(enabled = !refreshing && url.isNotBlank(), onClick = {
                s.setApiUrl(pid, url); app.secrets.put(SecureStore.apiKeyName(pid), key)
                refreshing = true
                vm.refreshModels(pid) { models = it; refreshing = false }
            }, modifier = Modifier.testTag("refresh_models")) {
                if (refreshing) {
                    CircularProgressIndicator(Modifier.size(14.dp), strokeWidth = 2.dp)
                    Spacer(Modifier.width(6.dp))
                }
                Text("Refresh models")
            }
        }
        if (saved.isNotEmpty()) StatusLine(saved, Modifier.testTag("provider_saved"))
        if (vm.status.isNotEmpty()) StatusLine(vm.status)
        Text("API keys are encrypted with the Android Keystore and never leave the device except to the provider.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
        Spacer(Modifier.height(8.dp))
    }
    if (showModels) {
        ModalBottomSheet(
            onDismissRequest = { showModels = false },
            sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true),
        ) {
            Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
                Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                    Text("Choose a model", style = MaterialTheme.typography.titleMedium,
                        modifier = Modifier.weight(1f))
                    Text("${models.size}", style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Text("Pick one from the endpoint's list, or type a name in the field above.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                OutlinedTextField(
                    modelFilter, { modelFilter = it }, Modifier.fillMaxWidth(),
                    label = { Text("Filter models") }, singleLine = true,
                    shape = MaterialTheme.shapes.small,
                    leadingIcon = { Text("\uD83D\uDD0D") },
                )
                Spacer(Modifier.height(8.dp))
                val filtered = remember(models, modelFilter) {
                    if (modelFilter.isBlank()) models
                    else models.filter { it.contains(modelFilter, ignoreCase = true) }
                }
                LazyColumn(Modifier.fillMaxWidth().heightIn(max = 260.dp).testTag("model_sheet")) {
                    if (filtered.isEmpty()) {
                        item {
                            Text("No model matches. You can still type its name above.",
                                style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                    items(filtered) { m ->
                        Row(
                            Modifier.fillMaxWidth()
                                .clickable { model = m; showModels = false }
                                .padding(vertical = 12.dp)
                                .testTag("model_$m"),
                            verticalAlignment = androidx.compose.ui.Alignment.CenterVertically,
                        ) {
                            Text(m, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium,
                                maxLines = 1,
                                overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                            if (m == model) {
                                Text("\u2713", color = MaterialTheme.colorScheme.primary)
                            }
                        }
                        HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
                    }
                }
                Spacer(Modifier.height(12.dp))
            }
        }
    }
}

@Composable
fun CharacterScreen(app: KairosApp) {
    var active by remember { mutableStateOf(app.characters.activeId) }
    LazyColumn(
        Modifier.fillMaxSize().testTag("characters"),
        contentPadding = PaddingValues(12.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        item {
            Text("Agent characters", style = MaterialTheme.typography.titleMedium)
            Text("Each preset has its own personality and set of allowed tools. Tap one to activate it.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        items(app.characters.all) { c ->
            val selected = active == c.id
            Card(
                onClick = { app.characters.activeId = c.id; app.settings.activeCharacter = c.id; active = c.id },
                modifier = Modifier.fillMaxWidth(),
                colors = CardDefaults.cardColors(
                    containerColor = if (selected) MaterialTheme.colorScheme.primaryContainer
                    else MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.35f)),
            ) {
                Column(Modifier.padding(12.dp)) {
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        InitialAvatar(c.name)
                        Spacer(Modifier.width(10.dp))
                        Column(Modifier.weight(1f)) {
                            Text(c.name, style = MaterialTheme.typography.titleSmall)
                            Text(c.description, style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                maxLines = 2,
                                overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                        }
                        if (selected) {
                            Spacer(Modifier.width(6.dp))
                            Pill("Active", MaterialTheme.colorScheme.primary,
                                MaterialTheme.colorScheme.onPrimary)
                        }
                    }
                    val caps = c.capabilities ?: app.characters.allCapabilities
                    Spacer(Modifier.height(8.dp))
                    PillRow(caps.map { app.characters.labels[it] ?: it })
                }
            }
        }
    }
}

@Composable
fun MemoryScreen(app: KairosApp) {
    var items by remember { mutableStateOf(app.store.allMemories()) }
    var text by remember { mutableStateOf("") }
    var status by remember { mutableStateOf("") }
    Column(Modifier.fillMaxSize().padding(12.dp).testTag("memory")) {
        Text("Facts Kairos keeps between sessions (${items.size}).", style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
        Spacer(Modifier.height(8.dp))
        OutlinedTextField(text, { text = it }, Modifier.fillMaxWidth().testTag("memory_input"),
            label = { Text("Remember…") }, maxLines = 3, shape = MaterialTheme.shapes.small)
        Button(
            enabled = text.isNotBlank(),
            onClick = {
                val added = app.store.remember(text)
                items = app.store.allMemories()
                status = if (added) "Remembered." else "That is already in memory."
                if (added) text = ""
            },
            modifier = Modifier.align(androidx.compose.ui.Alignment.End).padding(top = 6.dp).testTag("memory_add"),
        ) { Text("Remember") }
        if (status.isNotEmpty()) StatusLine(status, Modifier.testTag("memory_status"))
        Spacer(Modifier.height(4.dp))
        if (items.isEmpty()) {
            EmptyState("\uD83E\uDDE0", "Nothing remembered yet",
                "Say “remember that…” in chat, or add a fact above. The agent recalls these when relevant.")
        } else {
            LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                items(items) { m ->
                    Card(Modifier.fillMaxWidth()) {
                        Row(Modifier.padding(start = 12.dp, end = 4.dp, top = 4.dp, bottom = 4.dp),
                            verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                            Text(m.content, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
                            TextButton(onClick = { app.store.forget(m.id); items = app.store.allMemories() }) {
                                Text("Forget")
                            }
                        }
                    }
                }
            }
        }
    }
}


/** Knowledge library (desktop: Library tab + "Learn from page"). */
@Composable
fun LibraryScreen(app: KairosApp) {
    var docs by remember { mutableStateOf(app.store.allDocuments()) }
    var url by remember { mutableStateOf("") }
    var query by remember { mutableStateOf("") }
    var status by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    Column(Modifier.fillMaxSize().padding(12.dp).testTag("library")) {
        ScreenHeader("Knowledge library",
            "Pages Kairos has read (${docs.size}). Add a URL or search what is already here.")
        Spacer(Modifier.height(8.dp))
        Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            OutlinedTextField(url, { url = it }, Modifier.weight(1f).testTag("learn_url"),
                label = { Text("Learn from URL") }, singleLine = true, shape = MaterialTheme.shapes.small)
            Spacer(Modifier.width(6.dp))
            Button(enabled = !busy && url.isNotBlank(), onClick = {
                busy = true; status = "Learning…"
                scope.launch {
                    status = try { val r = app.webTools.learn(url.trim()); url = ""; "Saved: ${r.title}" }
                    catch (e: Exception) { "Failed: ${e.message}" }
                    docs = app.store.allDocuments(); busy = false
                }
            }) {
                if (busy) CircularProgressIndicator(Modifier.size(16.dp), strokeWidth = 2.dp)
                else Text("Learn")
            }
        }
        Spacer(Modifier.height(6.dp))
        OutlinedTextField(
            query,
            { q -> query = q; docs = if (q.isBlank()) app.store.allDocuments() else app.store.searchDocuments(q, 50) },
            Modifier.fillMaxWidth(), label = { Text("Search library") }, singleLine = true,
            shape = MaterialTheme.shapes.small,
        )
        if (status.isNotEmpty()) StatusLine(status, isError = status.startsWith("Failed"))
        Spacer(Modifier.height(4.dp))
        if (docs.isEmpty()) {
            EmptyState("\uD83D\uDCDA", "The library is empty",
                "Share a documentation page or article and Kairos will keep a readable copy for later.")
        } else {
            LazyColumn(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                items(docs) { d ->
                    Card(Modifier.fillMaxWidth()) {
                        Column(Modifier.padding(start = 12.dp, end = 12.dp, top = 10.dp, bottom = 2.dp)) {
                            Text(d.title.ifBlank { d.url }, style = MaterialTheme.typography.titleSmall)
                            Text(d.url, style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.primary, maxLines = 1,
                                overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                            Spacer(Modifier.height(4.dp))
                            Text(d.summary.take(600), style = MaterialTheme.typography.bodySmall,
                                maxLines = 5,
                                overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                                TextButton(onClick = {
                                    app.store.deleteDocument(d.id); docs = app.store.allDocuments()
                                }) { Text("Delete") }
                            }
                        }
                    }
                }
            }
        }
    }
}


/** Durable plans (desktop: Plans panel). */
@Composable
fun PlansScreen(app: KairosApp) {
    var plans by remember { mutableStateOf(app.store.list(100)) }
    val scope = rememberCoroutineScope()
    var handoffStatus by remember { mutableStateOf("") }
    var handoffBusyId by remember { mutableStateOf<String?>(null) }
    var playbooks by remember { mutableStateOf(app.playbooks.list(100)) }
    var playbookStatus by remember { mutableStateOf("") }
    var runningPlaybookId by remember { mutableStateOf<String?>(null) }
    var saveFor by remember { mutableStateOf<org.kairos.agent.agent.Plan?>(null) }
    var saveName by remember(saveFor) { mutableStateOf("") }
    var showPlanSettings by remember { mutableStateOf(false) }
    var verifySteps by remember(showPlanSettings) { mutableStateOf(app.settings.verifyPlanSteps) }
    var maxReplansText by remember(showPlanSettings) {
        mutableStateOf(app.settings.maxReplans.toString())
    }
    LaunchedEffect(Unit) { while (true) { kotlinx.coroutines.delay(1500); plans = app.store.list(100) } }

    fun runPlaybook(pb: org.kairos.agent.data.Playbook) {
        if (runningPlaybookId != null) return
        runningPlaybookId = pb.id
        playbookStatus = "Running playbook \"${pb.name}\"…"
        app.jobs.submit(
            org.kairos.agent.jobs.Job(
                label = "playbook",
                onDone = { _, _ -> scope.launch {
                    runningPlaybookId = null
                    playbookStatus = "Playbook \"${pb.name}\" finished."
                    plans = app.store.list(100)
                } },
                onError = { _, e -> scope.launch {
                    runningPlaybookId = null
                    playbookStatus = "Playbook failed: ${e.message}"
                } },
                run = { _, progress ->
                    // Keep the turn in the conversation the user is looking at; jobs are FIFO.
                    app.chatMemory.sessionId = app.settings.activeSessionId
                    app.agent.runPlan(pb.goal, pb.steps, "execute") { progress(it) }.text
                },
            ),
        )
    }

    fun runOnPc(plan: org.kairos.agent.agent.Plan) {
        if (handoffBusyId != null) return
        val steps = plan.steps.map { it.title.trim() }.filter { it.isNotEmpty() }
        if (steps.isEmpty()) {
            handoffStatus = "Add at least one step before running this plan on the PC."
            return
        }
        if (steps.size > 20) {
            handoffStatus = "The PC accepts at most 20 steps; trim this plan first."
            return
        }
        val client = app.remote() ?: run {
            handoffStatus = "Pair a PC first."
            return
        }
        handoffBusyId = plan.id
        handoffStatus = "Submitting plan to the paired PC…"
        scope.launch {
            try {
                val jobId = withContext(Dispatchers.IO) {
                    client.planSubmit(plan.goal, steps, "execute")
                }
                var job = withContext(Dispatchers.IO) { client.job(jobId) }
                val deadline = System.currentTimeMillis() + 15 * 60_000
                while (job.status !in org.kairos.agent.remote.RemoteClient.TERMINAL_JOB_STATES) {
                    if (System.currentTimeMillis() > deadline) {
                        handoffStatus = "Still running on the PC (plan job ${job.id}); it keeps going there."
                        return@launch
                    }
                    handoffStatus = "PC plan ${job.status}: ${job.progress.ifBlank { job.id }}"
                    kotlinx.coroutines.delay(1500)
                    job = withContext(Dispatchers.IO) { client.job(jobId) }
                }
                handoffStatus = "PC plan ${job.status}: " +
                    (job.error ?: job.result ?: job.progress ?: job.outputTail).orEmpty().take(500)
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: Exception) {
                handoffStatus = "PC plan failed: ${e.message}"
            } finally {
                handoffBusyId = null
            }
        }
    }
    LazyColumn(
        Modifier.fillMaxSize().testTag("plans"),
        contentPadding = PaddingValues(12.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        item {
            Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Plans", style = MaterialTheme.typography.headlineSmall)
                    Text("Durable goals survive restarts; every step is tracked as it runs.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                TextButton(onClick = { showPlanSettings = true },
                    modifier = Modifier.testTag("plan_settings")) { Text("Settings") }
            }
            if (handoffStatus.isNotEmpty()) StatusLine(handoffStatus, Modifier.testTag("plan_handoff_status"),
                isError = handoffStatus.contains("failed", true) || handoffStatus.contains("Pair", true))
            if (playbookStatus.isNotEmpty()) StatusLine(playbookStatus,
                Modifier.testTag("playbook_status"),
                isError = playbookStatus.contains("failed", true))
        }
        item {
            SectionLabel("Playbooks (${playbooks.size})")
            if (playbooks.isEmpty()) {
                Text("Save a plan below to run it again without replanning.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        items(playbooks, key = { "pb-${it.id}" }) { pb ->
            Card(Modifier.fillMaxWidth().testTag("playbook_${pb.id}")) {
                Column(Modifier.padding(12.dp)) {
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        Text(pb.name, Modifier.weight(1f), style = MaterialTheme.typography.titleSmall,
                            maxLines = 2, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                        Pill("${pb.steps.size} steps")
                    }
                    Text(pb.goal, style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 2,
                        overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                        TextButton(
                            enabled = runningPlaybookId == null,
                            onClick = { runPlaybook(pb) },
                            modifier = Modifier.testTag("playbook_run_${pb.id}"),
                        ) { Text(if (runningPlaybookId == pb.id) "Running…" else "Run") }
                        TextButton(
                            enabled = runningPlaybookId == null,
                            onClick = {
                                app.playbooks.delete(pb.id)
                                playbooks = app.playbooks.list(100)
                                playbookStatus = "Deleted playbook \"${pb.name}\"."
                            },
                            modifier = Modifier.testTag("playbook_delete_${pb.id}"),
                        ) { Text("Delete") }
                    }
                }
            }
        }
        item { SectionLabel("Plans (${plans.size})") }
        if (plans.isEmpty()) {
            item {
                EmptyState("\uD83D\uDDD2", "No plans yet",
                    "Switch the chat to Plan or Execute mode and describe a goal. The steps appear here.")
            }
        }
        items(plans) { p ->
            val done = p.steps.count { it.status == "done" }
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(12.dp)) {
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        Text(p.goal, Modifier.weight(1f), style = MaterialTheme.typography.titleSmall)
                        Spacer(Modifier.width(6.dp))
                        val (pillColor, pillText) = when (p.status.lowercase()) {
                            "done", "complete", "completed" ->
                                MaterialTheme.colorScheme.primaryContainer to MaterialTheme.colorScheme.onPrimaryContainer
                            "failed", "error" ->
                                MaterialTheme.colorScheme.errorContainer to MaterialTheme.colorScheme.onErrorContainer
                            else -> MaterialTheme.colorScheme.surfaceVariant to MaterialTheme.colorScheme.onSurfaceVariant
                        }
                        Pill(p.status, pillColor, pillText)
                    }
                    if (p.steps.isNotEmpty()) {
                        Spacer(Modifier.height(8.dp))
                        LinearProgressIndicator(
                            progress = { done.toFloat() / p.steps.size },
                            modifier = Modifier.fillMaxWidth().height(4.dp),
                        )
                    }
                    Spacer(Modifier.height(6.dp))
                    p.steps.forEach { s ->
                        Row(Modifier.fillMaxWidth().padding(vertical = 2.dp),
                            verticalAlignment = androidx.compose.ui.Alignment.Top) {
                            Text(
                                when (s.status) {
                                    "done" -> "\u2713"; "failed", "error" -> "\u2717"
                                    "running" -> "\u25D0"; else -> "\u25CB"
                                },
                                Modifier.width(18.dp),
                                color = when (s.status) {
                                    "done" -> MaterialTheme.colorScheme.primary
                                    "failed", "error" -> MaterialTheme.colorScheme.error
                                    else -> MaterialTheme.colorScheme.onSurfaceVariant
                                },
                                style = MaterialTheme.typography.bodySmall,
                            )
                            Text("${s.idx + 1}. ${s.title}", Modifier.weight(1f),
                                style = MaterialTheme.typography.bodySmall)
                        }
                    }
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(onClick = { saveFor = p; saveName = p.goal.take(60) },
                            modifier = Modifier.weight(1f).testTag("plan_save_${p.id}")) { Text("Save") }
                        if (app.remote() != null) {
                            OutlinedButton(
                                enabled = handoffBusyId == null,
                                onClick = { runOnPc(p) },
                                modifier = Modifier.weight(1f).testTag("plan_to_pc_${p.id}"),
                            ) {
                                Text(if (handoffBusyId == p.id) "Running…" else "Run on PC")
                            }
                        }
                        TextButton(onClick = { app.store.delete(p.id); plans = app.store.list(100) }) {
                            Text("Delete")
                        }
                    }
                }
            }
        }
    }
    saveFor?.let { p ->
        AlertDialog(
            onDismissRequest = { saveFor = null },
            title = { Text("Save as playbook") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("The goal and its ${p.steps.size} step(s) are saved locally and run without replanning.",
                        style = MaterialTheme.typography.bodySmall)
                    OutlinedTextField(saveName, { saveName = it.take(120) },
                        label = { Text("Playbook name") }, singleLine = true,
                        modifier = Modifier.testTag("playbook_name"))
                }
            },
            confirmButton = {
                TextButton(enabled = saveName.isNotBlank() && p.steps.isNotEmpty(), onClick = {
                    val pb = app.playbooks.save(p.goal, p.steps.map { it.title }, saveName, p.id)
                    playbooks = app.playbooks.list(100)
                    playbookStatus = "Saved playbook \"${pb.name}\"."
                    saveFor = null
                }, modifier = Modifier.testTag("playbook_save")) { Text("Save") }
            },
            dismissButton = { TextButton(onClick = { saveFor = null }) { Text("Cancel") } },
        )
    }
    if (showPlanSettings) {
        val validReplans = (maxReplansText.toIntOrNull() ?: -1) in 0..5
        AlertDialog(
            onDismissRequest = { showPlanSettings = false },
            title = { Text("Plan execution") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        Text("Verify each step with the model", Modifier.weight(1f),
                            style = MaterialTheme.typography.bodySmall)
                        Switch(verifySteps, { verifySteps = it },
                            modifier = Modifier.testTag("plan_verify_switch"))
                    }
                    OutlinedTextField(maxReplansText, { maxReplansText = it.filter(Char::isDigit) },
                        label = { Text("Max replans (0-5)") }, singleLine = true,
                        modifier = Modifier.testTag("plan_max_replans"))
                    Text("A failed verification marks the step and adds one corrective step from the verifier. " +
                        "Unavailable verification never blocks the plan.",
                        style = MaterialTheme.typography.labelSmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            },
            confirmButton = {
                TextButton(enabled = validReplans, onClick = {
                    app.settings.verifyPlanSteps = verifySteps
                    app.settings.maxReplans = maxReplansText.toInt()
                    showPlanSettings = false
                }, modifier = Modifier.testTag("plan_settings_save")) { Text("Save") }
            },
            dismissButton = { TextButton(onClick = { showPlanSettings = false }) { Text("Cancel") } },
        )
    }
}


/** Email and Telegram setup plus an inbox (desktop: Edit -> Email / Telegram Settings, Mail panel). */
@Composable
fun ConnectScreen(app: KairosApp) {
    val s = app.settings
    val scope = rememberCoroutineScope()
    var addr by remember { mutableStateOf(s.emailAddress) }
    var pass by remember { mutableStateOf(app.secrets.get(SecureStore.EMAIL_PASSWORD).orEmpty()) }
    var imap by remember { mutableStateOf(s.imapHost) }
    var imapPort by remember { mutableStateOf(s.imapPort.toString()) }
    var smtp by remember { mutableStateOf(s.smtpHost) }
    var smtpPort by remember { mutableStateOf(s.smtpPort.toString()) }
    var mailStatus by remember { mutableStateOf("") }
    var inbox by remember { mutableStateOf<List<org.kairos.agent.email.MailItem>>(emptyList()) }
    var to by remember { mutableStateOf("") }
    var subject by remember { mutableStateOf("") }
    var body by remember { mutableStateOf("") }
    var mailBusy by remember { mutableStateOf(false) }
    val imapPortOk = imapPort.toIntOrNull()?.let { it in 1..65535 } == true
    val smtpPortOk = smtpPort.toIntOrNull()?.let { it in 1..65535 } == true
    val emailReady = addr.isNotBlank() && imap.isNotBlank() && smtp.isNotBlank() && imapPortOk && smtpPortOk

    var token by remember { mutableStateOf(app.secrets.get(SecureStore.TELEGRAM_TOKEN).orEmpty()) }
    var allowed by remember { mutableStateOf(s.telegramAllowed) }
    var tgOn by remember { mutableStateOf(s.telegramEnabled) }
    var tgStatus by remember { mutableStateOf(org.kairos.agent.telegram.TelegramService.status) }
    val tgTokenOk = org.kairos.agent.telegram.validateTokenFormat(token)
    LaunchedEffect(Unit) { while (true) { kotlinx.coroutines.delay(1000); tgStatus = org.kairos.agent.telegram.TelegramService.status } }

    fun saveEmail() {
        s.emailAddress = addr; s.imapHost = imap; s.smtpHost = smtp
        s.imapPort = imapPort.toIntOrNull() ?: 993; s.smtpPort = smtpPort.toIntOrNull() ?: 465
        app.secrets.put(SecureStore.EMAIL_PASSWORD, pass.ifEmpty { null })
    }

    var confirmKill by remember { mutableStateOf(false) }
    // One item: the whole form stays composed, so controls are reachable by a11y/tests
    // even when they are below the fold.
    LazyColumn(
        Modifier.fillMaxSize().testTag("connect"),
        contentPadding = PaddingValues(12.dp),
    ) {
        item {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("Read mail, send messages, and let Kairos answer on Telegram.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                SectionCard(title = "Email", subtitle = "IMAP / SMTP over SSL") {
                    OutlinedTextField(addr, { addr = it }, Modifier.fillMaxWidth().testTag("email_addr"),
                        label = { Text("Email address") }, singleLine = true, shape = MaterialTheme.shapes.small)
                    OutlinedTextField(pass, { pass = it }, Modifier.fillMaxWidth().testTag("email_pass"),
                        label = { Text("Password / app password") }, singleLine = true,
                        visualTransformation = PasswordVisualTransformation(), shape = MaterialTheme.shapes.small)
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        OutlinedTextField(imap, { imap = it }, Modifier.weight(2f).testTag("imap_host"),
                            label = { Text("IMAP host") }, singleLine = true, shape = MaterialTheme.shapes.small)
                        OutlinedTextField(imapPort, { imapPort = it }, Modifier.weight(1f).testTag("imap_port"),
                            label = { Text("Port") }, singleLine = true, shape = MaterialTheme.shapes.small)
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        OutlinedTextField(smtp, { smtp = it }, Modifier.weight(2f).testTag("smtp_host"),
                            label = { Text("SMTP host") }, singleLine = true, shape = MaterialTheme.shapes.small)
                        OutlinedTextField(smtpPort, { smtpPort = it }, Modifier.weight(1f).testTag("smtp_port"),
                            label = { Text("Port") }, singleLine = true, shape = MaterialTheme.shapes.small)
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(enabled = emailReady && !mailBusy, onClick = {
                            saveEmail(); mailStatus = "Saved."
                        }, modifier = Modifier.testTag("email_save")) { Text("Save") }
                        OutlinedButton(enabled = emailReady && !mailBusy, onClick = {
                            saveEmail(); mailStatus = "Reading inbox…"; mailBusy = true
                            scope.launch {
                                mailStatus = try { inbox = app.email.readMail(10); "${inbox.size} message(s)." }
                                catch (e: Exception) { "Email error: ${e.message}" }
                                finally { mailBusy = false }
                            }
                        }) { Text("Read inbox") }
                    }
                    if (mailStatus.isNotEmpty()) {
                        Text(
                            mailStatus,
                            Modifier.testTag("mail_status"),
                            style = MaterialTheme.typography.bodySmall,
                            color = if (mailStatus.contains("error", ignoreCase = true) ||
                                mailStatus.startsWith("Fail")) MaterialTheme.colorScheme.error
                            else MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }
                SectionLabel("Inbox")
                if (inbox.isEmpty()) {
                    Text("No messages loaded yet. Save your details, then tap Read inbox.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                inbox.forEach { m ->
                    Card(Modifier.fillMaxWidth()) {
                        Column(Modifier.padding(12.dp)) {
                            Text(m.subject.ifBlank { "(no subject)" }, style = MaterialTheme.typography.titleSmall)
                            Text("${m.from} · ${m.date}", style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                            Text(m.body.trim().take(400), style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
                SectionCard(title = "Compose") {
                    OutlinedTextField(to, { to = it }, Modifier.fillMaxWidth(), label = { Text("To") },
                        singleLine = true, shape = MaterialTheme.shapes.small)
                    OutlinedTextField(subject, { subject = it }, Modifier.fillMaxWidth(),
                        label = { Text("Subject") }, singleLine = true, shape = MaterialTheme.shapes.small)
                    OutlinedTextField(body, { body = it }, Modifier.fillMaxWidth().heightIn(min = 100.dp),
                        label = { Text("Message") }, shape = MaterialTheme.shapes.small)
                    Button(enabled = emailReady && to.isNotBlank() && !mailBusy, onClick = {
                        saveEmail(); mailStatus = "Sending…"; mailBusy = true
                        scope.launch {
                            mailStatus = try { app.email.sendMail(to.trim(), subject, body); body = ""; "Email sent." }
                            catch (e: Exception) { "Send error: ${e.message}" }
                            finally { mailBusy = false }
                        }
                    }) { Text("Send email") }
                }
                SectionCard(title = "Telegram bot", subtitle = "Answer commands from an allowlisted bot.") {
                    OutlinedTextField(token, { token = it }, Modifier.fillMaxWidth().testTag("tg_token"),
                        label = { Text("Bot token from @BotFather") }, singleLine = true,
                        visualTransformation = PasswordVisualTransformation(), shape = MaterialTheme.shapes.small)
                    OutlinedTextField(allowed, { allowed = it }, Modifier.fillMaxWidth(),
                        label = { Text("Allowed user IDs (comma-separated)") }, singleLine = true,
                        shape = MaterialTheme.shapes.small)
                    Text("Only these Telegram users can command KAIROS. Send /whoami to your bot to see your ID. An empty list blocks everyone.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        // Turning off is always allowed; turning on requires a valid token.
                        Switch(checked = tgOn, enabled = tgOn || tgTokenOk, onCheckedChange = { on ->
                            if (on && !tgTokenOk) {
                                tgStatus = "Enter a valid bot token before starting the bot."
                            } else {
                                app.secrets.put(SecureStore.TELEGRAM_TOKEN, token.trim().ifEmpty { null })
                                s.telegramAllowed = allowed
                                tgOn = on; s.telegramEnabled = on
                                if (on) runCatching { org.kairos.agent.telegram.TelegramService.start(app) }
                                    .onFailure { tgStatus = "Could not start the bot: ${it.message}" }
                                else org.kairos.agent.telegram.TelegramService.stop(app)
                                Unit
                            }
                        }, modifier = Modifier.testTag("tg_switch"))
                        Spacer(Modifier.width(8.dp))
                        Text(if (tgOn) "Bot on" else "Bot off")
                        Spacer(Modifier.width(8.dp))
                        Pill(if (tgOn) "Running" else "Stopped",
                            if (tgOn) MaterialTheme.colorScheme.primaryContainer
                            else MaterialTheme.colorScheme.surfaceVariant,
                            if (tgOn) MaterialTheme.colorScheme.onPrimaryContainer
                            else MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    Text("Status: $tgStatus", Modifier.testTag("tg_status"),
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    if (token.isNotBlank() && !org.kairos.agent.telegram.validateTokenFormat(token))
                        Text("Token format looks wrong (expected '<digits>:<secret>').",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.error)
                }
                SectionCard(title = "Kill switch",
                    subtitle = "Stops Kairos on this device until you open it again.") {
                    if (!confirmKill) {
                        OutlinedButton(onClick = { confirmKill = true },
                            colors = ButtonDefaults.outlinedButtonColors(contentColor = MaterialTheme.colorScheme.error)) {
                            Text("Shut down KAIROS…")
                        }
                    } else {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                            Button(onClick = { app.emergencyKill(); confirmKill = false },
                                colors = ButtonDefaults.buttonColors(containerColor = MaterialTheme.colorScheme.error)) {
                                Text("Yes, shut down")
                            }
                            TextButton(onClick = { confirmKill = false }) { Text("Cancel") }
                        }
                    }
                }
            }
        }
    }
}


/** Skills: list, create (template or LLM-generated), edit, run and delete (desktop Skills panel). */
@Composable
fun SkillsScreen(app: KairosApp) {
    val scope = rememberCoroutineScope()
    var list by remember { mutableStateOf(app.skills.listSkills()) }
    var name by remember { mutableStateOf("") }
    var desc by remember { mutableStateOf("") }
    var code by remember { mutableStateOf("") }
    var args by remember { mutableStateOf("") }
    var status by remember { mutableStateOf("") }
    var output by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var trustFor by remember { mutableStateOf<org.kairos.agent.skills.SkillInfo?>(null) }
    var trustLabel by remember(trustFor) { mutableStateOf("") }
    var keyRows by remember { mutableStateOf(app.skills.trustService()?.keys().orEmpty()) }
    fun refresh() { list = app.skills.listSkills(); keyRows = app.skills.trustService()?.keys().orEmpty() }
    fun parseArgs() = args.split(Regex("\\s+")).filter { '=' in it }.associate { it.substringBefore('=') to it.substringAfter('=') }

    LazyColumn(
        Modifier.fillMaxSize().testTag("skills"),
        contentPadding = PaddingValues(12.dp),
    ) {
        item {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                ScreenHeader("Skills",
                    "Sandboxed JavaScript with no file, network or Java access; only the `kairos` object is exposed.")
                if (list.isEmpty()) {
                    Text("No skills yet. Create one in the editor below.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                list.forEach { sk ->
                    Card(onClick = {
                        name = sk.name; desc = sk.description
                        code = app.skills.readSource(sk.name); status = "Loaded ${sk.name}."
                    }, modifier = Modifier.fillMaxWidth().testTag("skill_${sk.name}")) {
                        Column(Modifier.padding(12.dp)) {
                            Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                                Text(sk.name, Modifier.weight(1f),
                                    style = MaterialTheme.typography.titleSmall)
                                val (chipColor, chipText) = when (sk.trust.state) {
                                    org.kairos.agent.skills.SkillTrustState.VERIFIED ->
                                        MaterialTheme.colorScheme.primaryContainer to MaterialTheme.colorScheme.onPrimaryContainer
                                    org.kairos.agent.skills.SkillTrustState.UNSIGNED ->
                                        MaterialTheme.colorScheme.surfaceVariant to MaterialTheme.colorScheme.onSurfaceVariant
                                    org.kairos.agent.skills.SkillTrustState.UNTRUSTED ->
                                        MaterialTheme.colorScheme.tertiaryContainer to MaterialTheme.colorScheme.onTertiaryContainer
                                    else ->
                                        MaterialTheme.colorScheme.errorContainer to MaterialTheme.colorScheme.onErrorContainer
                                }
                                Pill(skillTrustLabel(sk.trust), chipColor, chipText)
                            }
                            if (sk.description.isNotBlank())
                                Text(sk.description, style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                            Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                                Text(
                                    when (sk.trust.state) {
                                        org.kairos.agent.skills.SkillTrustState.VERIFIED ->
                                            "Signed by ${sk.trust.label.ifBlank { "a trusted key" }}"
                                        org.kairos.agent.skills.SkillTrustState.UNSIGNED ->
                                            "No manifest; legacy skill runs with a warning"
                                        else -> sk.trust.detail
                                    },
                                    Modifier.weight(1f),
                                    style = MaterialTheme.typography.labelSmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                    maxLines = 2,
                                    overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
                                )
                                if (sk.trust.state != org.kairos.agent.skills.SkillTrustState.VERIFIED) {
                                    TextButton(onClick = { trustFor = sk; trustLabel = "" },
                                        contentPadding = PaddingValues(horizontal = 6.dp),
                                        modifier = Modifier.testTag("skill_trust_${sk.name}")) {
                                        Text("Review")
                                    }
                                }
                            }
                        }
                    }
                }
                SectionCard(title = "Skill editor",
                    subtitle = "Pick a skill above to load it, or write a new one.") {
                    OutlinedTextField(name, { name = it.lowercase() }, Modifier.fillMaxWidth().testTag("skill_name"),
                        label = { Text("Name (a-z, 0-9, _)") }, singleLine = true, shape = MaterialTheme.shapes.small)
                    OutlinedTextField(desc, { desc = it }, Modifier.fillMaxWidth(),
                        label = { Text("Description") }, shape = MaterialTheme.shapes.small)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(enabled = !busy, onClick = {
                            code = org.kairos.agent.skills.SkillManager.template(name, desc)
                        }) { Text("Template") }
                        OutlinedButton(enabled = !busy && name.isNotBlank() && desc.isNotBlank(), onClick = {
                            if (!app.characters.can("skills_manage")) {
                                status = "Not permitted: skills manage."
                                return@OutlinedButton
                            }
                            busy = true; status = "Generating…"
                            scope.launch {
                                try {
                                    code = app.generateSkill(name, desc)
                                    status = "Review the code, then Save."
                                } catch (e: Exception) {
                                    status = "Generation failed: ${e.message}"
                                } finally { busy = false }
                            }
                        }) { Text("Generate with AI") }
                    }
                    OutlinedTextField(code, { code = it }, Modifier.fillMaxWidth()
                        .heightIn(min = 160.dp).testTag("skill_code"),
                        label = { Text("Code") },
                        textStyle = LocalTextStyle.current.copy(fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace),
                        shape = MaterialTheme.shapes.small)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(enabled = !busy && name.isNotBlank() && code.isNotBlank(), onClick = {
                            status = if (!app.characters.can("skills_manage")) "Not permitted: skills manage." else
                                try { app.skills.saveSource(name, code); refresh(); "Saved $name." }
                                catch (e: Exception) { "Save failed: ${e.message}" }
                        }, modifier = Modifier.weight(1f).testTag("skill_save")) { Text("Save & sign") }
                        OutlinedButton(enabled = !busy && name.isNotBlank(), onClick = {
                            status = if (!app.characters.can("skills_manage")) "Not permitted: skills manage." else
                                try { if (app.skills.deleteSkill(name)) { refresh(); code = ""; "Deleted $name." } else "Not found." }
                                catch (e: Exception) { "Delete failed: ${e.message}" }
                        }, modifier = Modifier.weight(1f)) { Text("Delete") }
                    }
                    OutlinedTextField(args, { args = it }, Modifier.fillMaxWidth(),
                        label = { Text("Arguments: key=value key2=value2") }, singleLine = true,
                        shape = MaterialTheme.shapes.small)
                    Button(enabled = !busy && name.isNotBlank(), onClick = {
                        when {
                            !app.characters.can("skills_run") -> status = "Not permitted: skills run."
                            !app.characters.allowsSkill(name) -> status = "This character may not run '$name'."
                            else -> {
                                status = "Running…"; output = ""; busy = true
                                scope.launch {
                                    try { output = app.queued("skill") { app.skills.runSkill(name, parseArgs()) }; status = "Done." }
                                    catch (e: Exception) { status = "Skill error: ${e.message}" }
                                    finally { busy = false }
                                }
                            }
                        }
                    }, modifier = Modifier.fillMaxWidth().testTag("skill_run")) { Text("Run skill") }
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        if (busy) {
                            CircularProgressIndicator(Modifier.size(14.dp), strokeWidth = 2.dp)
                            Spacer(Modifier.width(8.dp))
                        }
                        if (status.isNotEmpty()) {
                            StatusLine(status, Modifier.testTag("skill_status"),
                                isError = status.contains("error", true) || status.contains("failed", true) ||
                                    status.startsWith("Not permitted"))
                        }
                    }
                    if (output.isNotEmpty()) SelectionContainerText(output)
                }
                SectionCard(title = "Trusted publisher keys (${keyRows.size})",
                    subtitle = "Revoking a key blocks every skill it signed") {
                    if (keyRows.isEmpty()) {
                        Text("No publisher keys yet. Saving a skill signs it with this device's key.",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    keyRows.forEach { key ->
                        Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text(key.label + if (key.revoked) " · revoked" else "",
                                    style = MaterialTheme.typography.bodySmall)
                                Text(fingerprint(key.keyId),
                                    style = MaterialTheme.typography.labelSmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                            if (key.revoked) {
                                TextButton(onClick = {
                                    app.skills.trustService()?.restore(key.keyId); refresh()
                                    status = "Key trusted again."
                                }, contentPadding = PaddingValues(horizontal = 6.dp),
                                    modifier = Modifier.testTag("trust_restore_${key.keyId}")) {
                                    Text("Trust again")
                                }
                            } else {
                                TextButton(onClick = {
                                    app.skills.trustService()?.revoke(key.keyId); refresh()
                                    status = "Key ${fingerprint(key.keyId)} revoked."
                                }, contentPadding = PaddingValues(horizontal = 6.dp),
                                    modifier = Modifier.testTag("trust_revoke_${key.keyId}")) {
                                    Text("Revoke")
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    trustFor?.let { sk ->
        val service = app.skills.trustService()
        val manifest = app.skills.readManifest(sk.name)
        AlertDialog(
            onDismissRequest = { trustFor = null },
            title = { Text("Skill trust: ${sk.name}") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(skillTrustLabel(sk.trust) + " — " + sk.trust.detail,
                        style = MaterialTheme.typography.bodySmall)
                    if (sk.trust.keyId.isNotBlank()) {
                        Text("Publisher key: ${fingerprint(sk.trust.keyId)}",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    when (sk.trust.state) {
                        org.kairos.agent.skills.SkillTrustState.UNTRUSTED -> {
                            Text("Only trust this key if you know where the skill came from. " +
                                "Trusted publishers can update their skills without another prompt.",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                            OutlinedTextField(trustLabel, { trustLabel = it.take(60) },
                                label = { Text("Label (optional)") }, singleLine = true,
                                modifier = Modifier.testTag("trust_label"))
                        }
                        org.kairos.agent.skills.SkillTrustState.TAMPERED,
                        org.kairos.agent.skills.SkillTrustState.INVALID -> {
                            Text("The source no longer matches its signature. Re-signing accepts the " +
                                "current code as written by this device.",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        else -> {}
                    }
                }
            },
            confirmButton = {
                when (sk.trust.state) {
                    org.kairos.agent.skills.SkillTrustState.UNTRUSTED -> TextButton(
                        enabled = manifest != null,
                        onClick = {
                            service?.trust(manifest!!, trustLabel); refresh()
                            status = "Publisher trusted."
                            trustFor = null
                        },
                        modifier = Modifier.testTag("trust_confirm"),
                    ) { Text("Trust publisher") }
                    org.kairos.agent.skills.SkillTrustState.TAMPERED,
                    org.kairos.agent.skills.SkillTrustState.INVALID -> TextButton(
                        onClick = {
                            runCatching { app.skills.saveSource(sk.name, app.skills.readSource(sk.name)) }
                            refresh(); status = "Re-signed ${sk.name} with this device."
                            trustFor = null
                        },
                        modifier = Modifier.testTag("trust_resign"),
                    ) { Text("Re-sign") }
                    org.kairos.agent.skills.SkillTrustState.REVOKED -> TextButton(
                        enabled = sk.trust.keyId.isNotBlank(),
                        onClick = {
                            service?.restore(sk.trust.keyId); refresh()
                            status = "Key trusted again."
                            trustFor = null
                        },
                    ) { Text("Trust again") }
                    org.kairos.agent.skills.SkillTrustState.VERIFIED -> TextButton(
                        enabled = sk.trust.keyId.isNotBlank(),
                        onClick = {
                            service?.revoke(sk.trust.keyId); refresh()
                            status = "Key revoked."
                            trustFor = null
                        },
                    ) { Text("Revoke key") }
                    else -> TextButton(onClick = { trustFor = null }) { Text("Close") }
                }
            },
            dismissButton = { TextButton(onClick = { trustFor = null }) { Text("Close") } },
        )
    }
}

private fun skillTrustLabel(trust: org.kairos.agent.skills.SkillTrust): String = when (trust.state) {
    org.kairos.agent.skills.SkillTrustState.VERIFIED -> "verified"
    org.kairos.agent.skills.SkillTrustState.UNSIGNED -> "unsigned"
    org.kairos.agent.skills.SkillTrustState.UNTRUSTED -> "untrusted"
    org.kairos.agent.skills.SkillTrustState.REVOKED -> "revoked"
    org.kairos.agent.skills.SkillTrustState.TAMPERED -> "tampered"
    org.kairos.agent.skills.SkillTrustState.INVALID -> "invalid"
}

private fun fingerprint(keyId: String): String =
    if (keyId.length <= 16) keyId else keyId.chunked(4).take(4).joinToString(":")

@Composable
private fun SelectionContainerText(text: String) {
    androidx.compose.foundation.text.selection.SelectionContainer {
        Text(text, Modifier.padding(top = 8.dp).testTag("skill_output"))
    }
}


/** Git workflows with JGit (desktop: Git panel / git_tool.py). Repos live in the app's private storage. */
@Composable
fun GitScreen(app: KairosApp) {
    val s = app.settings
    val scope = rememberCoroutineScope()
    var enabled by remember { mutableStateOf(s.gitEnabled) }
    var allowPull by remember { mutableStateOf(s.gitAllowPull) }
    var allowPush by remember { mutableStateOf(s.gitAllowPush) }
    var authorName by remember { mutableStateOf(s.gitAuthorName) }
    var authorEmail by remember { mutableStateOf(s.gitAuthorEmail) }
    var token by remember { mutableStateOf(app.secrets.get(SecureStore.GIT_TOKEN).orEmpty()) }
    var repo by remember { mutableStateOf(s.gitActiveRepo) }
    var cloneUrl by remember { mutableStateOf("") }
    var message by remember { mutableStateOf("") }
    var branch by remember { mutableStateOf("") }
    var out by remember { mutableStateOf("") }
    val repos = remember(out) { app.git.root.listFiles { f -> java.io.File(f, ".git").isDirectory }?.map { it.name }?.sorted().orEmpty() }

    fun save() {
        s.gitEnabled = enabled; s.gitAllowPull = allowPull; s.gitAllowPush = allowPush
        s.gitAuthorName = authorName; s.gitAuthorEmail = authorEmail; s.gitActiveRepo = repo
        app.secrets.put(SecureStore.GIT_TOKEN, token.trim().ifEmpty { null })
    }
    fun op(label: String, block: () -> String) {
        save()
        if (!app.characters.can("git_ops")) { out = "'${app.characters.active().name}' is not permitted to use git."; return }
        out = "$label…"
        scope.launch { out = try { kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) { block() } } catch (e: Exception) { "Git error: ${e.message}" } }
    }
    @Composable fun Toggle(label: String, v: Boolean, tag: String, set: (Boolean) -> Unit) =
        Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            Switch(checked = v, onCheckedChange = { set(it); save() }, modifier = Modifier.testTag(tag)); Spacer(Modifier.width(8.dp)); Text(label)
        }

    LazyColumn(
        Modifier.fillMaxSize().testTag("git"),
        contentPadding = PaddingValues(12.dp),
    ) {
        item {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("Repositories live in the app's private storage. Push is opt-in and never forced.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                SectionCard(title = "Access") {
                    Toggle("Git enabled", enabled, "git_enabled") { enabled = it }
                    Toggle("Allow pull / clone", allowPull, "git_pull_ok") { allowPull = it }
                    Toggle("Allow push (never forced)", allowPush, "git_push_ok") { allowPush = it }
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        OutlinedTextField(authorName, { authorName = it }, Modifier.weight(1f),
                            label = { Text("Author name") }, singleLine = true, shape = MaterialTheme.shapes.small)
                        OutlinedTextField(authorEmail, { authorEmail = it }, Modifier.weight(1f),
                            label = { Text("Author email") }, singleLine = true, shape = MaterialTheme.shapes.small)
                    }
                    OutlinedTextField(token, { token = it }, Modifier.fillMaxWidth(),
                        label = { Text("HTTPS token (for private repos / push)") }, singleLine = true,
                        visualTransformation = PasswordVisualTransformation(), shape = MaterialTheme.shapes.small)
                }
                SectionLabel("Repository")
                OutlinedTextField(repo, { repo = it.trim() }, Modifier.fillMaxWidth().testTag("git_repo"),
                    label = { Text("Repository folder") }, singleLine = true, shape = MaterialTheme.shapes.small)
                if (repos.isNotEmpty()) {
                    Row(Modifier.horizontalScroll(rememberScrollState())) {
                        repos.forEach { r ->
                            AssistChip(onClick = { repo = r; save() }, label = { Text(r) },
                                modifier = Modifier.padding(end = 4.dp))
                        }
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    OutlinedButton(enabled = repo.isNotBlank(), onClick = { op("Initializing") { app.git.init(repo) } },
                        modifier = Modifier.testTag("git_init")) { Text("Init") }
                    OutlinedButton(enabled = repo.isNotBlank(), onClick = { op("Status") { app.git.summary(repo) } },
                        modifier = Modifier.testTag("git_status")) { Text("Status") }
                    OutlinedButton(enabled = repo.isNotBlank(), onClick = { op("Log") { app.git.log(20, repo) } },
                        modifier = Modifier.testTag("git_log")) { Text("Log") }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    OutlinedButton(enabled = repo.isNotBlank(), onClick = { op("Diff") { app.git.diff(false, null, repo) } }) { Text("Diff") }
                    OutlinedButton(enabled = repo.isNotBlank(), onClick = { op("Branches") { app.git.branches(repo) } }) { Text("Branches") }
                    OutlinedButton(enabled = repo.isNotBlank(), onClick = { op("Remotes") { app.git.remotes(repo) } }) { Text("Remotes") }
                }
                SectionCard(title = "Clone") {
                    OutlinedTextField(cloneUrl, { cloneUrl = it }, Modifier.fillMaxWidth(),
                        label = { Text("Clone https:// URL") }, singleLine = true, shape = MaterialTheme.shapes.small)
                    OutlinedButton(enabled = cloneUrl.isNotBlank() && repo.isNotBlank() && allowPull, onClick = {
                        op("Cloning") { app.git.clone(cloneUrl.trim(), repo) }
                    }) { Text("Clone into folder") }
                }
                SectionLabel("Commit")
                OutlinedTextField(message, { message = it }, Modifier.fillMaxWidth().testTag("git_message"),
                    label = { Text("Commit message") }, shape = MaterialTheme.shapes.small)
                Button(enabled = repo.isNotBlank() && message.isNotBlank(), onClick = {
                    op("Committing") { app.git.commit(message, addAll = true, repo = repo).also { message = "" } }
                }, modifier = Modifier.testTag("git_commit")) { Text("Stage all & commit") }
                SectionLabel("Branches")
                OutlinedTextField(branch, { branch = it }, Modifier.fillMaxWidth(),
                    label = { Text("Branch") }, singleLine = true, shape = MaterialTheme.shapes.small)
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    OutlinedButton(enabled = repo.isNotBlank() && branch.isNotBlank(), onClick = {
                        op("Creating branch") { app.git.createBranch(branch, true, repo) }
                    }) { Text("New branch") }
                    OutlinedButton(enabled = repo.isNotBlank() && branch.isNotBlank(), onClick = {
                        op("Checking out") { app.git.checkout(branch, repo) }
                    }) { Text("Checkout") }
                }
                SectionLabel("Sync")
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    OutlinedButton(enabled = repo.isNotBlank() && allowPull, onClick = { op("Pulling") { app.git.pull(repo) } }) {
                        Text("Pull (ff-only)")
                    }
                    OutlinedButton(enabled = repo.isNotBlank() && allowPush, onClick = { op("Pushing") { app.git.push("origin", null, repo) } }) {
                        Text("Push")
                    }
                }
                if (out.isNotEmpty()) {
                    Surface(
                        shape = MaterialTheme.shapes.small,
                        color = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.4f),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        androidx.compose.foundation.text.selection.SelectionContainer {
                            Text(
                                out,
                                Modifier.padding(10.dp).testTag("git_out"),
                                style = MaterialTheme.typography.bodySmall.copy(
                                    fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace),
                            )
                        }
                    }
                }
            }
        }
    }
}


/** Media downloads (desktop MediaDownloader + media library) and voice settings, including the Vosk model. */
@Composable
fun MediaScreen(app: KairosApp) {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val scope = rememberCoroutineScope()
    var url by remember { mutableStateOf("") }
    var progress by remember { mutableFloatStateOf(-1f) }
    var pcProgress by remember { mutableFloatStateOf(-1f) }
    var pcBusy by remember { mutableStateOf(false) }
    var line by remember { mutableStateOf("") }
    var procId by remember { mutableStateOf<String?>(null) }
    var library by remember { mutableStateOf(app.media.index.prune().sortedByDescending { it.createdAt }) }
    var engine by remember { mutableStateOf(app.settings.voiceEngine) }
    var modelUrl by remember { mutableStateOf(app.settings.voskModelUrl) }
    val voskDir = java.io.File(app.filesDir, "vosk")
    var voskReady by remember { mutableStateOf(org.kairos.agent.voice.VoskModels.installed(voskDir) != null) }
    var voskMsg by remember { mutableStateOf("") }
    val systemAvailable = remember { android.speech.SpeechRecognizer.isRecognitionAvailable(ctx) }
    val mediaAvailable = remember { app.media.available() }
    // User-chosen folder for exported copies (SAF). The picker grants access to just
    // this folder, so no broad storage permission is required.
    var treeUri by remember { mutableStateOf(app.settings.mediaTreeUri) }
    var treeName by remember { mutableStateOf(app.settings.mediaTreeName) }
    var locationMsg by remember { mutableStateOf("") }
    val folderPicker = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.OpenDocumentTree()) { uri ->
        if (uri != null) {
            runCatching {
                val previous = treeUri
                app.mediaExports.persist(uri)
                require(app.mediaExports.canWrite(uri)) { "That folder does not allow new files." }
                val name = app.mediaExports.folderName(uri)
                app.settings.mediaTreeUri = uri.toString()
                app.settings.mediaTreeName = name
                treeUri = uri.toString(); treeName = name
                if (previous.isNotBlank() && previous != uri.toString())
                    runCatching { app.mediaExports.release(android.net.Uri.parse(previous)) }
                locationMsg = "New downloads will also be saved to $name."
            }.onFailure {
                runCatching { app.mediaExports.release(uri) }
                locationMsg = "Kairos can't save to that folder: ${it.message}"
            }
        }
    }

    fun start(fmt: String) {
        if (!app.characters.can("download_media")) { line = "'${app.characters.active().name}' is not permitted to download media."; return }
        if (app.settings.offlineMode) { line = "Offline mode is enabled; media download is disabled."; return }
        val id = java.util.UUID.randomUUID().toString(); procId = id; progress = 0f; line = "Preparing yt-dlp (first run unpacks it)…"
        app.mediaScope.launch {
            val msg = try {
                val m = app.media.download(url, fmt, id) { p, l -> scope.launch { progress = p / 100f; line = l } }
                val tree = app.settings.mediaTreeUri
                if (tree.isNotBlank()) {
                    scope.launch { line = "Saving to ${app.settings.mediaTreeName.ifBlank { "the chosen folder" }}…" }
                    runCatching { app.mediaExports.export(android.net.Uri.parse(tree), m) }.fold(
                        onSuccess = { e ->
                            app.media.index.add(m.copy(
                                exportedUri = e.uri.toString(),
                                exportedName = e.name,
                                exportedFolder = e.folder,
                            ))
                            "Saved: ${m.title} (${e.folder})"
                        },
                        onFailure = { e ->
                            "Downloaded to app storage, but the chosen folder failed: ${e.message}"
                        },
                    )
                } else "Saved: ${m.title}"
            } catch (e: Exception) { "Download error: ${e.message}" }
            scope.launch { line = msg; progress = -1f; procId = null; library = app.media.index.list().sortedByDescending { it.createdAt } }
        }
    }
    fun startPc(fmt: String) {
        if (!app.characters.can("download_media")) {
            line = "'${app.characters.active().name}' is not permitted to download media."
            return
        }
        if (app.remote() == null) { line = "Pair a PC first."; return }
        if (url.isBlank()) { line = "Enter a video page URL first."; return }
        pcBusy = true; pcProgress = 0f; line = "Requesting the download from the paired PC…"
        app.mediaScope.launch {
            val msg = try {
                val m = app.downloadFromPc(url, fmt) { p -> scope.launch { pcProgress = p } }
                library = app.media.index.list().sortedByDescending { it.createdAt }
                if (m.exportedFolder.isNullOrBlank()) "Downloaded from PC: ${m.title}"
                else "Downloaded from PC and saved to ${m.exportedFolder}: ${m.title}"
            } catch (e: Exception) {
                "PC download error: ${e.message}"
            }
            scope.launch { line = msg; pcProgress = -1f; pcBusy = false; library = app.media.index.list().sortedByDescending { it.createdAt } }
        }
    }
    fun open(item: org.kairos.agent.media.MediaItem, share: Boolean) = runCatching {
        val local = java.io.File(item.path)
        val uri = if (local.isFile) {
            androidx.core.content.FileProvider.getUriForFile(ctx, ctx.packageName + ".files", local)
        } else {
            item.exportedUri?.let { android.net.Uri.parse(it) }
                ?: throw IllegalStateException("The file is no longer available.")
        }
        val mime = if (item.type == "audio") "audio/mpeg" else "video/mp4"
        val i = if (share) android.content.Intent(android.content.Intent.ACTION_SEND).setType(mime).putExtra(android.content.Intent.EXTRA_STREAM, uri)
                else android.content.Intent(android.content.Intent.ACTION_VIEW).setDataAndType(uri, mime)
        ctx.startActivity(android.content.Intent.createChooser(i.addFlags(android.content.Intent.FLAG_GRANT_READ_URI_PERMISSION), item.title)
            .addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK))
    }.onFailure { line = "Can't open: ${it.message}" }

    LazyColumn(
        Modifier.fillMaxSize().testTag("media"),
        contentPadding = PaddingValues(12.dp),
    ) {
        item {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("Download audio or video on this device, and choose how Kairos listens.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                SectionCard(
                    title = "Download location",
                    subtitle = if (treeUri.isBlank()) "App storage only"
                    else treeName.ifBlank { "Selected folder" },
                ) {
                    Text(
                        if (treeUri.isBlank())
                            "Downloads stay inside Kairos. Choose a folder (Downloads, Music, …) to also keep a copy that the Files app and other apps can see."
                        else "A copy of each new download is saved to this folder. You can change it at any time.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(onClick = { folderPicker.launch(null) },
                            modifier = Modifier.testTag("choose_media_folder")) {
                            Text(if (treeUri.isBlank()) "Choose folder" else "Change folder")
                        }
                        if (treeUri.isNotBlank()) {
                            OutlinedButton(onClick = {
                                val previous = treeUri
                                app.settings.mediaTreeUri = ""
                                app.settings.mediaTreeName = ""
                                treeUri = ""; treeName = ""; locationMsg = "Using app storage."
                                if (previous.isNotBlank())
                                    runCatching { app.mediaExports.release(android.net.Uri.parse(previous)) }
                            }) { Text("Use app storage") }
                        }
                    }
                    if (locationMsg.isNotEmpty()) {
                        StatusLine(locationMsg, Modifier.testTag("media_location_status"),
                            isError = locationMsg.contains("can't", true) ||
                                locationMsg.contains("failed", true))
                    }
                }
                SectionCard(
                    title = "Download",
                    subtitle = if (mediaAvailable) "yt-dlp runs on this device." else "Not available in this build.",
                ) {
                    if (!mediaAvailable) {
                        Text("On-device download is off in this build (no yt-dlp). Install the 'full' build, or download on the paired PC.",
                            color = MaterialTheme.colorScheme.error,
                            style = MaterialTheme.typography.bodySmall)
                    }
                    OutlinedTextField(url, { url = it }, Modifier.fillMaxWidth().testTag("media_url"),
                        label = { Text("Video page URL") }, singleLine = true, shape = MaterialTheme.shapes.small)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Button(
                            enabled = mediaAvailable && url.isNotBlank() && procId == null,
                            onClick = { start("mp3") },
                            modifier = Modifier.weight(1f).testTag("media_mp3"),
                        ) { Text("MP3 (audio)") }
                        Button(
                            enabled = mediaAvailable && url.isNotBlank() && procId == null,
                            onClick = { start("mp4") },
                            modifier = Modifier.weight(1f).testTag("media_mp4"),
                        ) { Text("MP4 (video)") }
                    }
                    if (procId != null) {
                        OutlinedButton(onClick = { procId?.let { app.media.cancel(it) } },
                            modifier = Modifier.fillMaxWidth()) { Text("Cancel download") }
                    }
                    if (progress >= 0f) {
                        LinearProgressIndicator(progress = { progress.coerceIn(0f, 1f) },
                            modifier = Modifier.fillMaxWidth().padding(top = 4.dp))
                    }
                    if (app.remote() != null) {
                        Spacer(Modifier.height(8.dp))
                        Text("Download on the paired PC",
                            style = MaterialTheme.typography.labelMedium,
                            color = MaterialTheme.colorScheme.primary)
                        Text("The PC downloads with its own yt-dlp; the verified file is copied to this phone and the chosen folder.",
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            OutlinedButton(
                                enabled = url.isNotBlank() && !pcBusy && procId == null &&
                                    app.characters.can("download_media"),
                                onClick = { startPc("mp3") },
                                modifier = Modifier.weight(1f).testTag("pc_media_mp3"),
                            ) { Text("PC MP3") }
                            OutlinedButton(
                                enabled = url.isNotBlank() && !pcBusy && procId == null &&
                                    app.characters.can("download_media"),
                                onClick = { startPc("mp4") },
                                modifier = Modifier.weight(1f).testTag("pc_media_mp4"),
                            ) { Text("PC MP4") }
                        }
                        if (pcProgress >= 0f) {
                            LinearProgressIndicator(progress = { pcProgress.coerceIn(0f, 1f) },
                                modifier = Modifier.fillMaxWidth().padding(top = 4.dp).testTag("pc_media_progress"))
                        }
                    }
                    if (line.isNotEmpty()) {
                        Text(line, Modifier.testTag("media_status"), maxLines = 3,
                            style = MaterialTheme.typography.bodySmall,
                            color = if (line.contains("error", true) || line.startsWith("Update failed"))
                                MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    OutlinedButton(enabled = mediaAvailable, onClick = {
                        line = "Updating yt-dlp…"
                        app.mediaScope.launch {
                            val r = runCatching { app.media.ensureInit(); org.kairos.agent.media.MediaEngines.update(app) }
                            scope.launch {
                                line = r.fold({ "yt-dlp: $it (${app.media.version() ?: "?"})" },
                                    { "Update failed: ${it.message}" })
                            }
                        }
                    }) { Text("Update yt-dlp") }
                }
                SectionLabel("Library (${library.size})")
                if (library.isEmpty()) {
                    Text("No downloads yet. Saved audio and video appear here.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                library.forEach { m ->
                    Card(Modifier.fillMaxWidth()) {
                        Column(Modifier.padding(start = 12.dp, end = 6.dp, top = 10.dp, bottom = 2.dp)) {
                            Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                                Text((if (m.type == "audio") "\u266A " else "\u25B6 ") + m.title,
                                    Modifier.weight(1f), style = MaterialTheme.typography.titleSmall,
                                    maxLines = 2, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                                Spacer(Modifier.width(6.dp))
                                Pill(if (m.type == "audio") "Audio" else "Video")
                            }
                            if (!m.exportedFolder.isNullOrBlank()) {
                                Text("Saved to ${m.exportedFolder}",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = MaterialTheme.colorScheme.primary,
                                    maxLines = 1,
                                    overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                            }
                            Row(horizontalArrangement = Arrangement.End, modifier = Modifier.fillMaxWidth()) {
                                TextButton(onClick = { open(m, false) }) { Text("Open") }
                                TextButton(onClick = { open(m, true) }) { Text("Share") }
                                TextButton(onClick = {
                                    m.exportedUri?.let { uri ->
                                        runCatching {
                                            android.provider.DocumentsContract.deleteDocument(
                                                ctx.contentResolver, android.net.Uri.parse(uri))
                                        }
                                    }
                                    app.media.index.remove(m.id)
                                    library = app.media.index.list().sortedByDescending { it.createdAt }
                                }) { Text("Delete") }
                            }
                        }
                    }
                }
                SectionCard(title = "Voice input",
                    subtitle = if (systemAvailable) "System speech recognition is available."
                    else "No system recogniser on this device - use offline (Vosk).") {
                    listOf("auto" to "Automatic", "system" to "System recognizer", "vosk" to "Offline (Vosk)")
                        .forEach { (id, label) ->
                            Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                                RadioButton(selected = engine == id, onClick = {
                                    engine = id; app.settings.voiceEngine = id
                                }, modifier = Modifier.testTag("voice_$id"))
                                Text(label)
                            }
                        }
                    OutlinedTextField(modelUrl, { modelUrl = it }, Modifier.fillMaxWidth(),
                        label = { Text("Vosk model URL (zip)") }, singleLine = true,
                        shape = MaterialTheme.shapes.small)
                    Text("Models for other languages: alphacephei.com/vosk/models",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Row(
                        Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                        verticalAlignment = androidx.compose.ui.Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Button(enabled = modelUrl.isNotBlank(), onClick = {
                            app.settings.voskModelUrl = modelUrl; voskMsg = "Downloading model…"
                            app.mediaScope.launch {
                                val r = runCatching {
                                    org.kairos.agent.voice.VoskModels.download(modelUrl, voskDir) { d, t ->
                                        if (d % (1 shl 20) < 65536) scope.launch {
                                            voskMsg = if (t > 0) "Downloading model… ${d * 100 / t}%"
                                            else "Downloading… ${d shr 20} MB"
                                        }
                                    }
                                }
                                scope.launch {
                                    voskReady = r.isSuccess
                                    voskMsg = r.fold({ "Offline model installed." },
                                        { "Model download failed: ${it.message}" })
                                }
                            }
                        }) { Text(if (voskReady) "Re-download model" else "Download model") }
                        if (voskReady) {
                            Pill("Installed", MaterialTheme.colorScheme.primaryContainer,
                                MaterialTheme.colorScheme.onPrimaryContainer)
                            OutlinedButton(onClick = {
                                java.io.File(voskDir, "model").deleteRecursively()
                                voskReady = false; voskMsg = "Model removed."
                            }) { Text("Remove") }
                        }
                    }
                    if (voskMsg.isNotEmpty()) StatusLine(voskMsg,
                        isError = voskMsg.contains("failed", true))
                }
            }
        }
    }
}


/** Control a desktop Kairos over the LAN (desktop: kairos/remote_api.py). */
@Composable
fun PcScreen(app: KairosApp, incomingLink: String? = null, onIncomingConsumed: () -> Unit = {}) {
    val scope = rememberCoroutineScope()
    var link by remember { mutableStateOf(app.secrets.get(SecureStore.REMOTE_PAIRING).orEmpty()) }
    LaunchedEffect(incomingLink) {
        if (incomingLink != null) {
            link = incomingLink
            onIncomingConsumed()
        }
    }
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val pairing = remember(link) { runCatching { org.kairos.agent.remote.PairingLink.parse(link) }.getOrNull() }
    // Use an installed ZXing-compatible scanner; no camera library is bundled in the APK.
    val qrIntent = remember {
        android.content.Intent("com.google.zxing.client.android.SCAN")
            .putExtra("SCAN_MODE", "QR_CODE")
    }
    val hasQrScanner = remember {
        ctx.packageManager.queryIntentActivities(qrIntent, 0).isNotEmpty()
    }
    val qrLauncher = androidx.activity.compose.rememberLauncherForActivityResult(
        androidx.activity.result.contract.ActivityResultContracts.StartActivityForResult(),
    ) { result ->
        val text = result.data?.getStringExtra("SCAN_RESULT")
        if (result.resultCode == android.app.Activity.RESULT_OK && !text.isNullOrBlank()) link = text
    }
    var status by remember { mutableStateOf("") }
    var prompt by remember { mutableStateOf("") }
    var mode by remember { mutableStateOf("chat") }
    var output by remember { mutableStateOf("") }
    var showAddress by remember { mutableStateOf(false) }
    var editHost by remember(showAddress) { mutableStateOf(pairing?.host.orEmpty()) }
    var editPort by remember(showAddress) { mutableStateOf(pairing?.port?.toString() ?: "8766") }
    var jobs by remember { mutableStateOf<List<org.kairos.agent.remote.RemoteJob>>(emptyList()) }
    var plans by remember { mutableStateOf<List<org.kairos.agent.remote.RemotePlan>>(emptyList()) }
    var pcSkills by remember { mutableStateOf<List<org.kairos.agent.remote.RemoteSkill>>(emptyList()) }
    var pcSkillsSupported by remember { mutableStateOf<Boolean?>(null) }
    var pcSkillArgs by remember { mutableStateOf("") }
    var pcSkillOutput by remember { mutableStateOf("") }
    var pcSkillRunning by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var activeJobId by remember { mutableStateOf<String?>(null) }
    var confirmKill by remember { mutableStateOf(false) }

    // Prefer the pasted link so 'Test'/'Run' work before saving; fall back to the saved pairing.
    fun client(): org.kairos.agent.remote.RemoteClient? =
        pairing?.let { runCatching { org.kairos.agent.remote.RemoteClient(it) }.getOrNull() } ?: app.remote()

    fun io(label: String, block: (org.kairos.agent.remote.RemoteClient) -> Unit) {
        val c = client() ?: run { status = "Pair with a PC first."; return }
        busy = true; status = label
        app.mediaScope.launch {
            val err = runCatching { block(c) }.exceptionOrNull()
            scope.launch { busy = false; if (err != null) status = "Error: ${err.message}" }
        }
    }

    LazyColumn(
        Modifier.fillMaxSize().testTag("pc"),
        contentPadding = PaddingValues(12.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        item {
            Text("Run the desktop agent on the same network, pair once, then send tasks from here.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        item {
            SectionCard(title = "Pairing", subtitle = "Both devices must be on the same network.") {
                Text("On the PC run: python -m kairos.remote_api pair, set remote.enabled, restart Kairos, then paste the kairos://pair link here and press Save.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                OutlinedTextField(link, { link = it.trim() }, Modifier.fillMaxWidth().testTag("pc_link"),
                    label = { Text("Pairing link") }, singleLine = true,
                    visualTransformation = PasswordVisualTransformation(), shape = MaterialTheme.shapes.small)
                Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                    Button(enabled = pairing != null, onClick = {
                        app.secrets.put(SecureStore.REMOTE_PAIRING, link)
                        status = "Paired with ${pairing?.name}."
                    }, modifier = Modifier.testTag("pc_save"),
                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp)) {
                        Text("Save pairing")
                    }
                    if (hasQrScanner) {
                        OutlinedButton(enabled = !busy, onClick = {
                            runCatching { qrLauncher.launch(qrIntent) }
                                .onFailure { status = "QR scanner could not be opened; paste the link instead." }
                        }, modifier = Modifier.testTag("pc_scan"),
                            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp)) {
                            Text("Scan QR")
                        }
                    }
                    OutlinedButton(onClick = {
                        app.secrets.put(SecureStore.REMOTE_PAIRING, null); link = ""
                        output = ""; jobs = emptyList(); status = "Unpaired."
                    }, contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp)) {
                        Text("Forget")
                    }
                    OutlinedButton(enabled = !busy, onClick = {
                        io("Checking the connection…") { c ->
                            val probe = c.probe()
                            scope.launch {
                                status = buildString {
                                    append(
                                        when {
                                            probe.authenticated -> "Connected"
                                            probe.reachable -> "Reachable, but authentication failed"
                                            else -> "Unreachable"
                                        },
                                    )
                                    append(" · ${probe.latencyMs} ms")
                                    probe.status?.let { append(" · ${it.display()}") }
                                    if (probe.error.isNotBlank()) append("\n").append(probe.error)
                                    if (probe.hint.isNotBlank()) append("\nHint: ").append(probe.hint)
                                }
                            }
                        }
                    }, modifier = Modifier.testTag("pc_ping"),
                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp)) {
                        Text("Test")
                    }
                    OutlinedButton(enabled = pairing != null && !busy, onClick = {
                        editHost = pairing?.host.orEmpty()
                        editPort = pairing?.port?.toString() ?: "8766"
                        showAddress = true
                    }, modifier = Modifier.testTag("pc_address"),
                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp)) {
                        Text("Address")
                    }
                }
                if (pairing != null) {
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        Pill("Paired: ${pairing.name}", MaterialTheme.colorScheme.primaryContainer,
                            MaterialTheme.colorScheme.onPrimaryContainer)
                        if (busy) {
                            Spacer(Modifier.width(8.dp))
                            CircularProgressIndicator(Modifier.size(14.dp), strokeWidth = 2.dp)
                        }
                    }
                } else if (link.isNotEmpty()) {
                    Text("That doesn't look like a valid pairing link.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.error)
                }
                if (status.isNotEmpty()) {
                    Text(status, Modifier.testTag("pc_status"),
                        style = MaterialTheme.typography.bodySmall,
                        color = if (status.startsWith("Error")) MaterialTheme.colorScheme.error
                        else MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
        item {
            SectionCard(title = "Ask the PC") {
                OutlinedTextField(prompt, { prompt = it }, Modifier.fillMaxWidth().testTag("pc_prompt"),
                    label = { Text("Ask or give the PC a task") }, shape = MaterialTheme.shapes.small)
                Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf("chat" to "Chat", "plan" to "Plan", "execute" to "Execute").forEach { (id, l) ->
                        FilterChip(selected = mode == id, onClick = { mode = id }, label = { Text(l) })
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                    Button(enabled = !busy && prompt.isNotBlank(), onClick = {
                        val p = prompt
                        io("Running on PC…") { c ->
                            val j = c.runJob(p, mode,
                                onSubmitted = { id -> scope.launch { activeJobId = id } },
                                onUpdate = { u ->
                                    scope.launch { status = "PC job ${u.id}: ${u.status} ${u.progress}".trim() }
                                },
                                onEvent = { event ->
                                    if (event.text.isNotBlank()) scope.launch {
                                        status = "PC ${event.type}: ${event.text}".trim()
                                    }
                                })
                            val js = c.jobs()
                            scope.launch {
                                output = j.result ?: "Error: ${j.error}"
                                status = "PC job ${j.id}: ${j.status}"; jobs = js
                                activeJobId = null
                            }
                        }
                    }, modifier = Modifier.testTag("pc_run")) { Text("Run on PC") }
                    OutlinedButton(enabled = !busy, onClick = {
                        io("Loading jobs…") { c ->
                            val js = c.jobs(); scope.launch { jobs = js; status = "${js.size} jobs" }
                        }
                    }) { Text("Jobs") }
                    OutlinedButton(enabled = !busy, onClick = {
                        io("Loading plans…") { c ->
                            val ps = c.plans()
                            // `plans` lists goal/status only, so pull each plan for its steps.
                            val full = ps.map { p ->
                                if (p.id.isBlank()) p
                                else runCatching { c.plan(p.id) }.getOrDefault(p)
                            }
                            scope.launch { plans = full; status = "${full.size} plans" }
                        }
                    }, modifier = Modifier.testTag("pc_plans")) { Text("Plans") }
                    OutlinedButton(enabled = busy && activeJobId != null, onClick = {
                        val id = activeJobId ?: return@OutlinedButton
                        val c = client() ?: return@OutlinedButton
                        app.mediaScope.launch {
                            val r = runCatching { c.cancel(id) }
                            scope.launch {
                                status = r.fold({ "Cancellation requested: $it" },
                                    { "Cancel failed: ${it.message}" })
                            }
                        }
                    }, modifier = Modifier.testTag("pc_cancel")) { Text("Cancel job") }
                    OutlinedButton(enabled = !busy, onClick = { confirmKill = true }) { Text("Kill PC") }
                }
                if (output.isNotEmpty()) {
                    Spacer(Modifier.height(4.dp))
                    Surface(
                        shape = MaterialTheme.shapes.small,
                        color = MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.4f),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        androidx.compose.foundation.text.selection.SelectionContainer {
                            Text(output, Modifier.padding(10.dp).testTag("pc_output"),
                                style = MaterialTheme.typography.bodySmall)
                        }
                    }
                }
            }
        }
        item {
            SectionCard(
                title = "Skills on the PC",
                subtitle = when (pcSkillsSupported) {
                    true -> "${pcSkills.size} loaded"
                    false -> "not exposed by this PC build"
                    null -> "load to check"
                },
            ) {
                Text("Runs a skill on the paired desktop and returns its result. The PC must " +
                    "advertise the skills and skill_run capabilities.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                OutlinedButton(enabled = !busy, onClick = {
                    io("Checking PC skills…") { c ->
                        val features = runCatching { c.hello().features }
                            .getOrDefault(emptySet())
                        val ok = "skills" in features && "skill_run" in features
                        scope.launch { pcSkillsSupported = ok }
                        if (!ok) {
                            scope.launch {
                                pcSkills = emptyList()
                                status = "This PC build does not expose skill operations."
                            }
                            return@io
                        }
                        val list = c.skills()
                        scope.launch { pcSkills = list; status = "${list.size} PC skills" }
                    }
                }, modifier = Modifier.testTag("pc_skills_load")) { Text("Load PC skills") }
                if (pcSkills.isNotEmpty()) {
                    OutlinedTextField(pcSkillArgs, { pcSkillArgs = it },
                        Modifier.fillMaxWidth().testTag("pc_skill_args"),
                        label = { Text("Arguments: key=value key2=value2") }, singleLine = true,
                        shape = MaterialTheme.shapes.small)
                    pcSkills.forEach { sk ->
                        Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) {
                                Text(sk.name, style = MaterialTheme.typography.bodyMedium)
                                if (sk.description.isNotBlank()) {
                                    Text(sk.description, style = MaterialTheme.typography.labelSmall,
                                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                                        maxLines = 2,
                                        overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                                }
                            }
                            TextButton(
                                enabled = !busy && pcSkillRunning == null,
                                onClick = {
                                    val parsed = pcSkillArgs.split(Regex("\\s+"))
                                        .filter { '=' in it }
                                        .associate { it.substringBefore('=') to it.substringAfter('=') }
                                    pcSkillRunning = sk.name
                                    io("Running ${sk.name} on the PC…") { c ->
                                        val out = runCatching { c.runSkill(sk.name, parsed) }
                                        scope.launch {
                                            pcSkillRunning = null
                                            pcSkillOutput = out.getOrElse {
                                                "PC skill failed: ${it.message}"
                                            }
                                            status = if (out.isSuccess) "PC skill finished."
                                            else "PC skill failed."
                                        }
                                    }
                                },
                                modifier = Modifier.testTag("pc_skill_run_${sk.name}"),
                            ) { Text(if (pcSkillRunning == sk.name) "Running…" else "Run") }
                        }
                    }
                }
                if (pcSkillOutput.isNotEmpty()) {
                    androidx.compose.foundation.text.selection.SelectionContainer {
                        Text(pcSkillOutput, Modifier.padding(top = 6.dp).testTag("pc_skill_output"),
                            style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        }
        item {
            SectionLabel("Plans (${plans.size})")
            if (plans.isEmpty()) {
                Text("No PC plans loaded. Tap Plans to refresh.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        items(plans, key = { it.id }) { plan ->
            Card(Modifier.fillMaxWidth().testTag("pc_plan_${plan.id}")) {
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
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                        TextButton(onClick = {
                            val c = client()
                            if (c == null) { status = "Pair a PC first."; return@TextButton }
                            scope.launch {
                                val imported = withContext(Dispatchers.IO) {
                                    // Import the full plan; the list op omits steps.
                                    val full = if (plan.steps.isNotEmpty()) plan
                                        else runCatching { c.plan(plan.id) }.getOrDefault(plan)
                                    val localId = app.store.create(full.goal, full.steps.map { it.title })
                                    val local = app.store.get(localId)
                                    full.steps.forEachIndexed { i, remote ->
                                        local?.steps?.getOrNull(i)?.let {
                                            app.store.updateStep(
                                                it.id,
                                                remote.status.ifBlank { "todo" },
                                                remote.result,
                                            )
                                        }
                                    }
                                    app.store.setStatus(localId, full.status.ifBlank { "open" })
                                    localId
                                }
                                status = "Imported PC plan $imported"
                            }
                        }, modifier = Modifier.testTag("pc_plan_import_${plan.id}")) {
                            Text("Import")
                        }
                    }
                }
            }
        }
        item {
            SectionLabel("Jobs (${jobs.size})")
            if (jobs.isEmpty()) {
                Text("No PC jobs yet. Run a task above, or tap Jobs to refresh.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        items(jobs, key = { it.id }) { j ->
            Card(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(12.dp)) {
                    Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                        Text(j.id, Modifier.weight(1f), style = MaterialTheme.typography.labelSmall,
                            maxLines = 1, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                        Pill(j.status)
                    }
                    Text(j.prompt.take(120), style = MaterialTheme.typography.bodySmall,
                        maxLines = 3, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                    if (j.progress.isNotBlank()) {
                        Text(j.progress.take(160), style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.primary,
                            maxLines = 2, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                    }
                    if (!j.planId.isNullOrBlank()) {
                        Text("Plan ${j.planId} · ${j.steps.count { it.status == "done" }}/${j.steps.size} steps",
                            style = MaterialTheme.typography.labelSmall,
                            color = MaterialTheme.colorScheme.secondary,
                            maxLines = 1, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                    }
                }
            }
        }
    }
    if (confirmKill) AlertDialog(onDismissRequest = { confirmKill = false },
        title = { Text("Kill switch on the PC?") }, text = { Text("This stops Kairos on the paired PC.") },
        confirmButton = { TextButton(onClick = { confirmKill = false; io("Sending kill…") { c -> val r = c.kill(); scope.launch { status = r } } }) { Text("Kill") } },
        dismissButton = { TextButton(onClick = { confirmKill = false }) { Text("Cancel") } })
    if (showAddress && pairing != null) {
        val hostValid = editHost.trim().isNotEmpty() &&
            editHost.trim() != "0.0.0.0" && editHost.trim() != "::"
        val portValid = (editPort.toIntOrNull() ?: 0) in 1..65535
        AlertDialog(
            onDismissRequest = { showAddress = false },
            title = { Text("PC address") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("Use the PC's LAN IPv4 address from `ipconfig` (for example 192.168.1.20). " +
                        "Do not use localhost, 0.0.0.0 or the public internet.",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    OutlinedTextField(editHost, { editHost = it.trim() },
                        label = { Text("Host / IP") }, singleLine = true,
                        isError = !hostValid, modifier = Modifier.testTag("pc_host"))
                    OutlinedTextField(editPort, { editPort = it.filter(Char::isDigit) },
                        label = { Text("Port") }, singleLine = true,
                        isError = !portValid, modifier = Modifier.testTag("pc_port"))
                }
            },
            confirmButton = {
                TextButton(enabled = hostValid && portValid, onClick = {
                    val updated = pairing!!.copy(
                        host = editHost.trim(),
                        port = editPort.toInt(),
                    )
                    link = org.kairos.agent.remote.PairingLink.build(updated)
                    app.secrets.put(SecureStore.REMOTE_PAIRING, link)
                    status = "Address saved: ${updated.host}:${updated.port}. Press Test."
                    showAddress = false
                }, modifier = Modifier.testTag("pc_address_save")) { Text("Save") }
            },
            dismissButton = { TextButton(onClick = { showAddress = false }) { Text("Cancel") } },
        )
    }
}
