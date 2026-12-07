// SPDX-License-Identifier: GPL-3.0-or-later
// KAIROS for Android — Developed by RC. Port of kairos/jobs.py: a serial FIFO job queue.
// Jobs run strictly one at a time in submission order; the user can submit more work while one runs.
package org.kairos.agent.jobs

import kotlinx.coroutines.*
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

/** Optional durable observer for Mission Control; must never throw into the queue. */
interface JobObserver {
    fun onQueued(job: Job) {}
    fun onStart(job: Job) {}
    fun onProgress(job: Job, text: String) {}
    fun onDone(job: Job, result: Any?) {}
    fun onError(job: Job, error: Throwable) {}
    fun onCancelled(job: Job) {}
}

class Job(
    val label: String = "job",
    val id: String = "job-" + UUID.randomUUID().toString().replace("-", "").take(12),
    val onStart: ((String) -> Unit)? = null,
    val onChunk: ((String, String) -> Unit)? = null,
    val onProgress: ((String, String) -> Unit)? = null,
    val onDone: ((String, Any?) -> Unit)? = null,
    val onError: ((String, Throwable) -> Unit)? = null,
    val run: suspend (emitChunk: (String) -> Unit, emitProgress: (String) -> Unit) -> Any?,
) {
    private val cancelFlag = AtomicBoolean(false)
    val isCancelled: Boolean get() = cancelFlag.get()

    fun cancel() {
        cancelFlag.set(true)
    }

    fun emitChunk(text: String) { if (text.isNotEmpty()) onChunk?.invoke(id, text) }
    fun emitProgress(text: String) { if (text.isNotEmpty()) onProgress?.invoke(id, text) }
}

class JobQueue(
    scope: CoroutineScope = CoroutineScope(SupervisorJob() + Dispatchers.Default),
    private val observer: JobObserver? = null,
) {
    private val channel = Channel<Job>(Channel.UNLIMITED)
    private val count = AtomicInteger(0)
    private val _pending = MutableStateFlow(0)
    private val known = ConcurrentHashMap<String, Job>()
    @Volatile private var current: Job? = null

    /** Number of jobs queued or running (observable, e.g. for the foreground service). */
    val pendingFlow: StateFlow<Int> = _pending

    private inline fun notify(block: () -> Unit) {
        runCatching(block)
    }

    init {
        scope.launch {
            for (job in channel) {
                if (job.isCancelled) {
                    notify { observer?.onCancelled(job) }
                    known.remove(job.id)
                    _pending.value = count.decrementAndGet()
                    continue
                }
                current = job
                notify { observer?.onStart(job) }
                try {
                    job.onStart?.invoke(job.id)
                    val result = job.run(
                        { text -> job.emitChunk(text); notify { observer?.onProgress(job, text) } },
                        { text -> job.emitProgress(text); notify { observer?.onProgress(job, text) } },
                    )
                    job.onDone?.invoke(job.id, result)
                    notify { observer?.onDone(job, result) }
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Throwable) {
                    job.onError?.invoke(job.id, e)
                    notify { observer?.onError(job, e) }
                } finally {
                    current = null
                    known.remove(job.id)
                    _pending.value = count.decrementAndGet()
                }
            }
        }
    }

    fun submit(job: Job): String {
        known[job.id] = job
        _pending.value = count.incrementAndGet()
        notify { observer?.onQueued(job) }
        channel.trySend(job)
        return job.id
    }

    /** Cancel queued work; running work is cooperative and may finish its current call. */
    fun cancel(id: String): Boolean {
        val job = known[id] ?: return false
        job.cancel()
        if (job == current) notify { observer?.onProgress(job, "cancellation requested") }
        return true
    }

    fun isBusy(): Boolean = current != null
    fun pending(): Int = count.get()

    /** Suspend until the queue drains (tests). Returns false on timeout. */
    suspend fun waitIdle(timeoutMs: Long = 5000): Boolean =
        withTimeoutOrNull(timeoutMs) { while (count.get() > 0) delay(5); true } ?: false
}
