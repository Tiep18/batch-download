"""FastAPI REST and SSE server for Social Batch Downloader."""

from __future__ import annotations

import asyncio
import json
import os
import queue
import threading
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.cookies import check_browser_cookies, check_cookies_file, save_uploaded_cookies
from app.excel_exporter import ExcelLockedError, export_channel_excel
from app.models import (
    AppSettings,
    BatchJobRequest,
    BrowserName,
    ChannelMetadata,
    ChannelSummary,
    CookieCheckResult,
    ExportTemplate,
    JobStatus,
    SelectiveDownloadRequest,
)
from app.naming import is_path_within_root
from app.runner import JobAlreadyRunningError, JobRunner
from app.storage import (
    SETTINGS_FILENAME,
    channel_lock,
    list_channels,
    load_channel_metadata,
    load_settings,
    save_channel_metadata,
    save_settings,
)
from app.ytdlp_service import YtDlpService

_SSE_HEARTBEAT_SECONDS = 15.0
_SSE_POLL_INTERVAL_SECONDS = 0.05


class CookieCheckRequest(BaseModel):
    source: Literal["file", "browser"]
    cookies_file: str | None = None
    cookies_browser: BrowserName | None = None


class OpenPathRequest(BaseModel):
    path: str


class ChannelExportTemplateUpdate(BaseModel):
    export_template: ExportTemplate | None = None


def _resolve_channel_dir(output_dir: Path, channel_key: str) -> tuple[str, Path]:
    clean_key = channel_key.strip()
    if (
        not clean_key
        or clean_key in {".", ".."}
        or "/" in clean_key
        or "\\" in clean_key
        or Path(clean_key).name != clean_key
    ):
        raise HTTPException(status_code=400, detail="channel_key không hợp lệ.")

    candidate = output_dir / clean_key
    if not is_path_within_root(candidate, output_dir) or (
        candidate.resolve() == output_dir.resolve()
    ):
        raise HTTPException(status_code=400, detail="channel_key nằm ngoài thư mục output.")

    return clean_key, candidate


def _load_existing_channel(
    output_dir: Path, channel_key: str
) -> tuple[str, Path, ChannelMetadata]:
    clean_key, channel_dir = _resolve_channel_dir(output_dir, channel_key)
    meta = load_channel_metadata(channel_dir)
    if meta is None:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy kênh '{clean_key}'.")
    return clean_key, channel_dir, meta


