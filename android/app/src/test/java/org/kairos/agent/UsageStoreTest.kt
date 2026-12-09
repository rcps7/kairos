// SPDX-License-Identifier: GPL-3.0-or-later
// Daily token rollups, per-provider/model budget precedence, warning and hard stop.
package org.kairos.agent

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.kairos.agent.data.BudgetState
import org.kairos.agent.data.UsageStore
import java.io.File
import java.nio.file.Files
import java.time.LocalDate
import java.time.ZoneId

class UsageStoreTest {
    private val zone = ZoneId.of("UTC")
    private val day = LocalDate.of(2026, 12, 9)
    private var now = day.atStartOfDay(zone).toInstant().toEpochMilli()
    private val file: File = File(Files.createTempDirectory("kairos-usage").toFile(), "usage.json")

    private fun store() = UsageStore(file, clock = { now }, zone = zone)

    private fun advanceDays(n: Long) {
        now = day.plusDays(n).atStartOfDay(zone).toInstant().toEpochMilli()
    }

    @Test fun recordsRollUpPerProviderModel() {
        val s = store()
        s.record("moonshot", "kimi", 100, 20)
        s.record("moonshot", "kimi", 50, 10)
        s.record("openai", "gpt", 7, 3)
        val buckets = s.buckets()
        assertEquals(2, buckets.size)
        val kimi = buckets.first { it.provider == "moonshot" && it.model == "kimi" }
        assertEquals(150L, kimi.promptTokens)
        assertEquals(30L, kimi.completionTokens)
        assertEquals(2, kimi.calls)
        assertEquals(180L, kimi.total)
        assertEquals(190L, s.totalTokens())
        assertEquals(180L, s.usedToday("moonshot", ""))
        assertEquals(180L, s.usedToday("moonshot", "kimi"))
    }

    @Test fun blankNamesAreStable() {
        val s = store()
        s.record("", "", 10, 5)
        val b = s.buckets().single()
        assertEquals("unknown", b.provider)
        assertEquals("unknown", b.model)
        assertEquals(15L, b.total)
    }

    @Test fun negativeTokensAreIgnored() {
        val s = store()
        s.record("p", "m", -5, -1)
        assertEquals(0L, s.totalTokens())
        assertEquals(1, s.buckets().single().calls)
    }

    @Test fun noRuleMeansUnlimited() {
        val s = store()
        s.record("p", "m", 1_000_000, 0)
        val d = s.evaluate("p", "m", 80)
        assertEquals(BudgetState.UNLIMITED, d.state)
        assertNull(s.budgetFor("p", "m"))
    }

    @Test fun exactModelRuleBeatsProviderWildcard() {
        val s = store()
        s.setBudget("p", "*", 1000)
        s.setBudget("p", "cheap", 100)
        assertEquals(100, s.budgetFor("p", "cheap")?.dailyTokens)
        assertEquals(1000, s.budgetFor("p", "other")?.dailyTokens)
        s.record("p", "cheap", 95, 5)
        assertEquals(BudgetState.BLOCKED, s.evaluate("p", "cheap", 80).state)
        // The other model is unaffected by the exact rule.
        assertEquals(BudgetState.OK, s.evaluate("p", "other", 80).state)
    }

    @Test fun providerWildcardSumsAllModels() {
        val s = store()
        s.setBudget("p", "*", 1000)
        s.record("p", "a", 400, 0)
        s.record("p", "b", 400, 0)
        val d = s.evaluate("p", "b", 80)
        assertEquals(800L, d.used)
        assertEquals(BudgetState.WARN, d.state)
        assertEquals(80, d.percent)
        s.record("p", "c", 200, 0)
        assertEquals(BudgetState.BLOCKED, s.evaluate("p", "a", 80).state)
    }

    @Test fun warningThresholdThenHardStop() {
        val s = store()
        s.setBudget("p", "m", 1000)
        s.record("p", "m", 790, 0)
        assertEquals(BudgetState.OK, s.evaluate("p", "m", 80).state)
        s.record("p", "m", 10, 0)
        assertEquals(BudgetState.WARN, s.evaluate("p", "m", 80).state)
        s.record("p", "m", 200, 0)
        val d = s.evaluate("p", "m", 80)
        assertEquals(BudgetState.BLOCKED, d.state)
        assertEquals(0L, d.remaining)
        assertEquals(100, d.percent)
    }

    @Test fun warningIsMarkedOncePerDayPerScope() {
        val s = store()
        assertTrue(s.markWarned("p", "m"))
        assertFalse(s.markWarned("p", "m"))
        assertTrue(s.markWarned("p", "other"))
        advanceDays(1)
        assertTrue(s.markWarned("p", "m"))
    }

    @Test fun budgetsAndUsagePersistAcrossInstances() {
        val s = store()
        s.setBudget("p", "m", 2500)
        s.record("p", "m", 100, 50)
        val reopened = store()
        assertEquals(2500, reopened.budgetFor("p", "m")?.dailyTokens)
        assertEquals(150L, reopened.totalTokens())
    }

    @Test fun removingABudgetRestoresUnlimited() {
        val s = store()
        s.setBudget("p", "m", 10)
        s.record("p", "m", 100, 0)
        assertEquals(BudgetState.BLOCKED, s.evaluate("p", "m", 80).state)
        s.setBudget("p", "m", 0)
        assertNull(s.budgetFor("p", "m"))
        assertEquals(BudgetState.UNLIMITED, s.evaluate("p", "m", 80).state)
    }

    @Test fun dayRolloverStartsFreshCounters() {
        val s = store()
        s.setBudget("p", "m", 100)
        s.record("p", "m", 100, 0)
        assertEquals(BudgetState.BLOCKED, s.evaluate("p", "m", 80).state)
        advanceDays(1)
        assertEquals(0L, s.totalTokens())
        assertEquals(BudgetState.OK, s.evaluate("p", "m", 80).state)
    }

    @Test fun resetDayKeepsBudgets() {
        val s = store()
        s.setBudget("p", "m", 100)
        s.record("p", "m", 60, 0)
        s.resetDay()
        assertEquals(0L, s.totalTokens())
        assertEquals(100, s.budgetFor("p", "m")?.dailyTokens)
    }

    @Test fun oldDaysArePruned() {
        val s = store()
        s.setBudget("p", "m", 1000)
        s.record("p", "m", 10, 0)
        advanceDays(200)
        s.record("p", "m", 1, 0)
        // Only today's bucket survives the 90-day window.
        assertEquals(1, s.buckets().size)
        assertEquals(1L, s.totalTokens())
        assertEquals(1000, s.budgetFor("p", "m")?.dailyTokens)
    }

    @Test fun corruptFileStartsEmpty() {
        file.parentFile?.mkdirs()
        file.writeText("{not json")
        val s = store()
        assertEquals(0L, s.totalTokens())
        assertEquals(emptyList<Any>(), s.budgets())
        s.record("p", "m", 1, 1)
        assertEquals(2L, store().totalTokens())
    }
}
