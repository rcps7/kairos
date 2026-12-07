// SPDX-License-Identifier: GPL-3.0-or-later
// Durable job records and grouped error memory.
package org.kairos.agent

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.kairos.agent.data.OperationsStore

@RunWith(AndroidJUnit4::class)
class OperationsStoreTest {
    @Test fun jobsSurviveAndInterruptedOnRestart() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val name = "kairos_ops_test_${System.currentTimeMillis()}.db"
        ctx.deleteDatabase(name)
        val store = OperationsStore(ctx, name)
        try {
            store.queued("job-1", "chat")
            store.started("job-1")
            store.progress("job-1", "working")
            store.done("job-1")
            store.queued("job-2", "plan")
            store.started("job-2")
            store.markInterrupted()
            val jobs = store.recentJobs(10).associateBy { it.id }
            assertEquals("done", jobs["job-1"]!!.status)
            assertEquals("interrupted", jobs["job-2"]!!.status)
            assertTrue(jobs["job-2"]!!.error.contains("restarted"))
        } finally {
            store.close()
            ctx.deleteDatabase(name)
        }
    }

    @Test fun repeatedErrorsGroupByFingerprint() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val name = "kairos_ops_errors_${System.currentTimeMillis()}.db"
        ctx.deleteDatabase(name)
        val store = OperationsStore(ctx, name)
        try {
            store.recordError("network", "timeout at 10.0.0.2 after 30 seconds", "")
            store.recordError("network", "timeout at 10.0.0.9 after 90 seconds", "")
            val errors = store.recentErrors(10)
            assertEquals(1, errors.size)
            assertEquals(2, errors.single().count)
            store.clearErrors()
            assertTrue(store.recentErrors(10).isEmpty())
        } finally {
            store.close()
            ctx.deleteDatabase(name)
        }
    }
}