def _format_sse_event(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _paths_equal(first: Path, second: Path) -> bool:
    try:
        return first.resolve() == second.resolve()
    except OSError:
        return str(first) == str(second)


def create_app(
    output_dir: Path,
    secrets_dir: Path,
    frontend_dist_dir: Path,
    runner: JobRunner | None = None,
) -> FastAPI:
    """Build the FastAPI application wired to local storage, cookies, Excel export, and JobRunner."""
    base_output_dir = Path(output_dir)
    secrets_root = Path(secrets_dir)
    dist_dir = Path(frontend_dist_dir)

    if (base_output_dir / SETTINGS_FILENAME).is_file():
        saved_settings = load_settings(base_output_dir)
        initial_dir = (
            Path(saved_settings.output_dir.strip())
            if saved_settings.output_dir.strip()
            else base_output_dir
        )
    else:
        initial_dir = base_output_dir

    state_lock = threading.Lock()
    state: dict[str, Path] = {"output_dir": initial_dir}
    job_runner = (
        runner
        if runner is not None
        else JobRunner(initial_dir, service=YtDlpService(settings_dir=base_output_dir))
    )
    if runner is not None:
        job_runner.output_dir = initial_dir
        service = getattr(job_runner, "service", None)
        if isinstance(service, YtDlpService) and service.settings_dir is None:
            service.settings_dir = base_output_dir

    def _get_active_output_dir() -> Path:
        with state_lock:
            return state["output_dir"]

    app = FastAPI(title="Social Batch Downloader")

    @app.get("/api/health")
    def health() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/api/settings", response_model=AppSettings)
    def get_settings() -> AppSettings:
        active_dir = _get_active_output_dir()
        if (base_output_dir / SETTINGS_FILENAME).is_file():
            loaded = load_settings(base_output_dir)
            if loaded.output_dir.strip():
                return loaded
            return loaded.model_copy(update={"output_dir": str(active_dir)})
        return AppSettings(output_dir=str(active_dir))

    @app.put("/api/settings", response_model=AppSettings)
    def update_settings(payload: AppSettings) -> AppSettings:
        with state_lock:
            current_dir = state["output_dir"]
            requested_str = payload.output_dir.strip() or str(current_dir)
            requested_dir = Path(requested_str)
            if not _paths_equal(requested_dir, current_dir) and job_runner.get_status().running:
                raise HTTPException(
                    status_code=409,
                    detail="Không thể thay đổi thư mục output khi tác vụ đang chạy.",
                )

            updated = payload.model_copy(update={"output_dir": requested_str})
            save_settings(base_output_dir, updated)
            state["output_dir"] = requested_dir
            job_runner.output_dir = requested_dir
            return updated

    @app.post("/api/cookies/check", response_model=CookieCheckResult)
    def check_cookies(payload: CookieCheckRequest) -> CookieCheckResult:
        if payload.source == "file":
            if not payload.cookies_file or not payload.cookies_file.strip():
                return CookieCheckResult(
                    ok=False,
                    message="Vui lòng chọn hoặc tải lên file cookies.txt.",
                )
            return check_cookies_file(Path(payload.cookies_file.strip()))

        if payload.cookies_browser is None:
            return CookieCheckResult(
                ok=False,
                message="Vui lòng chọn trình duyệt để kiểm tra cookies.",
            )
        return check_browser_cookies(payload.cookies_browser)

    @app.post("/api/cookies/upload")
    async def upload_cookies(file: UploadFile = File(...)) -> dict[str, str]:
        content = await file.read()
        try:
            saved_path = save_uploaded_cookies(
                content,
                secrets_root,
                filename=file.filename or "cookies.txt",
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"path": str(saved_path)}

    @app.post("/api/open-path")
    def open_path(payload: OpenPathRequest) -> dict[str, Any]:
        raw_path = payload.path.strip() if payload.path else ""
        if not raw_path:
            raise HTTPException(status_code=403, detail="Đường dẫn nằm ngoài thư mục output.")

        active_dir = _get_active_output_dir()
        target = Path(raw_path)
        if not is_path_within_root(target, active_dir):
            raise HTTPException(
                status_code=403,
                detail="Không được phép mở đường dẫn nằm ngoài thư mục output.",
            )

        resolved = target.resolve()
        if not resolved.exists():
            raise HTTPException(status_code=404, detail="Không tìm thấy đường dẫn yêu cầu.")

        if hasattr(os, "startfile"):
            try:
                os.startfile(str(resolved))
            except OSError as exc:
                raise HTTPException(
                    status_code=400,
                    detail=f"Không thể mở đường dẫn trên hệ thống: {exc}",
                ) from exc
        return {"ok": True, "path": str(resolved)}

    @app.post("/api/jobs")
    def start_job(payload: BatchJobRequest) -> dict[str, str]:
        try:
            job_id = job_runner.start_batch_job(payload)
        except JobAlreadyRunningError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"job_id": job_id}

    @app.post("/api/jobs/cancel")
    def cancel_job() -> dict[str, bool]:
        return {"cancelled": job_runner.cancel_current_job()}

    @app.get("/api/jobs/status", response_model=JobStatus)
    def job_status() -> JobStatus:
        return job_runner.get_status()

    @app.get("/api/jobs/events")
    async def job_events(request: Request) -> StreamingResponse:
        async def event_stream() -> AsyncIterator[str]:
            subscriber = job_runner.subscribe_events()
            try:
                initial_status = {"type": "status", **job_runner.get_status().model_dump()}
                yield _format_sse_event(initial_status)
                last_heartbeat = time.monotonic()

                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        event = subscriber.get_nowait()
                        yield _format_sse_event(event)
                        last_heartbeat = time.monotonic()
                    except queue.Empty:
                        now = time.monotonic()
                        if now - last_heartbeat >= _SSE_HEARTBEAT_SECONDS:
                            yield ": ping\n\n"
                            last_heartbeat = now
                        await asyncio.sleep(_SSE_POLL_INTERVAL_SECONDS)
            except asyncio.CancelledError:
                pass
            finally:
                job_runner.unsubscribe_events(subscriber)

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/channels", response_model=list[ChannelSummary])
    def get_channels() -> list[ChannelSummary]:
        return list_channels(_get_active_output_dir())

    @app.get("/api/channels/{channel_key}", response_model=ChannelMetadata)
    def get_channel(channel_key: str) -> ChannelMetadata:
        _, _, meta = _load_existing_channel(_get_active_output_dir(), channel_key)
        return meta

    @app.post("/api/channels/{channel_key}/download-selected")
    def download_selected(channel_key: str, payload: SelectiveDownloadRequest) -> dict[str, str]:
        clean_key, _, _ = _load_existing_channel(_get_active_output_dir(), channel_key)
        try:
            job_id = job_runner.start_selective_download(clean_key, payload)
        except JobAlreadyRunningError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"job_id": job_id}

    @app.post("/api/channels/{channel_key}/export-excel")
    def export_excel(channel_key: str) -> dict[str, Any]:
        clean_key, channel_dir = _resolve_channel_dir(_get_active_output_dir(), channel_key)
        with channel_lock(channel_dir):
            meta = load_channel_metadata(channel_dir)
            if meta is None:
                raise HTTPException(status_code=404, detail=f"Không tìm thấy kênh '{clean_key}'.")
            default_template = load_settings(base_output_dir).export_template
            try:
                xlsx_path = export_channel_excel(
                    channel_dir,
                    meta,
                    default_template=default_template,
                )
            except ExcelLockedError as exc:
                raise HTTPException(
                    status_code=423,
                    detail=(
                        "Không thể ghi file Excel vì file đang được mở trong Excel. "
                        f"Vui lòng đóng file rồi thử lại. ({exc})"
                    ),
                ) from exc
        return {"ok": True, "path": str(xlsx_path)}

    @app.put("/api/channels/{channel_key}/export-template")
    def update_channel_export_template(
        channel_key: str,
        payload: ChannelExportTemplateUpdate,
    ) -> dict[str, Any]:
        clean_key, channel_dir = _resolve_channel_dir(_get_active_output_dir(), channel_key)
        with channel_lock(channel_dir):
            meta = load_channel_metadata(channel_dir)
            if meta is None:
                raise HTTPException(status_code=404, detail=f"Không tìm thấy kênh '{clean_key}'.")
            updated_meta = meta.model_copy(update={"export_template": payload.export_template})
            save_channel_metadata(channel_dir, updated_meta)
            default_template = load_settings(base_output_dir).export_template
            try:
                xlsx_path = export_channel_excel(
                    channel_dir,
                    updated_meta,
                    default_template=default_template,
                )
                return {
                    "metadata": updated_meta,
                    "excel_path": str(xlsx_path),
                    "excel_locked_message": None,
                }
            except ExcelLockedError as exc:
                return {
                    "metadata": updated_meta,
                    "excel_path": None,
                    "excel_locked_message": (
                        "Không thể ghi file Excel vì file đang được mở trong Excel. "
                        f"Cấu hình mẫu xuất Excel của kênh đã được lưu; vui lòng đóng file rồi bấm Xuất lại Excel. ({exc})"
                    ),
                }

    assets_dir = dist_dir / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    index_file = dist_dir / "index.html"
    if index_file.is_file():

        @app.get("/", include_in_schema=False)
        def serve_index() -> FileResponse:
            return FileResponse(index_file)

    return app
