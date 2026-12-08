// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — rules for accepting a PC-hosted media transfer.
package org.kairos.agent.media

import java.io.File

/**
 * Validation shared by the PC media download path. The phone only accepts a file when the size
 * is sane and the PC-provided SHA-256 matches what actually arrived; a bad checksum deletes the
 * partial file instead of indexing it.
 */
object PcTransfer {
    const val MAX_BYTES: Long = 512L * 1024 * 1024
    const val MAX_CHUNK: Int = 256 * 1024
    private val SHA256 = Regex("^[0-9a-fA-F]{64}$")

    fun validSize(size: Long): Boolean = size in 1..MAX_BYTES

    fun validSha256(value: String): Boolean = SHA256.matches(value)

    /** Bytes to request at [offset] for a file of [size] (never past the end). */
    fun chunkLength(offset: Long, size: Long, max: Int = MAX_CHUNK): Int {
        require(size > 0) { "Invalid transfer size." }
        require(offset in 0 until size) { "Invalid transfer offset." }
        require(max in 1..MAX_CHUNK) { "Invalid chunk size." }
        return minOf(max.toLong(), size - offset).toInt()
    }

    fun hex(bytes: ByteArray): String = bytes.joinToString("") { "%02x".format(it) }

    /** A filename that does not silently overwrite an existing download. */
    fun uniqueTarget(dir: File, wanted: String): File {
        var target = File(dir, wanted)
        if (!target.exists()) return target
        val base = wanted.substringBeforeLast('.', wanted)
        val ext = wanted.substringAfterLast('.', "")
        var n = 1
        while (target.exists()) {
            target = File(dir, "$base ($n)${if (ext.isEmpty()) "" else ".$ext"}")
            n++
        }
        return target
    }
}
