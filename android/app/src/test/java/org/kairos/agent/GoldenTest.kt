// SPDX-License-Identifier: GPL-3.0-or-later
// The deterministic golden suite must stay green; the report store must round-trip.
package org.kairos.agent

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.kairos.agent.agent.CharacterRegistry
import org.kairos.agent.agent.GoldenReport
import org.kairos.agent.agent.GoldenReportStore
import org.kairos.agent.agent.GoldenResult
import org.kairos.agent.agent.GoldenTasks
import java.io.File
import java.nio.file.Files

class GoldenTest {
    private val pack = CharacterRegistry.parsePack(File("src/main/assets/characters.json").readText())

    @Test fun goldenSuitePasses() {
        val report = GoldenTasks.run(CharacterRegistry(pack), now = { 123L })
        assertEquals("failed: ${report.results.filter { !it.ok }}", 0, report.failed)
        assertTrue("expected checks", report.total >= 8)
        assertEquals(123L, report.whenMs)
        assertEquals(report.total, report.passed)
    }

    @Test fun everyCheckIsNamed() {
        val names = GoldenTasks.run(CharacterRegistry(pack)).results.map { it.name }
        assertEquals(names.size, names.distinct().size)
        listOf("tool_parse", "plan_json", "citation_markers", "budget_guard", "transfer_guard",
            "routing_privacy", "skill_manifest")
            .forEach { assertTrue("missing check $it", it in names) }
    }

    @Test fun reportStoreRoundTripsAndHandlesMissing() {
        val file = File(Files.createTempDirectory("kairos-golden-report").toFile(), "golden.json")
        val store = GoldenReportStore(file)
        assertNull(store.last())
        val report = GoldenReport(99L, listOf(GoldenResult("a", true), GoldenResult("b", false, "boom")))
        store.save(report)
        val loaded = GoldenReportStore(file).last()
        assertNotNull(loaded)
        assertEquals(1, loaded!!.passed)
        assertEquals(1, loaded.failed)
        assertEquals("boom", loaded.results.single { !it.ok }.error)
    }
}
