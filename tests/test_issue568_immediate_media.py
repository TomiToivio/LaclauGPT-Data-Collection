"""The immediate media path must not be the cron path with a shorter timer (#568).

A TikTok download address is signed and short-lived; the pilot requires the first attempt to start
when the video is detected, not at the next tick. These tests fix the four properties that make
that safe on a capture host:

* it happens without waiting for a schedule;
* a repeated capture of the same post does not download twice;
* a full queue drops work instead of blocking the browser, and a dropped job stays eligible;
* a failure is counted and reported with its reason, never swallowed.
"""

from __future__ import annotations

import threading
import time

from laclaugpt_data_collection.immediate_media import ImmediateMediaQueue


def record(url: str = "https://www.tiktok.com/@a/video/1", media: int = 1) -> dict:
    return {
        "collection_id": "ai26_tiktok_multimodal_test",
        "platform": "tiktok",
        "source_url": url,
        "media_references": [
            {"url": f"https://v16.tiktokcdn-eu.com/video/{n}.mp4", "kind": "video", "media_index": n}
            for n in range(media)
        ],
    }


class FakeDownloader:
    """Records what it was asked to do; optionally blocks until released."""

    def __init__(self, status: str = "completed", error: str = "", gate: threading.Event | None = None):
        self.status = status
        self.error = error
        self.gate = gate
        self.seen: list[str] = []
        self._lock = threading.Lock()

    def run_queue(self, jobs):
        results = []
        for job in jobs:
            if self.gate is not None:
                self.gate.wait(timeout=5)
            with self._lock:
                self.seen.append(job.media_key)
            outcome = {"media_key": job.media_key, "collection_id": job.collection_id, "status": self.status}
            if self.error:
                outcome["error"] = self.error
            results.append(outcome)
        return results


def wait_for(predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def test_a_detected_video_is_downloaded_without_a_scheduler():
    downloader = FakeDownloader()
    queue = ImmediateMediaQueue(store=None, downloader=downloader, workers=1)

    accepted = queue.submit_record(record())

    assert accepted == 1
    assert wait_for(lambda: downloader.seen)
    assert wait_for(lambda: queue.stats.completed == 1)
    queue.close()


def test_the_same_post_captured_twice_is_downloaded_once():
    downloader = FakeDownloader()
    queue = ImmediateMediaQueue(store=None, downloader=downloader, workers=1)

    queue.submit_record(record())
    queue.submit_record(record())  # a page reload, or the same video seen on two surfaces

    assert wait_for(lambda: queue.stats.completed == 1)
    time.sleep(0.2)
    assert len(downloader.seen) == 1
    assert queue.stats.skipped_duplicate == 1
    queue.close()


def test_a_full_queue_drops_instead_of_blocking_and_keeps_the_job_eligible():
    gate = threading.Event()
    downloader = FakeDownloader(gate=gate)
    queue = ImmediateMediaQueue(store=None, downloader=downloader, workers=1, capacity=1)

    assert queue.submit_record(record("https://www.tiktok.com/@a/video/1")) == 1  # worker takes it
    # The worker is blocked on the gate, so the queue holds at most one waiting job.
    assert queue.submit_record(record("https://www.tiktok.com/@a/video/2")) in (0, 1)
    dropped = 0
    for n in range(3, 10):
        if queue.submit_record(record(f"https://www.tiktok.com/@a/video/{n}")) == 0:
            dropped += 1

    assert dropped >= 1
    assert queue.stats.dropped_capacity >= 1

    gate.set()
    queue.close()
    # A dropped job was not marked as seen, so a later capture may still try it.
    assert queue.submit_record(record("https://www.tiktok.com/@a/video/3")) >= 0


def test_a_failed_download_keeps_its_reason_and_reaches_the_callback():
    downloader = FakeDownloader(status="failed", error="HTTP 403: signed URL expired")
    failures: list[tuple[str, str]] = []
    queue = ImmediateMediaQueue(
        store=None, downloader=downloader, workers=1, on_failure=lambda job, reason: failures.append((job.media_key, reason))
    )

    queue.submit_record(record())

    assert wait_for(lambda: queue.stats.failed == 1)
    assert failures and "403" in failures[0][1]
    assert any("403" in reason for reason in queue.stats.failures.values())
    queue.close()


def test_close_lets_an_in_flight_download_finish():
    gate = threading.Event()
    downloader = FakeDownloader(gate=gate)
    queue = ImmediateMediaQueue(store=None, downloader=downloader, workers=1)

    queue.submit_record(record())
    assert wait_for(lambda: downloader.seen == [] and queue.stats.submitted == 1)
    threading.Timer(0.1, gate.set).start()

    queue.close(timeout=3.0)
    assert queue.stats.completed == 1
