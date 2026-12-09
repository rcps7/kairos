// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — provider routing: privacy/offline filtering, fallback chain and ordering.
// Pure so the chain can be unit-tested without Android.
package org.kairos.agent.llm

data class RouteTarget(val id: String, val apiUrl: String, val model: String, val local: Boolean)

object Routing {
    const val MODE_MANUAL = "manual"
    const val MODE_LOCAL_FIRST = "local_first"
    const val MODE_LATENCY = "latency"
    val MODES = listOf(MODE_MANUAL, MODE_LOCAL_FIRST, MODE_LATENCY)

    /**
     * Ordered candidates: the active provider first, then each configured fallback. Unknown ids are
     * dropped and duplicates removed. With [localOnly] (privacy or offline mode) only local/LAN
     * endpoints survive. [MODE_LOCAL_FIRST] puts local targets first; [MODE_LATENCY] sorts by the
     * measured latency (unknown last, stable otherwise).
     */
    fun chain(
        active: String,
        fallbacks: List<String>,
        targets: Map<String, RouteTarget>,
        localOnly: Boolean = false,
        mode: String = MODE_MANUAL,
        latencyMs: Map<String, Long> = emptyMap(),
    ): List<String> {
        val ordered = LinkedHashSet<String>()
        if (active.isNotBlank()) ordered.add(active)
        fallbacks.filter { it.isNotBlank() }.forEach { ordered.add(it) }
        var ids = ordered.filter { targets.containsKey(it) }
        if (localOnly) ids = ids.filter { targets[it]?.local == true }
        return when (mode) {
            MODE_LOCAL_FIRST -> ids.sortedBy { if (targets[it]?.local == true) 0 else 1 }
            MODE_LATENCY -> ids.sortedBy { latencyMs[it] ?: Long.MAX_VALUE }
            else -> ids
        }
    }

    /** A provider needs a key unless it is a local/LAN endpoint. */
    fun requiresKey(target: RouteTarget): Boolean = !target.local
}
