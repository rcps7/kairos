// SPDX-License-Identifier: GPL-3.0-or-later
// Room conversation sessions, clear/forget isolation and LLM-context compaction boundaries.
package org.kairos.agent

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.kairos.agent.data.MemoryStore
import org.kairos.agent.data.SessionStore
import org.kairos.agent.data.Settings

@RunWith(AndroidJUnit4::class)
class SessionStoreTest {
    private fun newStore(tag: String, settings: Settings): Pair<SessionStore, String> {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val name = "kairos_room_test_${tag}_${System.currentTimeMillis()}.db"
        ctx.deleteDatabase(name)
        return SessionStore(ctx, MemoryStore(ctx, null), settings, name) to name
    }

    @Test fun sessionsAreIsolatedAndExplicitlyCleared() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val settings = Settings(ctx)
        val (store, name) = newStore("sessions", settings)
        try {
            val first = store.bootstrap()
            store.append(first, "user", "hello")
            store.append(first, "assistant", "hi")
            assertEquals(2, store.recent(first).size)

            val second = store.newSession("law_assist")
            assertNotEquals(first, second.id)
            assertEquals(0, store.recent(second.id).size)
            store.append(second.id, "user", "second session")
            assertEquals(2, store.recent(first).size)
            assertEquals(1, store.recent(second.id).size)

            val next = store.forget(second.id)
            assertEquals(first, next)
            assertNotNull(store.session(first))

            store.clear(first)
            assertEquals(0, store.recent(first).size)
        } finally {
            store.close()
            ctx.deleteDatabase(name)
        }
    }

    @Test fun importsLegacyMessagesIntoTheFirstSession() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val settings = Settings(ctx)
        val name = "kairos_room_test_import_${System.currentTimeMillis()}.db"
        ctx.deleteDatabase(name)
        val legacy = MemoryStore(ctx, null)
        legacy.addMessage("user", "old user")
        legacy.addMessage("assistant", "old assistant")
        val store = SessionStore(ctx, legacy, settings, name)
        try {
            val id = store.bootstrap()
            val messages = store.recent(id, 10)
            assertEquals(listOf("old user", "old assistant"), messages.map { it.content })
        } finally {
            store.close()
            ctx.deleteDatabase(name)
        }
    }

    @Test fun compactionKeepsRecentMessagesAndAdvancesCursor() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val settings = Settings(ctx)
        settings.contextMaxMessages = 20
        settings.contextKeepRecent = 5
        settings.contextMaxChars = 200_000
        val (store, name) = newStore("compact", settings)
        try {
            val id = store.bootstrap()
            repeat(26) { i -> store.append(id, if (i % 2 == 0) "user" else "assistant", "message $i") }
            assertTrue(store.needsCompaction(id))
            val source = store.compactionSource(id)!!
            assertEquals(21, source.messages.size)
            store.setSummary(id, "summary", source.throughId)
            val context = store.contextMessages(id, 40)
            assertEquals(5, context.size)
            assertEquals("message 21", context.first().content)
        } finally {
            settings.contextMaxMessages = 80
            settings.contextMaxChars = 24_000
            settings.contextKeepRecent = 20
            store.close()
            ctx.deleteDatabase(name)
        }
    }
}
