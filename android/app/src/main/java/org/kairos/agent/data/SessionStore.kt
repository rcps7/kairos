// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Developed by RC. Room-backed conversation sessions.
package org.kairos.agent.data

import android.content.Context
import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.ForeignKey
import androidx.room.Index
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.PrimaryKey
import androidx.room.Query
import androidx.room.Room
import androidx.room.RoomDatabase
import java.util.UUID

@Entity(tableName = "chat_sessions")
data class ChatSessionEntity(
    @PrimaryKey val id: String,
    val name: String,
    val characterId: String,
    val createdAt: Long,
    val updatedAt: Long,
    /** LLM-written summary of messages up to [summaryThrough]. */
    val summary: String = "",
    val summaryThrough: Long = 0,
)

@Entity(
    tableName = "chat_messages",
    foreignKeys = [ForeignKey(
        entity = ChatSessionEntity::class,
        parentColumns = ["id"],
        childColumns = ["sessionId"],
        onDelete = ForeignKey.CASCADE,
    )],
    indices = [Index("sessionId")],
)
data class ChatMessageEntity(
    @PrimaryKey(autoGenerate = true) val id: Long = 0,
    val sessionId: String,
    val role: String,
    val content: String,
    val ts: Long,
)

@Dao
interface ChatDao {
    @Query("SELECT COUNT(*) FROM chat_sessions")
    fun sessionCount(): Int

    @Query("SELECT * FROM chat_sessions ORDER BY updatedAt DESC")
    fun allSessions(): List<ChatSessionEntity>

    @Query("SELECT * FROM chat_sessions ORDER BY updatedAt DESC LIMIT 1")
    fun latestSession(): ChatSessionEntity?

    @Query("SELECT * FROM chat_sessions WHERE id=:id")
    fun session(id: String): ChatSessionEntity?

    @Query("SELECT * FROM chat_sessions WHERE name=:name ORDER BY updatedAt DESC LIMIT 1")
    fun sessionByName(name: String): ChatSessionEntity?

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    fun upsertSession(session: ChatSessionEntity)

    @Query("DELETE FROM chat_sessions WHERE id=:id")
    fun deleteSession(id: String)

    @Query("UPDATE chat_sessions SET updatedAt=:ts, characterId=:characterId WHERE id=:id")
    fun touchSession(id: String, ts: Long, characterId: String)

    @Query("UPDATE chat_sessions SET summary=:summary, summaryThrough=:through, updatedAt=:ts WHERE id=:id")
    fun setSummary(id: String, summary: String, through: Long, ts: Long)

    @Query("UPDATE chat_sessions SET summary='', summaryThrough=0, updatedAt=:ts WHERE id=:id")
    fun resetSummary(id: String, ts: Long)

    @Insert
    fun insertMessage(message: ChatMessageEntity): Long

    @Query("DELETE FROM chat_messages WHERE sessionId=:id")
    fun deleteMessages(id: String)

    @Query("SELECT * FROM (SELECT * FROM chat_messages WHERE sessionId=:id ORDER BY id DESC LIMIT :limit) ORDER BY id ASC")
    fun recentMessages(id: String, limit: Int): List<ChatMessageEntity>

    @Query("SELECT * FROM chat_messages WHERE sessionId=:id AND id>:after ORDER BY id ASC LIMIT :limit")
    fun messagesAfter(id: String, after: Long, limit: Int): List<ChatMessageEntity>

    @Query("SELECT * FROM chat_messages WHERE sessionId=:id ORDER BY id ASC")
    fun allMessages(id: String): List<ChatMessageEntity>

    @Query("SELECT COUNT(*) FROM chat_messages WHERE sessionId=:id")
    fun messageCount(id: String): Int

    @Query("SELECT COALESCE(SUM(LENGTH(content)), 0) FROM chat_messages WHERE sessionId=:id")
    fun characterCount(id: String): Int
}

@Database(entities = [ChatSessionEntity::class, ChatMessageEntity::class], version = 1, exportSchema = false)
abstract class KairosRoomDb : RoomDatabase() {
    abstract fun chatDao(): ChatDao
}

data class CompactionSource(
    val previousSummary: String,
    val messages: List<ChatMessageEntity>,
    val throughId: Long,
)

/**
 * Sessions live in their own Room database. Existing `kairos.db` memory/library/plan tables stay
 * untouched, and the pre-Room message log is imported once into a default session.
 */
