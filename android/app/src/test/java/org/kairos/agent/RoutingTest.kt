// SPDX-License-Identifier: GPL-3.0-or-later
// Provider chain ordering, privacy/offline filtering and local endpoint detection.
package org.kairos.agent

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.kairos.agent.llm.Providers
import org.kairos.agent.llm.RouteTarget
import org.kairos.agent.llm.Routing

class RoutingTest {
    private val targets = mapOf(
        "cloud" to RouteTarget("cloud", "https://api.example.com/v1/chat/completions", "m1", false),
        "lan" to RouteTarget("lan", "http://192.168.1.20:11434/v1/chat/completions", "m2", true),
        "loop" to RouteTarget("loop", "http://127.0.0.1:1234/v1/chat/completions", "m3", true),
    )

    @Test fun activeFirstThenFallbacksWithoutDuplicates() {
        assertEquals(
            listOf("cloud", "lan", "loop"),
            Routing.chain("cloud", listOf("lan", "cloud", "loop", "missing"), targets),
        )
    }

    @Test fun unknownActiveIsDropped() {
        assertEquals(listOf("lan"), Routing.chain("nope", listOf("lan"), targets))
    }

    @Test fun privacyFiltersToLocalEndpoints() {
        assertEquals(
            listOf("lan", "loop"),
            Routing.chain("cloud", listOf("lan", "loop"), targets, localOnly = true),
        )
        assertEquals(emptyList<String>(),
            Routing.chain("cloud", listOf("cloud"), targets, localOnly = true))
    }

    @Test fun localFirstSortsLocalsAhead() {
        assertEquals(
            listOf("lan", "loop", "cloud"),
            Routing.chain("cloud", listOf("lan", "loop"), targets, mode = Routing.MODE_LOCAL_FIRST),
        )
    }

    @Test fun latencyModeSortsFastestFirst() {
        assertEquals(
            listOf("loop", "cloud", "lan"),
            Routing.chain(
                "cloud", listOf("lan", "loop"), targets, mode = Routing.MODE_LATENCY,
                latencyMs = mapOf("loop" to 12, "cloud" to 300),
            ),
        )
    }

    @Test fun latencyModePutsUnprobedLastAndKeepsOrder() {
        assertEquals(
            listOf("lan", "cloud"),
            Routing.chain("lan", listOf("cloud"), targets, mode = Routing.MODE_LATENCY),
        )
    }

    @Test fun localTargetsDoNotRequireAKey() {
        assertTrue(Routing.requiresKey(targets["cloud"]!!))
        assertFalse(Routing.requiresKey(targets["lan"]!!))
        assertFalse(Routing.requiresKey(targets["loop"]!!))
    }

    @Test fun localUrlDetection() {
        listOf(
            "http://127.0.0.1:11434/v1/chat/completions",
            "http://localhost:1234/v1",
            "http://192.168.1.20:8080/v1/chat/completions",
            "http://10.0.2.2:11434/v1",
            "http://172.16.4.9:11434/v1",
            "http://172.31.255.1:11434/v1",
            "http://169.254.10.10:11434/v1",
            "http://kairos-pc.local:11434/v1",
            "http://[::1]:11434/v1",
            "http://[fe80::1]:11434/v1",
        ).forEach { assertTrue("expected local: $it", Providers.isLocalUrl(it)) }

        listOf(
            "https://api.moonshot.ai/v1/chat/completions",
            "https://api.openai.com/v1/chat/completions",
            "http://8.8.8.8:11434/v1",               // public IPv4
            "http://172.32.0.1:11434/v1",            // just outside 172.16/12
            "http://192.169.1.1:11434/v1",
            "http://fc.example.com/v1",              // hostname, not IPv6
            "https://models.internal:1234/v1",       // port alone is not enough
            "http://example.com:8080/v1",
            "", "not a url",
        ).forEach { assertFalse("expected public: $it", Providers.isLocalUrl(it)) }
    }

    @Test fun presetLocalFlagWins() {
        assertTrue(Providers.isLocal("ollama", "https://example.com/v1"))
        assertFalse(Providers.isLocal("openai", "https://api.openai.com/v1"))
        assertTrue(Providers.isLocal("custom", "http://10.0.0.5:11434/v1"))
    }

    @Test fun localPresetsExistAndHaveModels() {
        listOf("ollama", "lmstudio", "llamacpp").forEach { id ->
            val p = Providers.byId(id)
            assertTrue("missing preset $id", p != null && p!!.local)
            assertTrue("no fallback models for $id", Providers.FALLBACK_MODELS[id].orEmpty().isNotEmpty())
            assertTrue("empty model for $id", p!!.model.isNotBlank())
        }
    }
}
