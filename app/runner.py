"""Sequential background job runner with cooperative cancellation and SSE event broadcasting."""

from __future__ import annotations

import queue
import threading
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app.models import BatchJobRequest, JobStatus, SelectiveDownloadRequest
from app.naming import is_path_within_root
from app.ytdlp_service import ChannelProcessResult, YtDlpService, classify_ytdlp_error

_SUBSCRIBER_QUEUE_MAXSIZE = 1000


class JobAlreadyRunningError(RuntimeError):
    """Raised when attempting to start a job while another job is still running."""


class JobRunner:
    """Coordinate single-file/sequential background download jobs and SSE broadcasts."""

    def __init__(self, output_dir: Path, service: YtDlpService | None = None) -> None:
        self.output_dir = Path(output_dir)
        self.service = service or YtDlpService()
        self._lock = threading.Lock()
        self._status = JobStatus()
        self._cancel_event = threading.Event()
        self._subscribers: list[queue.Queue[dict[str, Any]]] = []
        self._worker: threading.Thread | None = None

    def subscribe_events(self) -> queue.Queue[dict[str, Any]]:
        """Register and return a bounded queue that receives SSE job events."""
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=_SUBSCRIBER_QUEUE_MAXSIZE)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe_events(self, q: queue.Queue[dict[str, Any]]) -> None:
        """Remove a previously registered subscriber queue."""
        with self._lock:
            try:
                self._subscribers.remove(q)
            except ValueError:
                pass

    def get_status(self) -> JobStatus:
        """Return a thread-safe snapshot of the current job status."""
        with self._lock:
            return self._status.model_copy(deep=True)

    def cancel_current_job(self) -> bool:
        """Request cooperative cancellation of the currently running job."""
        status_event: dict[str, Any] | None = None
        with self._lock:
            if not self._status.running:
                return False
            self._cancel_event.set()
            self._status = self._status.model_copy(update={"cancel_requested": True})
            status_event = {"type": "status", **self._status.model_dump()}

        self._broadcast(status_event)
        self._emit_log("warning", "Đang yêu cầu hủy tác vụ sau bước hiện tại...")
        return True

    def start_batch_job(self, req: BatchJobRequest) -> str:
        """Validate inputs and start a sequential background batch job."""
        cleaned_urls = [url.strip() for url in req.urls if url and url.strip()]
        run_output_dir = (
            Path(req.output_dir.strip())
            if req.output_dir and req.output_dir.strip()
            else self.output_dir
        )

        with self._lock:
            if self._status.running:
                raise JobAlreadyRunningError("Đang có một tác vụ khác đang chạy.")
            if not cleaned_urls:
                raise ValueError("Danh sách URL không được để trống.")

            job_id = uuid.uuid4().hex[:12]
            cancel_event = threading.Event()
            self._cancel_event = cancel_event
            self._status = JobStatus(
                job_id=job_id,
                running=True,
                cancel_requested=False,
                current_url=cleaned_urls[0],
                channel_index=0,
                channel_total=len(cleaned_urls),
                video_index=0,
                video_total=0,
                succeeded=0,
                skipped=0,
                failed=0,
            )
            worker = threading.Thread(
                target=self._run_batch_worker,
                args=(job_id, cleaned_urls, run_output_dir, req, cancel_event),
                daemon=True,
                name=f"batch-job-{job_id}",
            )
            self._worker = worker
            initial_status = {"type": "status", **self._status.model_dump()}

        self._broadcast(initial_status)
        try:
            worker.start()
        except Exception:
            self._finish_job(job_id)
            raise
        return job_id

    def start_selective_download(self, channel_key: str, req: SelectiveDownloadRequest) -> str:
        """Validate inputs and start a background download for selected video IDs."""
        clean_key = channel_key.strip()
        cleaned_ids = [vid.strip() for vid in req.video_ids if vid and vid.strip()]

        with self._lock:
            if self._status.running:
                raise JobAlreadyRunningError("Đang có một tác vụ khác đang chạy.")
            if not clean_key or Path(clean_key).name != clean_key:
                raise ValueError("channel_key không hợp lệ.")

            channel_dir = self.output_dir / clean_key
            if not is_path_within_root(channel_dir, self.output_dir) or (
                channel_dir.resolve() == self.output_dir.resolve()
            ):
                raise ValueError("channel_key nằm ngoài thư mục output.")
            if not cleaned_ids:
                raise ValueError("Danh sách video_ids không được để trống.")

            job_id = uuid.uuid4().hex[:12]
            cancel_event = threading.Event()
            self._cancel_event = cancel_event
            self._status = JobStatus(
                job_id=job_id,
                running=True,
                cancel_requested=False,
                current_url=clean_key,
                channel_index=1,
                channel_total=1,
                video_index=0,
                video_total=len(cleaned_ids),
                succeeded=0,
                skipped=0,
                failed=0,
            )
            worker = threading.Thread(
                target=self._run_selective_worker,
                args=(job_id, clean_key, channel_dir, cleaned_ids, req, cancel_event),
                daemon=True,
                name=f"selective-job-{job_id}",
            )
            self._worker = worker
            initial_status = {"type": "status", **self._status.model_dump()}

        self._broadcast(initial_status)
        try:
            worker.start()
        except Exception:
            self._finish_job(job_id)
            raise
        return job_id

    def _enqueue_subscriber(self, q: queue.Queue[dict[str, Any]], event: dict[str, Any]) -> None:
        try:
            q.put_nowait(event)
            return
        except queue.Full:
            pass

        if event.get("type") == "download_progress":
            return

        with q.mutex:
            evicted = False
            if q.maxsize > 0 and len(q.queue) >= q.maxsize:
                for idx, item in enumerate(q.queue):
                    if isinstance(item, dict) and item.get("type") == "download_progress":
                        del q.queue[idx]
                        evicted = True
                        break
                if not evicted and q.queue:
                    q.queue.popleft()
                    evicted = True
            q.queue.append(event)
            if not evicted:
                q.unfinished_tasks += 1
            q.not_empty.notify()

    def _broadcast(self, event: dict[str, Any]) -> None:
        with self._lock:
            subscribers = list(self._subscribers)
        for q in subscribers:
            self._enqueue_subscriber(q, event)

    def _emit_log(self, level: str, message: str, **extra: Any) -> None:
        payload: dict[str, Any] = {"type": "log", "level": level, "message": message}
        payload.update(extra)
        self._broadcast(payload)

    def _update_status(self, **updates: Any) -> JobStatus:
        with self._lock:
            self._status = self._status.model_copy(update=updates)
            snapshot = self._status.model_copy(deep=True)
        self._broadcast({"type": "status", **snapshot.model_dump()})
        return snapshot

    def _build_service_event_handler(self) -> Callable[[dict[str, Any]], None]:
        def _on_event(payload: dict[str, Any]) -> None:
            self._broadcast(payload)
            event_type = payload.get("type")
            if event_type in ("video_metadata", "video_start"):
                updates: dict[str, Any] = {}
                if isinstance(payload.get("index"), int):
                    updates["video_index"] = payload["index"]
                if isinstance(payload.get("total"), int):
                    updates["video_total"] = payload["total"]
                if updates:
                    self._update_status(**updates)
            elif event_type == "video_done" and payload.get("status") == "failed":
                err = payload.get("error_note") or "Lỗi xử lý video."
                self._emit_log(
                    "error",
                    f"Video {payload.get('video_id', '')}: {err}",
                    video_id=payload.get("video_id"),
                )

        return _on_event

    def _apply_channel_result(self, res: ChannelProcessResult) -> None:
        with self._lock:
            self._status = self._status.model_copy(
                update={
                    "succeeded": self._status.succeeded + res.succeeded,
                    "skipped": self._status.skipped + res.skipped,
                    "failed": self._status.failed + res.failed,
                }
            )
            snapshot = self._status.model_copy(deep=True)

        self._broadcast({"type": "status", **snapshot.model_dump()})

        if res.excel_error:
            self._broadcast(
                {
                    "type": "excel_locked",
                    "channel_key": res.channel_key,
                    "channel_dir": res.channel_dir,
                    "message": res.excel_error,
                }
            )
            self._emit_log("warning", res.excel_error, channel_key=res.channel_key)

    def _record_job_error(self, prefix: str, exc: Exception, **extra: Any) -> None:
        friendly = classify_ytdlp_error(exc)
        with self._lock:
            self._status = self._status.model_copy(update={"failed": self._status.failed + 1})
            snapshot = self._status.model_copy(deep=True)
        self._broadcast({"type": "status", **snapshot.model_dump()})
        self._emit_log("error", f"{prefix}: {friendly}", **extra)

    def _finish_job(self, job_id: str) -> None:
        with self._lock:
            self._status = self._status.model_copy(update={"running": False})
            final_status = self._status.model_copy(deep=True)
            self._worker = None

        status_dict = final_status.model_dump()
        self._broadcast({"type": "status", **status_dict})
        self._broadcast(
            {
                "type": "job_done",
                "job_id": job_id,
                "cancelled": final_status.cancel_requested,
                "status": status_dict,
            }
        )

    def _run_batch_worker(
        self,
        job_id: str,
        urls: list[str],
        run_output_dir: Path,
        req: BatchJobRequest,
        cancel_event: threading.Event,
    ) -> None:
        on_event = self._build_service_event_handler()
        total_urls = len(urls)
        try:
            for idx, url in enumerate(urls, start=1):
                if cancel_event.is_set():
                    self._emit_log("warning", "Tác vụ đã được hủy trước khi xử lý kênh kế tiếp.")
                    break

                self._update_status(
                    current_url=url,
                    channel_index=idx,
                    video_index=0,
                    video_total=0,
                )
                self._emit_log("info", f"Đang xử lý kênh ({idx}/{total_urls}): {url}", url=url)

                try:
                    res = self.service.process_channel(
                        url,
                        output_dir=run_output_dir,
                        mode=req.mode,
                        limit=req.limit,
                        date_from=req.date_from,
                        date_to=req.date_to,
                        youtube_scope=req.youtube_scope,
                        quality=req.quality,
                        sleep_min=req.sleep_min,
                        sleep_max=req.sleep_max,
                        cookie_source=req.cookie_source,
                        cookies_file=req.cookies_file,
                        cookies_browser=req.cookies_browser,
                        cancel_event=cancel_event,
                        on_event=on_event,
                    )
                except Exception as exc:
                    self._record_job_error(f"Lỗi kênh {url}", exc, url=url)
                    continue

                self._apply_channel_result(res)
                self._emit_log(
                    "info",
                    f"Hoàn tất kênh {res.channel_key}: {res.succeeded} thành công, "
                    f"{res.skipped} bỏ qua, {res.failed} lỗi.",
                    channel_key=res.channel_key,
                    url=url,
                )
                if res.cancelled or cancel_event.is_set():
                    self._emit_log("warning", "Tác vụ đã dừng do người dùng hủy.")
                    break
        finally:
            self._finish_job(job_id)

    def _run_selective_worker(
        self,
        job_id: str,
        channel_key: str,
        channel_dir: Path,
        video_ids: list[str],
        req: SelectiveDownloadRequest,
        cancel_event: threading.Event,
    ) -> None:
        on_event = self._build_service_event_handler()
        try:
            self._emit_log(
                "info",
                f"Bắt đầu tải {len(video_ids)} video đã chọn từ kênh {channel_key}.",
                channel_key=channel_key,
            )
            res = self.service.download_selected(
                channel_dir=channel_dir,
                video_ids=video_ids,
                quality=req.quality,
                sleep_min=req.sleep_min,
                sleep_max=req.sleep_max,
                cookie_source=req.cookie_source,
                cookies_file=req.cookies_file,
                cookies_browser=req.cookies_browser,
                cancel_event=cancel_event,
                on_event=on_event,
            )
            self._apply_channel_result(res)
            self._emit_log(
                "info",
                f"Hoàn tất tải chọn lọc {channel_key}: {res.succeeded} thành công, {res.failed} lỗi.",
                channel_key=channel_key,
            )
        except Exception as exc:
            self._record_job_error(f"Lỗi tải chọn lọc {channel_key}", exc, channel_key=channel_key)
        finally:
            self._finish_job(job_id)
