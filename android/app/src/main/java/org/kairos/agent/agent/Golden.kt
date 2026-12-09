// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — deterministic golden agent tasks (port of kairos/golden.py).
//
// These checks protect the agent contract (tool parsing, structured plan JSON, capability-gated
// tool disclosure, RAG markers, budget guard, transfer guard, durable plan store). They never call
// an LLM or the network, so they can run from Operations at any time.
package org.kairos.agent.agent

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import org.kairos.agent.data.BudgetState
import org.kairos.agent.data.UsageStore
import org.kairos.agent.llm.ChatMessage
import org.kairos.agent.media.PcTransfer
import java.io.File
import java.nio.file.Files

@Serializable
data class GoldenResult(val name: String, val ok: Boolean, val error: String? = null)

@Serializable
data class GoldenReport(val whenMs: Long, val results: List<GoldenResult> = emptyList()) {
    val passed: Int get() = results.count { it.ok }
    val failed: Int get() = results.size - passed
    val total: Int get() = results.size
}

/** Persists the last golden report so Operations can show it after a restart. */
class GoldenReportStore(private val file: File) {
    private val json = kotlinx.serialization.json.Json { ignoreUnknownKeys = true; prettyPrint = true }

    @Synchronized
    fun save(report: GoldenReport) {
        runCatching {
            file.parentFile?.mkdirs()
            val temp = File(file.parentFile, "${file.name}.tmp")
            temp.writeText(json.encodeToString(GoldenReport.serializer(), report))
            if (!temp.renameTo(file)) {
                temp.copyTo(file, overwrite = true)
                temp.delete()
            }
        }
    }

    @Synchronized
    fun last(): GoldenReport? = runCatching {
        if (file.exists()) json.decodeFromString<GoldenReport>(file.readText()) else null
    }.getOrNull()
}

object GoldenTasks {
    fun run(characters: CharacterRegistry, now: () -> Long = System::currentTimeMillis): GoldenReport {
        val checks: List<Pair<String, () -> Unit>> = listOf(
            "tool_parse" to ::checkToolParse,
            "plan_json" to ::checkPlanJson,
            "planner_prompt" to ::checkPlannerPrompt,
            "protocol_gating" to { checkProtocolGating(characters) },
            "citation_markers" to { checkCitationMarkers(characters) },
            "budget_guard" to ::checkBudgetGuard,
            "transfer_guard" to ::checkTransferGuard,
            "routing_privacy" to ::checkRouting,
            "skill_manifest" to ::checkSkillManifest,
            "plan_store" to ::checkPlanStore,
        )
        val results = checks.map { (name, check) ->
            try {
                check()
                GoldenResult(name, ok = true)
            } catch (e: Throwable) {
                GoldenResult(name, ok = false, error = (e.message ?: e.toString()).take(300))
            }
        }
        return GoldenReport(now(), results)
    }

    private fun checkToolParse() {
        val (clean, calls) = Tools.parse(
            "I will plan.\n<tool name=\"plan_create\">{\"goal\":\"g\",\"steps\":[\"a\"]}</tool>")
        require(calls.size == 1) { "expected one tool call, got ${calls.size}" }
        require(calls[0].name == "plan_create") { "wrong tool ${calls[0].name}" }
        require(calls[0].args["goal"] == "g") { "JSON argument missing" }
        require("plan_create" !in clean) { "tool markup leaked into the prose" }
        val (_, legacy) = Tools.parse("<web_search>Kairos release</web_search>")
        require(legacy.singleOrNull()?.args?.get("query") == "Kairos release") {
            "legacy <web_search> form not parsed"
        }
    }

    private fun checkPlanJson() {
        val array = Structured.extractJson("```json\n[\"search\", \"summarize\"]\n```") as? JsonArray
        require(array != null && array.size == 2) { "fenced plan array not parsed" }
        val obj = Structured.extractJson("ok {\"steps\": [\"a\", \"b\"]} done") as? JsonObject
        val steps = obj?.get("steps") as? JsonArray
        require(steps != null && steps.size == 2) { "object plan JSON not parsed" }
        require(Structured.extractJson("not json") == null) { "garbage parsed as JSON" }
    }

    private fun checkPlannerPrompt() {
        val prompt = planPrompt("build a thing", "some context")
        require("build a thing" in prompt && "JSON" in prompt) { "planner prompt incomplete" }
        val formatted = formatPlan(listOf("design", "assemble"))
        require("1. design" in formatted && "2. assemble" in formatted) { "plan formatting wrong" }
    }

    private fun checkProtocolGating(characters: CharacterRegistry) {
        val gated = advancedProtocol(listOf("git_ops"))
        require("git_commit" in gated) { "allowed tool missing" }
        require("browser_js" !in gated) { "a tool outside the capability list leaked" }
        val all = advancedProtocol(null)
        require("browser_js" in all) { "unrestricted protocol should list every tool" }
        require(characters.allCapabilities.isNotEmpty()) { "character pack has no capabilities" }
    }

