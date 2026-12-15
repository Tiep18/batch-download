import queue
import threading
import time
from pathlib import Path

import pytest

from app.models import BatchJobRequest, SelectiveDownloadRequest
from app.runner import JobAlreadyRunningError, JobRunner
from app.ytdlp_service import ChannelProcessResult


def _wait_until_idle(runner: JobRunner, timeout: float = 3.0) -> None:
    deadline = time.time() + timeout
    while runner.get_status().running and time.time() < deadline:
        time.sleep(0.02)


def _drain_queue(q: queue.Queue) -> list[dict]:
    events: list[dict] = []
    while not q.empty():
        events.append(q.get_nowait())
    return events


def test_runner_executes_urls_sequentially_and_isolates_channel_error(tmp_path: Path):
    calls: list[str] = []

    class FakeService:
        def process_channel(self, url, **kwargs):
            calls.append(url)
            if "fail" in url:
                raise RuntimeError("Channel private")
            return ChannelProcessResult(
                channel_key="k1",
                channel_dir=str(tmp_path / "k1"),
                processed=2,
                succeeded=2,
                skipped=0,
                failed=0,
                cancelled=False,
            )

    runner = JobRunner(tmp_path, service=FakeService())
    q = runner.subscribe_events()
    job_id = runner.start_batch_job(
        BatchJobRequest(urls=["https://tiktok.com/@fail", "https://tiktok.com/@ok"])
    )
    assert isinstance(job_id, str) and len(job_id) > 0

    _wait_until_idle(runner)
    assert calls == ["https://tiktok.com/@fail", "https://tiktok.com/@ok"]

    status = runner.get_status()
    assert status.running is False
    assert status.job_id == job_id
    assert status.channel_index == 2
    assert status.channel_total == 2
    assert status.succeeded == 2
    assert status.failed >= 1

    events = _drain_queue(q)
    assert any(e["type"] == "log" and e.get("level") == "error" for e in events)
    assert any(e["type"] == "job_done" and e.get("job_id") == job_id for e in events)


def test_runner_rejects_concurrent_job_and_supports_cancel(tmp_path: Path):
    entered = threading.Event()

    class SlowService:
        def process_channel(self, url, cancel_event=None, **kwargs):
            entered.set()
            while not cancel_event.is_set():
                time.sleep(0.01)
            return ChannelProcessResult(
                channel_key="k1",
                channel_dir=str(tmp_path / "k1"),
                processed=1,
                succeeded=1,
                skipped=0,
                failed=0,
                cancelled=True,
            )

    runner = JobRunner(tmp_path, service=SlowService())
    assert runner.cancel_current_job() is False

    runner.start_batch_job(BatchJobRequest(urls=["https://tiktok.com/@a", "https://tiktok.com/@b"]))
    assert entered.wait(timeout=2)

    with pytest.raises(JobAlreadyRunningError):
        runner.start_batch_job(BatchJobRequest(urls=["https://tiktok.com/@c"]))

    with pytest.raises(JobAlreadyRunningError):
        runner.start_selective_download("k1", SelectiveDownloadRequest(video_ids=["v1"]))

    assert runner.cancel_current_job() is True
    _wait_until_idle(runner)

    status = runner.get_status()
    assert status.running is False
    assert status.cancel_requested is True
    assert status.channel_index == 1


def test_runner_validates_urls_and_uses_request_output_dir(tmp_path: Path):
    recorded_output_dirs: list[Path] = []

    class FakeService:
        def process_channel(self, url, output_dir, **kwargs):
            recorded_output_dirs.append(output_dir)
            return ChannelProcessResult(
                channel_key="yt_demo",
                channel_dir=str(output_dir / "yt_demo"),
                processed=1,
                succeeded=1,
            )

    default_out = tmp_path / "default_out"
    custom_out = tmp_path / "custom_out"
    runner = JobRunner(default_out, service=FakeService())

    with pytest.raises(ValueError):
        runner.start_batch_job(BatchJobRequest(urls=["   ", ""]))

    runner.start_batch_job(
        BatchJobRequest(urls=["  https://youtube.com/@demo  "], output_dir=str(custom_out))
    )
    _wait_until_idle(runner)
    assert recorded_output_dirs == [custom_out]


