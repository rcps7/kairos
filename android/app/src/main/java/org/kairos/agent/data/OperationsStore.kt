// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Developed by RC. Durable operations/error records for Mission Control.
package org.kairos.agent.data

import android.content.Context
import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.PrimaryKey
import androidx.room.Query
import androidx.room.Room
import androidx.room.RoomDatabase
import java.security.MessageDigest

@Entity(tableName = "job_records")
data class JobRecordEntity(
    @PrimaryKey val id: String,
    val label: String,
    val status: String,
    val progress: String = "",
    val error: String = "",
    val created: Long,
    val started: Long? = null,
    val finished: Long? = null,
)

@Entity(tableName = "error_records")
data class ErrorRecordEntity(
    @PrimaryKey val fingerprint: String,
    val category: String,
    val message: String,
    val stack: String,
    val firstTs: Long,
    val lastTs: Long,
    val count: Int,
)

@Dao
interface OperationsDao {
    @Insert(onConflict = OnConflictStrategy.REPLACE)
    fun putJob(job: JobRecordEntity)

    @Query("UPDATE job_records SET status=:status, started=:ts WHERE id=:id")
    fun startJob(id: String, status: String, ts: Long)

    @Query("UPDATE job_records SET progress=:progress WHERE id=:id")
    fun progressJob(id: String, progress: String)

    @Query("UPDATE job_records SET status=:status, finished=:ts, error=:error WHERE id=:id")
    fun finishJob(id: String, status: String, ts: Long, error: String)

    @Query("UPDATE job_records SET status='interrupted', finished=:ts, error='App restarted before this job finished' WHERE status IN ('queued','running','cancelling')")
    fun markInterrupted(ts: Long)

    @Query("SELECT * FROM job_records ORDER BY created DESC LIMIT :limit")
    fun recentJobs(limit: Int): List<JobRecordEntity>

    @Query("SELECT * FROM error_records ORDER BY lastTs DESC LIMIT :limit")
    fun recentErrors(limit: Int): List<ErrorRecordEntity>

    @Query("SELECT * FROM error_records WHERE fingerprint=:fingerprint")
    fun error(fingerprint: String): ErrorRecordEntity?

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    fun putError(error: ErrorRecordEntity)

    @Query("DELETE FROM error_records")
    fun clearErrors()
}

@Database(entities = [JobRecordEntity::class, ErrorRecordEntity::class], version = 1, exportSchema = false)
abstract class KairosOperationsDb : RoomDatabase() {
    abstract fun operationsDao(): OperationsDao
}

object ErrorFingerprint {
    /** Stable across varying numbers/addresses, so repeated faults group together. */
    fun of(category: String, message: String): String {
        val normalized = message
            .replace(Regex("0x[0-9a-fA-F]+"), "0x#")
            .replace(Regex("\\b\\d+\\b"), "#")
            .take(800)
        return MessageDigest.getInstance("SHA-256")
            .digest("$category|$normalized".toByteArray())
            .joinToString("") { "%02x".format(it) }
            .take(20)
    }
}

class OperationsStore(
    context: Context,
    dbName: String = "kairos_ops.db",
) {
    private val db: KairosOperationsDb = Room.databaseBuilder(
        context.applicationContext,
        KairosOperationsDb::class.java,
        dbName,
    )
        // Queue submissions happen on the main thread; these are tiny, ordered status writes.
        // Reads and all heavier work still run off-main.
        .allowMainThreadQueries()
        .build()
    private val dao = db.operationsDao()

    fun close() = db.close()

    fun queued(id: String, label: String, created: Long = System.currentTimeMillis()) {
        dao.putJob(JobRecordEntity(id, label.take(120), "queued", created = created))
    }

    fun started(id: String) {
        dao.startJob(id, "running", System.currentTimeMillis())
    }

    fun progress(id: String, text: String) {
        dao.progressJob(id, text.take(500))
    }

    fun done(id: String) {
        dao.finishJob(id, "done", System.currentTimeMillis(), "")
    }

    fun failed(id: String, error: Throwable) {
        dao.finishJob(id, "error", System.currentTimeMillis(), (error.message ?: error.javaClass.simpleName).take(500))
    }

    fun cancelled(id: String) {
        dao.finishJob(id, "cancelled", System.currentTimeMillis(), "")
    }

    fun markInterrupted() {
        dao.markInterrupted(System.currentTimeMillis())
    }

    fun recentJobs(limit: Int = 50): List<JobRecordEntity> = dao.recentJobs(limit)

    fun recentErrors(limit: Int = 50): List<ErrorRecordEntity> = dao.recentErrors(limit)

    fun recordError(category: String, message: String, stack: String): ErrorRecordEntity {
        val fingerprint = ErrorFingerprint.of(category, message)
        val now = System.currentTimeMillis()
        val previous = dao.error(fingerprint)
        val record = if (previous == null) {
            ErrorRecordEntity(fingerprint, category.take(80), message.take(500), stack.take(12_000), now, now, 1)
        } else {
            previous.copy(
                message = message.take(500),
                stack = stack.take(12_000),
                lastTs = now,
                count = previous.count + 1,
            )
        }
        dao.putError(record)
        return record
    }

    fun clearErrors() = dao.clearErrors()
}
