// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — daily token usage rollups and per-provider/model budgets.
//
// The store is a small JSON document (not a database) because a day only has a handful of
// provider/model buckets. It is written atomically so a crash cannot corrupt the counters.
package org.kairos.agent.data

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.io.File
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId

private const val MAX_BYTES = 4L * 1024 * 1024

@Serializable
data class UsageBucket(
    val day: String,
    val provider: String,
    val model: String,
    val promptTokens: Long = 0,
    val completionTokens: Long = 0,
    val calls: Int = 0,
) {
    val total: Long get() = promptTokens + completionTokens
}

/** `model = "*"` applies to every model of the provider unless an exact model rule exists. */
@Serializable
data class BudgetRule(val provider: String, val model: String, val dailyTokens: Int)

enum class BudgetState { UNLIMITED, OK, WARN, BLOCKED }

data class BudgetDecision(
    val state: BudgetState,
    val used: Long,
    val limit: Long,
    val provider: String,
    val model: String,
) {
    val remaining: Long get() = (limit - used).coerceAtLeast(0)
    val percent: Int get() = if (limit <= 0) 0 else ((used * 100) / limit).toInt()
}

@Serializable
private data class UsageDocument(
    val buckets: List<UsageBucket> = emptyList(),
    val budgets: List<BudgetRule> = emptyList(),
    /** `day|provider|model` keys already warned, so a warning is not repeated all day. */
    val warned: List<String> = emptyList(),
)

/**
 * Durable daily usage rollups plus the budget rules used to warn and hard-stop before an LLM call.
 * Every method is safe to call from any thread.
 */
class UsageStore(
    private val file: File,
    private val clock: () -> Long = System::currentTimeMillis,
    private val zone: ZoneId = ZoneId.systemDefault(),
    private val keepDays: Int = 90,
) {
    private val json = Json { ignoreUnknownKeys = true; prettyPrint = true }
    private var doc: UsageDocument = load()

    fun today(): String = Instant.ofEpochMilli(clock()).atZone(zone).toLocalDate().toString()

    @Synchronized
    fun buckets(day: String = today()): List<UsageBucket> =
        doc.buckets.filter { it.day == day }
            .sortedWith(compareBy({ it.provider }, { it.model }))

    @Synchronized
    fun totalTokens(day: String = today()): Long = doc.buckets.filter { it.day == day }.sumOf { it.total }

    /**
     * Adds a completion's tokens to today's bucket. Providers that omit `usage` (streaming) are
     * recorded with the caller's estimate, so budgets still work.
     */
    @Synchronized
    fun record(provider: String, model: String, promptTokens: Int, completionTokens: Int): UsageBucket {
        val day = today()
        val p = provider.ifBlank { "unknown" }
        val m = model.ifBlank { "unknown" }
        val prompt = promptTokens.coerceAtLeast(0).toLong()
        val completion = completionTokens.coerceAtLeast(0).toLong()
        val existing = doc.buckets.firstOrNull { it.day == day && it.provider == p && it.model == m }
        val updated = (existing ?: UsageBucket(day, p, m)).copy(
            promptTokens = (existing?.promptTokens ?: 0) + prompt,
            completionTokens = (existing?.completionTokens ?: 0) + completion,
            calls = (existing?.calls ?: 0) + 1,
        )
        doc = doc.copy(
            buckets = doc.buckets.filterNot { it.day == day && it.provider == p && it.model == m } + updated,
        )
        prune()
        save()
        return updated
    }

    @Synchronized
    fun budgets(): List<BudgetRule> = doc.budgets.sortedWith(compareBy({ it.provider }, { it.model }))

    /** Adds or replaces a rule. A non-positive limit removes it. */
    @Synchronized
    fun setBudget(provider: String, model: String, dailyTokens: Int) {
        val p = provider.ifBlank { "unknown" }
        val m = model.ifBlank { "*" }
        val rest = doc.budgets.filterNot { it.provider == p && it.model == m }
        doc = doc.copy(
            budgets = if (dailyTokens <= 0) rest else rest + BudgetRule(p, m, dailyTokens),
        )
        save()
    }

    @Synchronized
    fun removeBudget(provider: String, model: String) = setBudget(provider, model, 0)

    /** Exact model rule first, then the provider wildcard. */
    @Synchronized
    fun budgetFor(provider: String, model: String): BudgetRule? {
        val p = provider.ifBlank { "unknown" }
        return doc.budgets.firstOrNull { it.provider == p && it.model == model }
            ?: doc.budgets.firstOrNull { it.provider == p && it.model == "*" }
    }

    @Synchronized
    fun usedToday(provider: String, model: String, day: String = today()): Long {
        val p = provider.ifBlank { "unknown" }
        return doc.buckets
            .filter { it.day == day && it.provider == p && (model.isBlank() || it.model == model) }
            .sumOf { it.total }
    }

    /** Decides whether the next call may proceed, should warn, or must stop. */
    @Synchronized
    fun evaluate(
        provider: String,
        model: String,
        warnPercent: Int,
        day: String = today(),
    ): BudgetDecision {
        val p = provider.ifBlank { "unknown" }
        val m = model.ifBlank { "unknown" }
        val rule = budgetFor(p, m) ?: return BudgetDecision(
            BudgetState.UNLIMITED, usedToday(p, m, day), 0, p, m,
        )
        val used = if (rule.model == "*") usedToday(p, "", day) else usedToday(p, m, day)
        val limit = rule.dailyTokens.toLong()
        val state = when {
            used >= limit -> BudgetState.BLOCKED
            used * 100 >= limit * warnPercent.coerceIn(1, 99) -> BudgetState.WARN
            else -> BudgetState.OK
        }
        return BudgetDecision(state, used, limit, p, m)
    }

    /** True the first time a scope crosses its warning threshold on a day. */
    @Synchronized
    fun markWarned(provider: String, model: String, day: String = today()): Boolean {
        val key = "$day|${provider.ifBlank { "unknown" }}|${model.ifBlank { "unknown" }}"
        if (key in doc.warned) return false
        doc = doc.copy(warned = doc.warned + key)
        save()
        return true
    }

    /** Drops today's counters (keeps rules). Used by the "reset today" action and tests. */
    @Synchronized
    fun resetDay(day: String = today()) {
        doc = doc.copy(
            buckets = doc.buckets.filterNot { it.day == day },
            warned = doc.warned.filterNot { it.startsWith("$day|") },
        )
        save()
    }

    private fun prune() {
        val cutoff = Instant.ofEpochMilli(clock()).atZone(zone).toLocalDate().minusDays(keepDays.toLong())
            .toString()
        // ISO dates compare lexicographically.
        doc = doc.copy(
            buckets = doc.buckets.filter { it.day >= cutoff },
            warned = doc.warned.filter { it.substringBefore('|') >= cutoff },
        )
    }

    private fun load(): UsageDocument = runCatching {
        if (file.exists() && file.length() <= MAX_BYTES) {
            json.decodeFromString<UsageDocument>(file.readText())
        } else UsageDocument()
    }.getOrDefault(UsageDocument())

    private fun save() {
        runCatching {
            file.parentFile?.mkdirs()
            val temp = File(file.parentFile, "${file.name}.tmp")
            temp.writeText(json.encodeToString(UsageDocument.serializer(), doc))
            if (!temp.renameTo(file)) {
                temp.copyTo(file, overwrite = true)
                temp.delete()
            }
        }
    }
}