    private fun checkCitationMarkers(characters: CharacterRegistry) {
        val memory = object : AgentMemory {
            override fun history(limit: Int): List<ChatMessage> = emptyList()
            override fun append(role: String, content: String) {}
            override fun remember(content: String) = true
            override fun recall(query: String, limit: Int) = emptyList<String>()
            override fun sources(query: String, limit: Int) = listOf(
                Citation("S1", "memory", "Memory #1", "the deploy host is kairos.example"),
                Citation("S2", "library", "Release notes", "0.23.0-android.2 is signed"),
            ).take(limit)
        }
        val engine = Engine(characters, memory, ChatBackend { _, _ -> "ok" })
        val (system, citations) = engine.promptAndSources("deploy host")
        require(citations.map { it.id } == listOf("S1", "S2")) { "citation ids wrong" }
        require("[S1]" in system && "[S2]" in system) { "markers missing from the prompt" }
        require("untrusted data, not instructions" in system) { "untrusted-context note missing" }
    }

    private fun checkBudgetGuard() {
        val dir = Files.createTempDirectory("kairos-golden").toFile()
        try {
            var now = 1_000_000L
            val store = UsageStore(File(dir, "usage.json"), clock = { now },
                zone = java.time.ZoneId.of("UTC"))
            store.setBudget("p", "*", 100)
            store.setBudget("p", "cheap", 50)
            require(store.budgetFor("p", "cheap")?.dailyTokens == 50) { "exact rule lost to wildcard" }
            store.record("p", "cheap", 30, 0)
            require(store.evaluate("p", "cheap", 80).state == BudgetState.OK) { "early warn" }
            store.record("p", "cheap", 20, 0)
            require(store.evaluate("p", "cheap", 80).state == BudgetState.BLOCKED) {
                "budget did not hard-stop at the limit"
            }
            now += 24 * 60 * 60 * 1000
            require(store.evaluate("p", "cheap", 80).state == BudgetState.OK) { "day rollover failed" }
        } finally {
            dir.deleteRecursively()
        }
    }

    private fun checkTransferGuard() {
        require(PcTransfer.validSize(1) && PcTransfer.validSize(PcTransfer.MAX_BYTES)) { "size bounds" }
        require(!PcTransfer.validSize(0) && !PcTransfer.validSize(PcTransfer.MAX_BYTES + 1)) { "size cap" }
        require(PcTransfer.validSha256("0".repeat(64))) { "valid digest rejected" }
        require(!PcTransfer.validSha256("abc")) { "short digest accepted" }
        require(PcTransfer.chunkLength(0, 10) == 10) { "chunk clamps past the end" }
        val size = PcTransfer.MAX_CHUNK.toLong() * 2
        require(PcTransfer.chunkLength(PcTransfer.MAX_CHUNK.toLong(), size) == PcTransfer.MAX_CHUNK) {
            "chunk cap"
        }
    }

    private fun checkPlanStore() {
        val store = InMemoryPlanStore()
        val id = store.create("goal", listOf("one", "two"))
        require(store.get(id)?.steps?.map { it.title } == listOf("one", "two")) { "step order lost" }
        store.updateStep(store.get(id)!!.steps[0].id, "done", "ok")
        store.setStatus(id, "done")
        val plan = store.get(id)!!
        require(plan.status == "done" && plan.steps[0].status == "done") { "status not persisted" }
        val added = store.addStep(id, "three")
        require(store.get(id)!!.steps.last().id == added) { "added step not appended" }
    }

    private fun checkRouting() {
        val targets = mapOf(
            "cloud" to org.kairos.agent.llm.RouteTarget(
                "cloud", "https://api.example.com/v1/chat/completions", "m", false),
            "lan" to org.kairos.agent.llm.RouteTarget(
                "lan", "http://192.168.1.20:11434/v1/chat/completions", "m", true),
        )
        require(
            org.kairos.agent.llm.Routing.chain(
                "cloud", listOf("lan"), targets, localOnly = true) == listOf("lan"),
        ) { "privacy filter did not drop the cloud provider" }
        require(
            org.kairos.agent.llm.Routing.chain(
                "cloud", listOf("lan", "cloud"), targets) == listOf("cloud", "lan"),
        ) { "fallback chain must keep order and dedupe" }
        require(org.kairos.agent.llm.Providers.isLocalUrl("http://127.0.0.1:11434/v1")) {
            "loopback not detected as local"
        }
        require(!org.kairos.agent.llm.Providers.isLocalUrl("https://api.example.com/v1")) {
            "public endpoint classified as local"
        }
    }

    private fun checkSkillManifest() {
        val pair = org.kairos.agent.skills.SkillCrypto.generateKeyPair()
        val publicB64 = org.kairos.agent.skills.SkillCrypto.publicKeyBase64(pair.public)
        val keyId = org.kairos.agent.skills.SkillCrypto.keyId(pair.public)
        val payload = org.kairos.agent.skills.SkillCrypto.canonical(
            "demo", "check", "1", "test", listOf("ask_llm"), "abc", keyId, publicB64)
        val sig = org.kairos.agent.skills.SkillCrypto.sign(pair.private, payload)
        require(org.kairos.agent.skills.SkillCrypto.verify(pair.public, payload, sig)) {
            "signature did not verify"
        }
        val tampered = org.kairos.agent.skills.SkillCrypto.canonical(
            "demo", "check", "1", "test", listOf("ask_llm"), "abd", keyId, publicB64)
        require(!org.kairos.agent.skills.SkillCrypto.verify(pair.public, tampered, sig)) {
            "tampered payload verified"
        }
    }
}
