// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — reusable plans ("playbooks") distilled from successful executions.
// Mirrors kairos/playbooks.py: a small JSON document, newest first, looked up by id or name.
package org.kairos.agent.data

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.io.File
import java.util.UUID

private const val MAX_BYTES = 4L * 1024 * 1024

@Serializable
data class Playbook(
    val id: String,
    val name: String,
    val goal: String,
    val steps: List<String> = emptyList(),
    val sourcePlanId: String? = null,
    val created: Long = 0,
)

class PlaybookStore(
    private val file: File,
    private val clock: () -> Long = System::currentTimeMillis,
) {
    private val json = Json { ignoreUnknownKeys = true; prettyPrint = true }

    @Synchronized
    fun save(goal: String, steps: List<String>, name: String = "", sourcePlanId: String? = null): Playbook {
        val clean = steps.map { it.trim() }.filter { it.isNotEmpty() }.take(MAX_STEPS)
        val item = Playbook(
            id = UUID.randomUUID().toString().replace("-", "").take(12),
            name = (name.trim().ifEmpty { goal.trim() }.ifEmpty { "Playbook" }).take(MAX_NAME),
            goal = goal.trim().take(MAX_GOAL),
            steps = clean.map { it.take(MAX_STEP) },
            sourcePlanId = sourcePlanId,
            created = clock(),
        )
        write(read() + item)
        return item
    }

    @Synchronized
    fun list(limit: Int = 100): List<Playbook> =
        read().sortedByDescending { it.created }.take(limit.coerceIn(1, 1000))

    @Synchronized
    fun get(idOrName: String): Playbook? {
        val key = idOrName.trim().lowercase()
        if (key.isEmpty()) return null
        return read().firstOrNull { it.id.lowercase() == key } ?: read()
            .firstOrNull { it.name.lowercase() == key }
    }

    @Synchronized
    fun delete(idOrName: String): Boolean {
        val key = idOrName.trim().lowercase()
        if (key.isEmpty()) return false
        val items = read()
        val kept = items.filterNot { it.id.lowercase() == key || it.name.lowercase() == key }
        if (kept.size == items.size) return false
        write(kept)
        return true
    }

    @Synchronized
    fun count(): Int = read().size

    private fun read(): List<Playbook> = runCatching {
        if (file.exists() && file.length() <= MAX_BYTES) {
            json.decodeFromString<List<Playbook>>(file.readText())
        } else emptyList()
    }.getOrDefault(emptyList())

    private fun write(items: List<Playbook>) {
        runCatching {
            file.parentFile?.mkdirs()
            val temp = File(file.parentFile, "${file.name}.tmp")
            temp.writeText(json.encodeToString(kotlinx.serialization.builtins.ListSerializer(Playbook.serializer()), items))
            if (!temp.renameTo(file)) {
                temp.copyTo(file, overwrite = true)
                temp.delete()
            }
        }
    }

    companion object {
        const val MAX_NAME = 120
        const val MAX_GOAL = 2000
        const val MAX_STEP = 500
        const val MAX_STEPS = 30
    }
}
