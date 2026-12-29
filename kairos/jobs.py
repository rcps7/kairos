"""A tiny FIFO background job queue.

Jobs run strictly one at a time, in submission order, each on its own worker
thread. This lets the UI stay responsive and lets the user *submit* more work
(chat turns, skills, background actions) while an earlier job is still running:
they simply wait their turn instead of colliding with the active one.

Deliberately free of any GUI toolkit so it can be unit-tested without a display.
Callers supply callbacks; when used from Qt those callbacks should emit signals
so widget updates happen on the GUI thread.
"""

import collections
import itertools
import logging
import threading

logger = logging.getLogger(__name__)

_ids = itertools.count(1)


def _safe_callback(callback, *args):
    if not callback:
        return
    try:
        callback(*args)
    except Exception:
        logger.exception("Job callback failed and was contained.")
_ids_lock = threading.Lock()


def _new_id() -> str:
    with _ids_lock:
        return f"job-{next(_ids)}"


class Job:
    """A unit of background work.

    ``run`` is called as ``run(emit_chunk, emit_progress)`` and should return the
    job's result. ``on_start``/``on_chunk``/``on_progress``/``on_done``/``on_error``
    receive the job id (and payload) and are invoked on the worker thread.

    ``cancel_event`` is a best-effort cooperative cancellation flag. Queued jobs
    can be removed before they start; running jobs check the flag at safe points
    (for example between plan steps or before a tool call).
    """

    def __init__(self, run, label="job", on_start=None, on_chunk=None,
                 on_progress=None, on_done=None, on_error=None, on_cancel=None,
                 id=None):
        self.id = id or _new_id()
        self.label = label
        self.run = run
        self.on_start = on_start
        self.on_chunk = on_chunk
        self.on_progress = on_progress
        self.on_done = on_done
        self.on_error = on_error
        self.on_cancel = on_cancel
        self.cancel_event = threading.Event()

    def cancel(self):
        self.cancel_event.set()

    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def emit_chunk(self, text):
        if self.on_chunk and text:
            self.on_chunk(self.id, text)

    def emit_progress(self, text):
        if self.on_progress and text:
            self.on_progress(self.id, text)


class JobQueue:
    """Serial FIFO runner for :class:`Job` objects."""

    def __init__(self, store=None):
        self._queue = collections.deque()
        self._lock = threading.Lock()
        self._current = None
        self._thread = None
        self._idle = threading.Event()
        self._idle.set()
        self.store = store

    def _persist(self, job, status, detail=""):
        if self.store:
            try:
                self.store.upsert(job.id, job.label, status, detail)
            except Exception:
                logger.debug("Job persistence failed", exc_info=True)

    # -- public API -----------------------------------------------------
    def submit(self, job: Job) -> str:
        """Append ``job`` and start it if the queue is idle."""
        with self._lock:
            self._queue.append(job)
            self._idle.clear()
            start = self._current is None
        self._persist(job, "queued")
        if start:
            self._start_next()
        return job.id

    def is_busy(self) -> bool:
        with self._lock:
            return self._current is not None

    def pending(self) -> int:
        """Number of jobs queued or running."""
        with self._lock:
            return len(self._queue) + (1 if self._current is not None else 0)

    def cancel(self, job_id: str) -> str:
        """Cancel a queued job or request cancellation of the running job.

        Returns ``"queued"`` when the job was removed before starting,
        ``"running"`` when the running job was asked to stop cooperatively, or
        ``"not_found"``.
        """
        cancelled_job = None
        with self._lock:
            if self._current is not None and self._current.id == job_id:
                self._current.cancel()
                self._persist(self._current, "cancelling")
                return "running"
            for idx, job in enumerate(self._queue):
                if job.id == job_id:
                    cancelled_job = job
                    del self._queue[idx]
                    job.cancel()
                    self._persist(job, "cancelled")
                    if not self._queue and self._current is None:
                        self._idle.set()
                    break
        if cancelled_job is not None:
            _safe_callback(cancelled_job.on_cancel, cancelled_job.id)
            return "queued"
        return "not_found"

    def wait_idle(self, timeout: float = None) -> bool:
        """Block until the queue drains (used by tests)."""
        return self._idle.wait(timeout)

    # -- internals ------------------------------------------------------
    def _start_next(self):
        with self._lock:
            if self._current is not None or not self._queue:
                return
            job = self._queue.popleft()
            self._current = job
            self._thread = threading.Thread(
                target=self._run_job, args=(job,), daemon=True,
                name=f"kairos-{job.label}")
            thread = self._thread
        thread.start()

    def _run_job(self, job: Job):
        try:
            if job.cancelled():
                self._persist(job, "cancelled")
                _safe_callback(job.on_cancel, job.id)
                return
            self._persist(job, "running")
            _safe_callback(job.on_start, job.id)
            result = job.run(job.emit_chunk, job.emit_progress)
            if (job.cancelled() and job.on_cancel
                    and not (isinstance(result, dict) and result.get("cancelled"))):
                self._persist(job, "cancelled")
                _safe_callback(job.on_cancel, job.id)
            else:
                self._persist(job, "done", str(result)[:500] if result is not None else "")
                _safe_callback(job.on_done, job.id, result)
        except Exception as exc:  # noqa: BLE001 - surfaced to the caller's handler
            logger.exception("Job '%s' failed", job.label)
            self._persist(job, "error", str(exc)[:500])
            _safe_callback(job.on_error, job.id, exc)
        finally:
            next_job = None
            with self._lock:
                self._current = None
                self._thread = None
                if self._queue:
                    next_job = self._queue.popleft()
                    self._current = next_job
                    self._thread = threading.Thread(
                        target=self._run_job, args=(next_job,), daemon=True,
                        name=f"kairos-{next_job.label}")
                    thread = self._thread
                else:
                    thread = None
                    self._idle.set()
            if thread is not None:
                thread.start()
