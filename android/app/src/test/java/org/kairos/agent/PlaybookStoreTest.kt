// SPDX-License-Identifier: GPL-3.0-or-later
// Playbooks: save/list/get-by-id-or-name/delete, limits, persistence and corrupt files.
package org.kairos.agent

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.kairos.agent.data.PlaybookStore
import java.io.File
import java.nio.file.Files

class PlaybookStoreTest {
    private val file: File = File(Files.createTempDirectory("kairos-playbooks").toFile(), "playbooks.json")
    private var now = 1_000L

    private fun store() = PlaybookStore(file, clock = { now++ })

    @Test fun savesAndListsNewestFirst() {
        val s = store()
        val a = s.save("first goal", listOf("a1", "a2"), name = "First")
        val b = s.save("second goal", listOf("b1"), name = "Second")
        val list = s.list()
        assertEquals(listOf(b.id, a.id), list.map { it.id })
        assertEquals("First", a.name)
        assertEquals(listOf("a1", "a2"), a.steps)
    }

    @Test fun nameDefaultsToGoalAndIsTrimmed() {
        val s = store()
        val p = s.save("  Build a robot  ", listOf("one"), name = "   ")
        assertEquals("Build a robot", p.name)
        assertEquals("Build a robot", p.goal)
        assertEquals("Playbook", s.save("", emptyList()).name)
    }

    @Test fun lookupByIDOrNameIsCaseInsensitive() {
        val s = store()
        val p = s.save("goal", listOf("x"), name = "Deploy")
        assertEquals(p.id, s.get(p.id)?.id)
        assertEquals(p.id, s.get("deploy")?.id)
        assertEquals(p.id, s.get(" Deploy ")?.id)
        assertNull(s.get("missing"))
        assertNull(s.get(""))
    }

    @Test fun deleteByIdOrName() {
        val s = store()
        val a = s.save("g", listOf("1"), name = "A")
        val b = s.save("g", listOf("2"), name = "B")
        assertTrue(s.delete("A"))
        assertEquals(listOf(b.id), s.list().map { it.id })
        assertTrue(s.delete(b.id))
        assertFalse(s.delete("nope"))
        assertEquals(0, s.count())
    }

    @Test fun stepsAreTrimmedDroppedAndCapped() {
        val s = store()
        val p = s.save("g", (1..40).map { "  s$it  " } + listOf("", "  "))
        assertEquals(PlaybookStore.MAX_STEPS, p.steps.size)
        assertEquals("s1", p.steps.first())
    }

    @Test fun longTextIsTruncated() {
        val s = store()
        val p = s.save("g".repeat(5000), listOf("x".repeat(2000)), name = "n".repeat(300))
        assertEquals(PlaybookStore.MAX_GOAL, p.goal.length)
        assertEquals(PlaybookStore.MAX_STEP, p.steps.single().length)
        assertEquals(PlaybookStore.MAX_NAME, p.name.length)
    }

    @Test fun persistsAcrossInstances() {
        val p = store().save("goal", listOf("a"), name = "Keep", sourcePlanId = "plan-1")
        val reopened = store()
        val got = reopened.get(p.id)!!
        assertEquals("Keep", got.name)
        assertEquals(listOf("a"), got.steps)
        assertEquals("plan-1", got.sourcePlanId)
    }

    @Test fun corruptFileReadsAsEmptyAndRecovers() {
        file.parentFile?.mkdirs()
        file.writeText("{broken")
        val s = store()
        assertEquals(0, s.count())
        s.save("g", listOf("a"), name = "Recovered")
        assertEquals(1, store().count())
    }

    @Test fun listLimitIsBounded() {
        val s = store()
        repeat(3) { s.save("g$it", listOf("s")) }
        assertEquals(2, s.list(2).size)
        assertEquals(1, s.list(0).size)
    }
}