class SessionStore(
    context: Context,
    private val legacy: MemoryStore,
    private val settings: Settings,
    dbName: String = "kairos_room.db",
) {
    private val db: KairosRoomDb = Room.databaseBuilder(
        context.applicationContext,
        KairosRoomDb::class.java,
        dbName,
    ).build()
    private val dao = db.chatDao()

    fun close() = db.close()

    @Synchronized
    fun bootstrap(): String {
        val stored = settings.activeSessionId
        if (stored.isNotBlank()) dao.session(stored)?.let { if (it.name != TELEGRAM_SESSION) return it.id }
        val latest = preferredSession()
        if (latest != null) {
            settings.activeSessionId = latest.id
            return latest.id
        }
        val initial = create("Main", settings.activeCharacter)
        // One-time import from the pre-Room message table, then remove the duplicate legacy copy.
        val imported = runCatching {
            legacy.allMessages().forEach { old ->
                dao.insertMessage(ChatMessageEntity(
                    sessionId = initial.id,
                    role = old.role,
                    content = old.content,
                    ts = old.ts,
                ))
            }
            true
        }.getOrDefault(false)
        if (imported) legacy.clearMessages()
        settings.activeSessionId = initial.id
        return initial.id
    }

    fun all(): List<ChatSessionEntity> = dao.allSessions()

    /** Chat-screen sessions; the Telegram transcript is intentionally hidden from this list. */
    fun chatSessions(): List<ChatSessionEntity> =
        dao.allSessions().filter { it.name != TELEGRAM_SESSION }

    fun session(id: String): ChatSessionEntity? = dao.session(id)

    fun byName(name: String): ChatSessionEntity? = dao.sessionByName(name)

    fun newSession(characterId: String): ChatSessionEntity =
        create("Session ${dao.sessionCount() + 1}", characterId)

    fun ensureNamed(name: String, characterId: String): ChatSessionEntity =
        dao.sessionByName(name) ?: create(name, characterId)

    private fun preferredSession(): ChatSessionEntity? =
        dao.allSessions().firstOrNull { it.name != TELEGRAM_SESSION }

    fun setCharacter(id: String, characterId: String) {
        val now = System.currentTimeMillis()
        dao.touchSession(id, now, characterId)
    }

    fun select(id: String): String {
        if (dao.session(id) == null) return bootstrap()
        settings.activeSessionId = id
        return id
    }

    fun recent(id: String, limit: Int = 100): List<ChatMessageEntity> = dao.recentMessages(id, limit)

    fun contextMessages(id: String, limit: Int = 40): List<ChatMessageEntity> {
        val s = dao.session(id) ?: return emptyList()
        return dao.messagesAfter(id, s.summaryThrough, limit)
    }

    fun append(id: String, role: String, content: String): Long {
        if (id.isBlank()) return -1
        val now = System.currentTimeMillis()
        val row = dao.insertMessage(ChatMessageEntity(sessionId = id, role = role, content = content, ts = now))
        dao.touchSession(id, now, settings.activeCharacter)
        return row
    }

    fun clear(id: String) {
        val now = System.currentTimeMillis()
        dao.deleteMessages(id)
        dao.resetSummary(id, now)
        dao.touchSession(id, now, settings.activeCharacter)
    }

    /** Delete a session; return the session that should be shown next. */
    fun forget(id: String): String {
        dao.deleteSession(id)
        val latest = preferredSession()
        if (latest != null) {
            settings.activeSessionId = latest.id
            return latest.id
        }
        val replacement = create("Main", settings.activeCharacter)
        settings.activeSessionId = replacement.id
        return replacement.id
    }

    fun needsCompaction(id: String): Boolean {
        if (dao.messageCount(id) <= settings.contextMaxMessages &&
            dao.characterCount(id) <= settings.contextMaxChars
        ) return false
        return compactionSource(id) != null
    }

    /** Old messages for a summary; recent messages stay verbatim and are never included. */
    fun compactionSource(id: String, keepRecent: Int = settings.contextKeepRecent): CompactionSource? {
        val s = dao.session(id) ?: return null
        val all = dao.allMessages(id)
        val keep = keepRecent.coerceIn(4, 80)
        if (all.size <= keep) return null
        val old = all.dropLast(keep).filter { it.id > s.summaryThrough }
        if (old.size < 4) return null
        return CompactionSource(s.summary, old, old.last().id)
    }

    fun setSummary(id: String, summary: String, through: Long) {
        dao.setSummary(id, summary.take(6000), through, System.currentTimeMillis())
    }

    private fun create(name: String, characterId: String): ChatSessionEntity {
        val now = System.currentTimeMillis()
        val session = ChatSessionEntity(
            id = UUID.randomUUID().toString().replace("-", ""),
            name = name,
            characterId = characterId.ifBlank { "general" },
            createdAt = now,
            updatedAt = now,
        )
        dao.upsertSession(session)
        return session
    }

    private companion object {
        const val TELEGRAM_SESSION = "Telegram"
    }
}
