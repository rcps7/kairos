// SPDX-License-Identifier: GPL-3.0-or-later
// Rules guarding the PC media download: declared size, checksum shape, chunk bounds and
// non-overwriting destination names.
package org.kairos.agent

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import org.kairos.agent.media.PcTransfer
import java.io.File
import java.nio.file.Files

class PcTransferTest {
    @Test fun sizeBounds() {
        assertFalse(PcTransfer.validSize(0))
        assertTrue(PcTransfer.validSize(1))
        assertTrue(PcTransfer.validSize(PcTransfer.MAX_BYTES))
        assertFalse(PcTransfer.validSize(PcTransfer.MAX_BYTES + 1))
        assertFalse(PcTransfer.validSize(-1))
    }

    @Test fun checksumMustBeSha256Hex() {
        assertTrue(PcTransfer.validSha256("0".repeat(64)))
        assertTrue(PcTransfer.validSha256("ABCDEF".repeat(10) + "ABCD"))
        assertFalse(PcTransfer.validSha256(""))
        assertFalse(PcTransfer.validSha256("0".repeat(63)))
        assertFalse(PcTransfer.validSha256("z".repeat(64)))
        assertFalse(PcTransfer.validSha256("0".repeat(65)))
    }

    @Test fun chunksNeverReadPastTheEnd() {
        assertEquals(1, PcTransfer.chunkLength(0, 1))
        assertEquals(100, PcTransfer.chunkLength(0, 100))
        assertEquals(100, PcTransfer.chunkLength(0, 10_000, max = 100))
        assertEquals(60, PcTransfer.chunkLength(10_000 - 60, 10_000, max = 100))
        assertTrue(PcTransfer.chunkLength(0, 1L + PcTransfer.MAX_CHUNK) == PcTransfer.MAX_CHUNK)
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsOffsetAtEnd() {
        PcTransfer.chunkLength(5, 5)
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsZeroSize() {
        PcTransfer.chunkLength(0, 0)
    }

    @Test(expected = IllegalArgumentException::class)
    fun rejectsOversizedChunkRequest() {
        PcTransfer.chunkLength(0, 10, max = PcTransfer.MAX_CHUNK + 1)
    }

    @Test fun hexDigestIsLowercaseFixedWidth() {
        assertEquals("000f10ff", PcTransfer.hex(byteArrayOf(0x00, 0x0f, 0x10, 0xff.toByte())))
        assertEquals(
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            PcTransfer.hex(java.security.MessageDigest.getInstance("SHA-256").digest(ByteArray(0))),
        )
    }

    @Test fun destinationNamesDoNotOverwrite() {
        val dir: File = Files.createTempDirectory("kairos-pc-transfer").toFile()
        try {
            val first = PcTransfer.uniqueTarget(dir, "Clip.mp4")
            assertEquals("Clip.mp4", first.name)
            first.writeText("one")
            val second = PcTransfer.uniqueTarget(dir, "Clip.mp4")
            assertEquals("Clip (1).mp4", second.name)
            second.writeText("two")
            val third = PcTransfer.uniqueTarget(dir, "Clip.mp4")
            assertEquals("Clip (2).mp4", third.name)
            third.writeText("three")
            assertEquals("one", first.readText())
            assertEquals("two", second.readText())

            val noExt = PcTransfer.uniqueTarget(dir, "notes")
            noExt.writeText("x")
            assertEquals("notes (1)", PcTransfer.uniqueTarget(dir, "notes").name)
        } finally {
            dir.deleteRecursively()
        }
    }
}
