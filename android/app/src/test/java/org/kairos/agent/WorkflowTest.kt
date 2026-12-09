// SPDX-License-Identifier: GPL-3.0-or-later
// Workflow store CRUD, run history/approvals, schedule math and the deterministic briefing.
package org.kairos.agent

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.kairos.agent.agent.Plan
import org.kairos.agent.agent.PlanStep
import org.kairos.agent.data.Briefing
import org.kairos.agent.data.BriefingComposer
import org.kairos.agent.data.BriefingStore
import org.kairos.agent.data.CalendarEvent
import org.kairos.agent.data.Workflow
import org.kairos.agent.data.WorkflowRun
import org.kairos.agent.data.WorkflowSchedule
import org.kairos.agent.data.WorkflowStore
import java.io.File
import java.nio.file.Files
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId

class WorkflowTest {
    private val zone = ZoneId.of("UTC")
    private val dir = Files.createTempDirectory("kairos-workflows").toFile()
    private val file = File(dir, "workflows.json")
    private var now = 1_000L

    private fun store() = WorkflowStore(file, clock = { now })

    private fun at(date: LocalDate, time: LocalTime, zone: ZoneId = this.zone): Long =
        date.atTime(time).atZone(zone).toInstant().toEpochMilli()

    @Test fun addsListsAndValidatesWorkflows() {
        val s = store()
        val w = s.add("  Morning  ", listOf(" a ", "", " b "), trigger = "daily", time = "7:5")
        assertEquals("Morning", w.name)
        assertEquals(listOf("a", "b"), w.steps)
        assertEquals("daily", w.trigger)
        assertEquals("07:05", w.time)
        assertEquals(w.id, s.get(w.id)?.id)
        assertEquals(1, s.count())
    }

    @Test fun triggerTimeAndIntervalAreBounded() {
        val s = store()
        val badTrigger = s.add("x", listOf("a"), trigger = "webhook")
        assertEquals("manual", badTrigger.trigger)
        val clamped = s.add("y", listOf("a"), trigger = "interval", intervalMinutes = 1)
        assertEquals(5, clamped.intervalMinutes)
        val tooLong = s.add("z", listOf("a"), trigger = "interval", intervalMinutes = 99_999)
        assertEquals(24 * 60, tooLong.intervalMinutes)
        assertEquals("08:00", s.add("t", listOf("a"), time = "99:99").time)
    }

    @Test fun updateAndDelete() {
        val s = store()
        val w = s.add("one", listOf("a"))
        val updated = s.update(w.copy(name = "two", steps = listOf("b", "c"), enabled = false))!!
        assertEquals("two", updated.name)
        assertEquals(listOf("b", "c"), updated.steps)
        assertFalse(updated.enabled)
        assertTrue(s.delete(w.id))
        assertNull(s.get(w.id))
        assertFalse(s.delete("missing"))
    }

    @Test fun runHistoryNewestFirstAndApprovals() {
        val s = store()
        val w = s.add("deploy", listOf("a"))
        s.recordRun(WorkflowRun("r1", w.id, "deploy", "done", "manual", 100, 200, "ok"))
        s.recordRun(WorkflowRun("r2", w.id, "deploy", "awaiting_approval", "daily", 300))
        s.recordRun(WorkflowRun("r3", w.id, "deploy", "error", "manual", 250, 260, error = "boom"))
        assertEquals(listOf("r2", "r3", "r1"), s.runs().map { it.id })
        assertEquals(listOf("r2"), s.pendingApprovals().map { it.id })
        assertEquals("boom", s.runs().single { it.id == "r3" }.error)
    }

    @Test fun updateRunAndMarkRun() {
        val s = store()
        val w = s.add("w", listOf("a"))
        s.recordRun(WorkflowRun("r", w.id, "w", "awaiting_approval", "manual", 10))
        s.updateRun("r") { it.copy(status = "denied", finished = 20) }
        assertEquals("denied", s.getRun("r")?.status)
        s.markRun(w.id, 1234)
        assertEquals(1234L, s.get(w.id)?.lastRun)
        assertNull(s.updateRun("missing") { it })
    }

    @Test fun deletingWorkflowRemovesItsRuns() {
        val s = store()
        val w = s.add("w", listOf("a"))
        s.recordRun(WorkflowRun("r", w.id, "w", "done", "manual", 1, 2, "ok"))
        s.delete(w.id)
        assertTrue(s.runs().isEmpty())
    }

    @Test fun persistsAndRecoversFromCorruption() {
        store().add("keep", listOf("a"))
        assertEquals("keep", store().list().single().name)
        file.writeText("{broken")
        assertEquals(0, store().count())
        store().add("fresh", listOf("a"))
        assertEquals("fresh", store().list().single().name)
    }

    @Test fun normalizeTimeAcceptsShortAndRejectsBadInput() {
        assertEquals("07:05", WorkflowStore.normalizeTime("7:5"))
        assertEquals("00:00", WorkflowStore.normalizeTime("0:0"))
        assertEquals("23:59", WorkflowStore.normalizeTime("23:59"))
        assertNull(WorkflowStore.normalizeTime("24:00"))
        assertNull(WorkflowStore.normalizeTime("12:60"))
        assertNull(WorkflowStore.normalizeTime("noon"))
        assertNull(WorkflowStore.normalizeTime("12"))
    }

