"""Background job manager.

Long device operations run in threads and report through the EventBus as
``{"type": "job", "job_id": ..., "kind": ..., "state": ..., ...}`` events.
A job function receives the ``Job`` (for cooperative cancellation) and
returns a JSON-serialisable result.
"""

from __future__ import annotations

import threading
import time
import traceback
import uuid
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

from bpi_vif_manager.webapp.events import EventBus

# Terminal jobs are kept for history / late status polls, but bounded: a
# long-running app must not grow the registry without limit. Queued/running
# jobs are never evicted.
MAX_TERMINAL_JOBS = 500


class JobCancelledError(Exception):
    """Raised inside a job fn when cooperative cancellation was requested."""


class UserError(Exception):
    """Expected, user-facing failure (validation / busy): report, no traceback."""


class Job:
    def __init__(self, kind: str, device_id: str = "") -> None:
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind
        self.device_id = device_id
        self.state = "queued"  # queued | running | done | error
        self.result: Any = None
        self.error: dict | None = None
        self.created_at = time.time()
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def snapshot(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "device_id": self.device_id,
            "state": self.state,
            "result": self.result,
            "error": self.error,
        }


class JobManager:
    def __init__(self, events: EventBus) -> None:
        self._events = events
        self._lock = threading.Lock()
        # Insertion order doubles as the completion order for terminal jobs:
        # _finish() moves a job to the end when it finishes, so _prune_terminal
        # evicts the earliest-completed entries, not the oldest submissions.
        self._jobs: OrderedDict[str, Job] = OrderedDict()

    def submit(self, kind: str, fn: Callable[[Job], Any], device_id: str = "") -> Job:
        job = Job(kind, device_id=device_id)
        with self._lock:
            self._jobs[job.id] = job
        self._emit(job)
        thread = threading.Thread(target=self._run, args=(job, fn), daemon=True)
        thread.start()
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def active_jobs(self) -> list[Job]:
        with self._lock:
            return [j for j in self._jobs.values() if j.state in ("queued", "running")]

    def _run(self, job: Job, fn: Callable[[Job], Any]) -> None:
        job.state = "running"
        self._emit(job)
        try:
            job.result = fn(job)
            self._finish(job, "done")
        except JobCancelledError:
            job.result = None
            self._finish(job, "done")
        except Exception as e:  # noqa: BLE001 - report any op failure to the UI
            job.error = {"message": str(e) or e.__class__.__name__}
            if not isinstance(e, UserError):
                traceback.print_exc()
            self._finish(job, "error")
        self._emit(job)
        self._prune_terminal()

    def _finish(self, job: Job, state: str) -> None:
        """Mark *job* terminal and move it to the end of the completion order.

        Both steps happen under the lock so a concurrent prune never observes
        the job as terminal at its submission position: a long-running job that
        was submitted first must not be evicted the instant it finishes.
        """
        with self._lock:
            job.state = state
            if job.id in self._jobs:
                self._jobs.move_to_end(job.id)

    def _prune_terminal(self) -> None:
        """Drop the earliest-completed terminal jobs beyond MAX_TERMINAL_JOBS.

        ``_finish`` moves each completed job to the end of ``_jobs``, so the
        terminal entries appear in completion order (a long-running job that
        finishes last is kept ahead of jobs that finished earlier). Queued and
        running jobs stay where they are and are never evicted.
        """
        with self._lock:
            terminal = [
                job_id
                for job_id, job in self._jobs.items()
                if job.state not in ("queued", "running")
            ]
            overflow = len(terminal) - MAX_TERMINAL_JOBS
            for job_id in terminal[: max(0, overflow)]:
                del self._jobs[job_id]

    def _emit(self, job: Job) -> None:
        self._events.publish(
            {
                "type": "job",
                "job_id": job.id,
                "kind": job.kind,
                "device_id": job.device_id,
                "state": job.state,
                "result": job.result,
                "error": job.error,
            }
        )