def test_runner_forwards_events_updates_video_counts_emits_excel_locked_and_ignores_full_queue(
    tmp_path: Path,
):
    mid_check = threading.Event()
    proceed = threading.Event()

    class EventService:
        def process_channel(self, url, on_event=None, **kwargs):
            on_event({"type": "video_metadata", "video_id": "v1", "title": "First", "index": 1, "total": 2})
            on_event({"type": "video_start", "video_id": "v1", "title": "First", "index": 1, "total": 2})
            mid_check.set()
            assert proceed.wait(timeout=2)
            on_event({"type": "download_progress", "video_id": "v1", "status": "downloading", "downloaded_bytes": 50})
            on_event({"type": "video_done", "video_id": "v1", "status": "downloaded"})
            return ChannelProcessResult(
                channel_key="tiktok_demo",
                channel_dir=str(tmp_path / "tiktok_demo"),
                processed=1,
                succeeded=1,
                skipped=0,
                failed=0,
                cancelled=False,
                excel_error="File Excel đang bị khóa bởi Excel.",
            )

    runner = JobRunner(tmp_path, service=EventService())
    q_normal = runner.subscribe_events()
    q_tiny = runner.subscribe_events()
    # Replace q_tiny capacity behavior by filling a size-1 queue directly via unsubscribe/subscribe check:
    # Fill q_tiny to capacity so put_nowait hits queue.Full without blocking the runner.
    while not q_tiny.full():
        q_tiny.put_nowait({"type": "filler"})

    runner.start_batch_job(BatchJobRequest(urls=["https://tiktok.com/@demo"]))
    assert mid_check.wait(timeout=2)
    mid_status = runner.get_status()
    assert mid_status.video_index == 1
    assert mid_status.video_total == 2
    proceed.set()

    _wait_until_idle(runner)
    events = _drain_queue(q_normal)
    assert any(e["type"] == "video_start" and e["video_id"] == "v1" for e in events)
    assert any(e["type"] == "download_progress" and e["video_id"] == "v1" for e in events)
    assert any(e["type"] == "excel_locked" and e["channel_key"] == "tiktok_demo" for e in events)
    assert any(e["type"] == "status" and e.get("running") is False for e in events)
    assert any(e["type"] == "job_done" for e in events)

    runner.unsubscribe_events(q_normal)
    runner.unsubscribe_events(q_tiny)


def test_runner_selective_download_success_and_excel_locked(tmp_path: Path):
    captured: dict = {}

    class SelectiveService:
        def download_selected(self, channel_dir, video_ids, quality="1080p", on_event=None, **kwargs):
            captured["channel_dir"] = channel_dir
            captured["video_ids"] = video_ids
            captured["quality"] = quality
            on_event({"type": "video_start", "video_id": "v2", "title": "Two", "index": 1, "total": 2})
            on_event({"type": "video_done", "video_id": "v2", "status": "downloaded"})
            return ChannelProcessResult(
                channel_key="tiktok_demo",
                channel_dir=str(channel_dir),
                processed=2,
                succeeded=1,
                skipped=0,
                failed=1,
                cancelled=False,
                excel_error="Không thể ghi Excel vì file đang được mở.",
            )

    runner = JobRunner(tmp_path, service=SelectiveService())
    q = runner.subscribe_events()
    job_id = runner.start_selective_download(
        "tiktok_demo",
        SelectiveDownloadRequest(video_ids=["v2", "v3"], quality="720p"),
    )
    _wait_until_idle(runner)

    assert captured["channel_dir"] == tmp_path / "tiktok_demo"
    assert captured["video_ids"] == ["v2", "v3"]
    assert captured["quality"] == "720p"

    status = runner.get_status()
    assert status.running is False
    assert status.job_id == job_id
    assert status.succeeded == 1
    assert status.failed == 1
    assert status.video_index == 1
    assert status.video_total == 2

    events = _drain_queue(q)
    assert any(e["type"] == "excel_locked" and e["channel_key"] == "tiktok_demo" for e in events)
    assert any(e["type"] == "job_done" and e.get("job_id") == job_id for e in events)


def test_runner_selective_download_validates_inputs_and_isolates_errors(tmp_path: Path):
    class FailingSelectiveService:
        def download_selected(self, **kwargs):
            raise FileNotFoundError("Channel metadata not found")

    runner = JobRunner(tmp_path, service=FailingSelectiveService())

    with pytest.raises(ValueError):
        runner.start_selective_download("../escape", SelectiveDownloadRequest(video_ids=["v1"]))

    with pytest.raises(ValueError):
        runner.start_selective_download("tiktok_demo", SelectiveDownloadRequest(video_ids=["  "]))

    q = runner.subscribe_events()
    runner.start_selective_download("tiktok_demo", SelectiveDownloadRequest(video_ids=["v1"]))
    _wait_until_idle(runner)

    status = runner.get_status()
    assert status.running is False
    assert status.failed == 1

    events = _drain_queue(q)
    assert any(e["type"] == "log" and e.get("level") == "error" for e in events)
    assert any(e["type"] == "job_done" for e in events)


def test_runner_delivers_lifecycle_events_when_download_progress_fills_queue(tmp_path: Path):
    class ProgressFloodService:
        def process_channel(self, url, on_event=None, **kwargs):
            # Emit enough download_progress events to completely fill the bounded queue.
            for idx in range(1200):
                on_event(
                    {
                        "type": "download_progress",
                        "video_id": "v1",
                        "status": "downloading",
                        "downloaded_bytes": idx,
                    }
                )
            return ChannelProcessResult(
                channel_key="tiktok_flood",
                channel_dir=str(tmp_path / "tiktok_flood"),
                processed=1,
                succeeded=1,
            )

    runner = JobRunner(tmp_path, service=ProgressFloodService())
    q = runner.subscribe_events()
    job_id = runner.start_batch_job(BatchJobRequest(urls=["https://tiktok.com/@flood"]))
    _wait_until_idle(runner)

    events = _drain_queue(q)
    assert any(e["type"] == "status" and e.get("running") is True for e in events)
    assert any(e["type"] == "status" and e.get("running") is False for e in events)
    assert any(e["type"] == "job_done" and e.get("job_id") == job_id for e in events)
    assert any(e["type"] == "log" and "Hoàn tất kênh" in e.get("message", "") for e in events)
    runner.unsubscribe_events(q)