    // ---- schedule ----

    @Test fun manualAndDisabledAreNeverDue() {
        val s = store()
        assertFalse(WorkflowSchedule.isDue(s.add("m", listOf("a")), now, zone))
        assertFalse(WorkflowSchedule.isDue(
            s.add("d", listOf("a"), trigger = "daily").copy(enabled = false), now, zone))
    }

    @Test fun intervalUsesLastRunAndMinimum() {
        val base = Workflow("i", "i", listOf("a"), trigger = "interval", intervalMinutes = 60)
        assertTrue(WorkflowSchedule.isDue(base, now, zone))
        val ran = base.copy(lastRun = now - 59 * 60_000)
        assertFalse(WorkflowSchedule.isDue(ran, now, zone))
        assertTrue(WorkflowSchedule.isDue(ran.copy(lastRun = now - 60 * 60_000), now, zone))
        val clamped = base.copy(intervalMinutes = 1, lastRun = now - 5 * 60_000)
        assertTrue(WorkflowSchedule.isDue(clamped, now, zone))
    }

    @Test fun dailyRunsOnceAfterTheScheduledTime() {
        val date = LocalDate.of(2026, 12, 9)
        val base = Workflow("d", "d", listOf("a"), trigger = "daily", time = "08:00")
        val before = at(date, LocalTime.of(7, 59))
        val after = at(date, LocalTime.of(8, 1))
        val yesterdayRun = at(date.minusDays(1), LocalTime.of(8, 5))
        val todayRun = at(date, LocalTime.of(8, 5))

        assertFalse(WorkflowSchedule.isDue(base, before, zone))
        assertTrue(WorkflowSchedule.isDue(base, after, zone))
        assertTrue(WorkflowSchedule.isDue(base.copy(lastRun = yesterdayRun), after, zone))
        assertFalse(WorkflowSchedule.isDue(base.copy(lastRun = todayRun), after, zone))
        // Next day it is due again.
        val nextMorning = at(date.plusDays(1), LocalTime.of(8, 1))
        assertTrue(WorkflowSchedule.isDue(base.copy(lastRun = todayRun), nextMorning, zone))
    }

    @Test fun invalidDailyTimeFailsClosed() {
        val w = Workflow("d", "d", listOf("a"), trigger = "daily", time = "nope")
        assertFalse(WorkflowSchedule.isDue(w, now, zone))
        assertNull(WorkflowSchedule.dailyInstant("nope", now, zone))
    }

    // ---- briefing ----

    @Test fun briefingComposesLocalFacts() {
        val date = LocalDate.of(2026, 12, 9)
        val noon = at(date, LocalTime.NOON)
        val plan = Plan("p1", "Ship the release", "open", noon, listOf(
            PlanStep("s1", 0, "build", "done", "ok"),
            PlanStep("s2", 1, "test", "todo", ""),
        ))
        val done = Plan("p2", "Already finished", "done", noon, listOf(
            PlanStep("s3", 0, "x", "done", "ok"),
        ))
        val events = listOf(
            CalendarEvent("Standup", at(date, LocalTime.of(9, 0)), at(date, LocalTime.of(9, 30)),
                false, "Room 2"),
            CalendarEvent("Holiday", noon, noon, true),
        )
        val approvals = listOf(WorkflowRun("r", "w", "Deploy site", "awaiting_approval", "manual", noon))
        val text = BriefingComposer.compose(
            nowMs = noon, plans = listOf(plan, done), events = events, approvals = approvals,
            usageTotal = 12_345, budgetNotes = listOf("p/m: 12345/20000 tokens (61%)"), zone = zone,
        )
        assertTrue(text.contains("2026-12-09"))
        assertTrue(text.contains("Standup"))
        assertTrue(text.contains("09:00"))
        assertTrue(text.contains("All day — Holiday"))
        assertTrue(text.contains("Ship the release (1/2 steps)"))
        assertFalse("finished plans are hidden", text.contains("Already finished"))
        assertTrue(text.contains("Deploy site"))
        assertTrue(text.contains("12345 tokens"))
        assertTrue(text.contains("61%"))
    }

    @Test fun briefingHandlesEmptyDay() {
        val text = BriefingComposer.compose(
            nowMs = at(LocalDate.of(2026, 12, 9), LocalTime.NOON),
            plans = emptyList(), events = emptyList(), approvals = emptyList(), usageTotal = 0,
            zone = zone,
        )
        assertTrue(text.contains("no events today"))
        assertTrue(text.contains("none in progress"))
        assertFalse(text.contains("Waiting for approval"))
    }

    @Test fun briefingStoreRoundTripsAndSurvivesCorruption() {
        val bFile = File(dir, "briefing.json")
        val s = BriefingStore(bFile)
        assertNull(s.last())
        s.save(Briefing(50, "hello", "local", listOf(CalendarEvent("e", 1, 2))))
        val loaded = BriefingStore(bFile).last()
        assertNotNull(loaded)
        assertEquals("hello", loaded!!.text)
        assertEquals(1, loaded.events.size)
        bFile.writeText("nope")
        assertNull(BriefingStore(bFile).last())
    }
}
