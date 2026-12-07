// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Developed by RC. Local crash/error containment and rotating log.
package org.kairos.agent.data

import android.content.Context
import android.os.Process
import android.util.Log
import java.io.File
import java.io.PrintWriter
import java.io.StringWriter
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Records uncaught/coroutine errors before the process dies. This is not a desktop watchdog:
 * Android cannot keep a dead process alive. The goal is to persist a redacted diagnostic and let
 * the next launch show recovery state.
 */
class CrashReporter(
    private val context: Context,
    private val operations: OperationsStore,
) {
    private val dir = File(context.filesDir, "logs").apply { mkdirs() }
    private val log = File(dir, "crash.log")
    private val previous = Thread.getDefaultUncaughtExceptionHandler()

    fun install() {
        Thread.setDefaultUncaughtExceptionHandler { thread, error ->
            record("uncaught", error)
            if (previous != null) previous.uncaughtException(thread, error)
            else Process.killProcess(Process.myPid())
        }
    }

    fun record(category: String, error: Throwable, contextText: String = "") {
        runCatching {
            val sw = StringWriter()
            error.printStackTrace(PrintWriter(sw))
            val stack = redact(sw.toString())
            val message = redact((error.message ?: error.javaClass.simpleName)
                .ifBlank { error.javaClass.simpleName })
            operations.recordError(category, message, stack)
            appendLog(category, message, stack, redact(contextText))
        }.onFailure { Log.e("KAIROS", "Could not record error", it) }
    }

    fun recordMessage(category: String, message: String, contextText: String = "") {
        runCatching {
            val safe = redact(message)
            operations.recordError(category, safe, "")
            appendLog(category, safe, "", redact(contextText))
        }.onFailure { Log.e("KAIROS", "Could not record message", it) }
    }

    fun recentLog(): String = runCatching { log.takeIf { it.isFile }?.readText().orEmpty() }.getOrDefault("")

    private fun appendLog(category: String, message: String, stack: String, contextText: String) {
        val stamp = SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US).format(Date())
        val line = buildString {
            appendLine("[$stamp] $category: $message")
            if (contextText.isNotBlank()) appendLine(contextText.take(1000))
            if (stack.isNotBlank()) appendLine(stack.take(8000))
        }
        if (log.length() > MAX_LOG_BYTES) {
            File(dir, "crash.log.1").delete()
            log.renameTo(File(dir, "crash.log.1"))
        }
        log.appendText(line)
    }

    private fun redact(text: String): String = text
        .replace(Regex("kairos://pair\\?[^\\s]+"), "[pairing link redacted]")
        .replace(Regex("(?i)bearer\\s+[A-Za-z0-9._~+/=-]+"), "Bearer [redacted]")
        .replace(Regex("\\bsk-[A-Za-z0-9_-]{10,}\\b"), "[api key redacted]")
        .replace(Regex("\\b(token|password|secret)\\s*[=:]\\s*\\S+", RegexOption.IGNORE_CASE), "${'$'}1=[redacted]")

    private companion object {
        const val MAX_LOG_BYTES = 256 * 1024L
    }
}
