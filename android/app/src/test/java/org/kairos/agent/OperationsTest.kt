// SPDX-License-Identifier: GPL-3.0-or-later
// Pure error-fingerprint tests for Mission Control grouping.
package org.kairos.agent

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test
import org.kairos.agent.data.ErrorFingerprint

class OperationsTest {
    @Test fun fingerprintGroupsVariableNumbersAndAddresses() {
        val a = ErrorFingerprint.of("network", "timeout at 192.168.1.4 after 30 seconds")
        val b = ErrorFingerprint.of("network", "timeout at 10.0.0.9 after 90 seconds")
        assertEquals(a, b)
        assertNotEquals(a, ErrorFingerprint.of("database", "timeout at 10.0.0.9 after 90 seconds"))
    }
}
