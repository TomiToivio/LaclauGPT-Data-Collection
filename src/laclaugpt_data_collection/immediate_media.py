"""Start a media download the moment a video is detected (#568).

The cron media runner exists and works, but it is a *recovery* mechanism: on a TikTok post the
signed `downloadAddr` can expire within minutes, so a runner that wakes on the next tick may find
nothing but a 403. This module is the normal path — a small bounded queue that the capture server
feeds as records arrive, so the first attempt happens in seconds rather than at the next cron.

Design rules, in order of importance:

1. **Never block or crash the capture path.** The browser is the producer and it must stay
   responsive; if the queue is full the job is dropped and counted, not waited on.
2. **One attempt per media key.** Repeated captures of the same post (a re-scroll, a page reload)
   must not start duplicate downloads. The queue remembers keys it has seen and ignores them.
3. **Failures are visible, never silent.** A failed download keeps its reason in the counters and,
   when a callback is given, reaches the caller's logging. The cron runner retries it later with
   the store's own attempt accounting.
4. **Shutdown is explicit.** ``close()`` drains what is in flight within a timeout so a test or a
   clean process exit does not leave threads downloading into a closed store.

The queue deliberately does not decide *which* platforms or projects get immediate treatment; the
caller submits jobs. In AI26 that is the TikTok multimodal pilot only, because normal AI26
collection is text-only by design.
"""

from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Protocol
from collections.abc import Iterable

from .media import CaptureTimeMediaHandoff, MediaDownloader, MediaJob


class SupportsRunQueue(Protocol):
    """The one downloader method this queue needs, so tests can supply a plain fake."""

    def run_queue(self, jobs: list[MediaJob]) -> list[dict]: ...


@dataclass
class ImmediateMediaStats:
    """Counters a status endpoint or a log line can report without guessing."""

    submitted: int = 0
    skipped_duplicate: int = 0
    dropped_capacity: int = 0
    completed: int = 0
    failed: int = 0
    failures: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        return {
            "submitted": self.submitted,
            "skipped_duplicate": self.skipped_duplicate,
            "dropped_capacity": self.dropped_capacity,
            "completed": self.completed,
            "failed": self.failed,
            "failures": dict(self.failures),
        }


class ImmediateMediaQueue:
    """A bounded, non-blocking hand-off from capture to downloader.

    ``workers`` threads consume jobs; ``capacity`` bounds how many can wait. Both are small on
    purpose: this is a pilot path on a research workstation, not a bulk ingest.
    """

    def __init__(
        self,
        store,
        *,
        downloader: SupportsRunQueue | None = None,
        workers: int = 1,
        capacity: int = 16,
        on_failure=None,
    ) -> None:
        self.store = store
        self.downloader: SupportsRunQueue = downloader or MediaDownloader(store)
        self.workers = max(1, int(workers))
        self.capacity = max(1, int(capacity))
        self.on_failure = on_failure
        self.stats = ImmediateMediaStats()

        self._queue: queue.Queue[MediaJob] = queue.Queue(maxsize=self.capacity)
        self._seen: set[str] = set()
        self._seen_lock = threading.Lock()
        self._stats_lock = threading.Lock()
        self._threads: list[threading.Thread] = []
        self._closed = False

    # -- producer side -------------------------------------------------------------------

    def submit(self, jobs: Iterable[MediaJob]) -> int:
        """Enqueue jobs without blocking. Returns how many were accepted."""
        accepted = 0
        for job in jobs:
            with self._seen_lock:
                if job.media_key in self._seen:
                    with self._stats_lock:
                        self.stats.skipped_duplicate += 1
                    continue
                self._seen.add(job.media_key)
            try:
                self._queue.put_nowait(job)
            except queue.Full:
                # Backpressure contract: drop, count, keep the browser moving. The cron runner
                # will pick the job up from the store on its next pass, and forgetting the key
                # here means a later capture of the same post may still try this path.
                with self._seen_lock:
                    self._seen.discard(job.media_key)
                with self._stats_lock:
                    self.stats.dropped_capacity += 1
                continue
            with self._stats_lock:
                self.stats.submitted += 1
            accepted += 1
            self._ensure_workers()
        return accepted

    def submit_record(self, record: dict) -> int:
        """Submit the media references of one captured record."""
        return self.submit(CaptureTimeMediaHandoff._jobs(record))

    # -- consumer side -------------------------------------------------------------------

    def _ensure_workers(self) -> None:
        while len(self._threads) < self.workers and not self._closed:
            thread = threading.Thread(target=self._work, name="immediate-media", daemon=True)
            thread.start()
            self._threads.append(thread)

    def _work(self) -> None:
        while True:
            try:
                job = self._queue.get(timeout=0.2)
            except queue.Empty:
                if self._closed:
                    return
                continue
            try:
                outcome = self.downloader.run_queue([job])
                result = outcome[0] if outcome else {}
                status = str(result.get("status", ""))
                if status == "completed":
                    with self._stats_lock:
                        self.stats.completed += 1
                elif status == "skipped":
                    # Already terminal in the store: the cron runner or an earlier capture won.
                    with self._stats_lock:
                        self.stats.skipped_duplicate += 1
                else:
                    reason = str(result.get("error", "")) or status
                    self._record_failure(job, reason or "download did not complete")
            except Exception as exc:  # noqa: BLE001 - a download error must not kill the worker
                self._record_failure(job, f"{type(exc).__name__}: {exc}")
            finally:
                self._queue.task_done()

    def _record_failure(self, job: MediaJob, reason: str) -> None:
        with self._stats_lock:
            self.stats.failed += 1
            self.stats.failures[job.media_key] = reason
        if self.on_failure is not None:
            self.on_failure(job, reason)

    # -- lifecycle -----------------------------------------------------------------------

    def close(self, timeout: float = 5.0) -> None:
        """Stop accepting work and wait briefly for in-flight downloads."""
        self._closed = True
        deadline = time.monotonic() + max(0.0, timeout)
        for thread in self._threads:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            thread.join(timeout=remaining)
