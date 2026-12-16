import json
import os
import socket
import threading
import time
from pathlib import Path

import openpyxl
from fastapi.testclient import TestClient

from app.api import create_app
from app.excel_exporter import ExcelLockedError
from app.models import AppSettings, ChannelMetadata, CookieCheckResult, ExportTemplate, VideoRecord
from app.runner import JobRunner
from app.server import find_available_port, main
from app.storage import load_channel_metadata, save_channel_metadata, save_settings
from app.ytdlp_service import ChannelProcessResult, YtDlpService


def _wait_until_idle(runner: JobRunner, timeout: float = 3.0) -> None:
    deadline = time.time() + timeout
    while runner.get_status().running and time.time() < deadline:
        time.sleep(0.02)


def test_open_path_rejects_outside_output_dir_and_handles_missing_or_valid(
    tmp_path: Path, monkeypatch
):
    out = tmp_path / "output"
    out.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")

    inside = out / "tiktok_shop"
    inside.mkdir()

    opened: list[str] = []
    monkeypatch.setattr(os, "startfile", lambda p: opened.append(p), raising=False)

    app = create_app(out, tmp_path / ".secrets", tmp_path / "dist")
    client = TestClient(app)

    resp_outside = client.post("/api/open-path", json={"path": str(outside)})
    assert resp_outside.status_code == 403

    resp_missing = client.post("/api/open-path", json={"path": str(out / "missing_dir")})
    assert resp_missing.status_code == 404

    resp_ok = client.post("/api/open-path", json={"path": str(inside)})
    assert resp_ok.status_code == 200
    assert resp_ok.json()["ok"] is True
    assert Path(resp_ok.json()["path"]).resolve() == inside.resolve()
    assert opened == [str(inside.resolve())]

    def fail_startfile(_path: str):
        raise OSError("No application associated")

    monkeypatch.setattr(os, "startfile", fail_startfile, raising=False)
    resp_err = client.post("/api/open-path", json={"path": str(inside)})
    assert resp_err.status_code == 400
    assert "Không thể mở đường dẫn" in resp_err.json()["detail"]


def test_channels_settings_cookies_and_export_excel_endpoints(tmp_path: Path):
    out = tmp_path / "output"
    cdir = out / "tiktok_shop"
    cdir.mkdir(parents=True)
    save_channel_metadata(
        cdir,
        ChannelMetadata(
            channel_key="tiktok_shop",
            platform="tiktok",
            channel_slug="shop",
            channel_name="Shop",
            channel_url="https://tiktok.com/@shop",
            updated_at="2026-12-15 21:00:00",
            videos={
                "v1": VideoRecord(
                    video_id="v1", platform="tiktok", view_count=10, status="metadata_only"
                )
            },
        ),
    )
    app = create_app(out, tmp_path / ".secrets", tmp_path / "dist")
    client = TestClient(app)

    assert client.get("/api/health").status_code == 200
    assert client.get("/api/channels").json()[0]["channel_key"] == "tiktok_shop"
    assert len(client.get("/api/channels/tiktok_shop").json()["videos"]) == 1
    assert client.get("/api/channels/unknown_channel").status_code == 404
    assert client.get("/api/channels/..%2Foutside").status_code in (400, 404)

    export_resp = client.post("/api/channels/tiktok_shop/export-excel")
    assert export_resp.status_code == 200
    assert export_resp.json()["ok"] is True
    assert (cdir / "tiktok_shop.xlsx").exists()

    put_resp = client.put(
        "/api/settings",
        json={"output_dir": str(out), "quality": "720p", "youtube_scope": "all"},
    )
    assert put_resp.status_code == 200
    assert client.get("/api/settings").json()["quality"] == "720p"

    up = client.post(
        "/api/cookies/upload",
        files={"file": ("cookies.txt", b"# Netscape HTTP Cookie File\n", "text/plain")},
    )
    assert up.status_code == 200 and "path" in up.json()


def test_export_excel_returns_423_when_locked_and_serves_frontend_dist(
    tmp_path: Path, monkeypatch
):
    out = tmp_path / "output"
    cdir = out / "tiktok_shop"
    cdir.mkdir(parents=True)
    save_channel_metadata(
        cdir,
        ChannelMetadata(
            channel_key="tiktok_shop",
            platform="tiktok",
            channel_slug="shop",
            channel_name="Shop",
            channel_url="https://tiktok.com/@shop",
            updated_at="2026-12-15 21:00:00",
        ),
    )
    dist = tmp_path / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text("<html><body>App OK</body></html>", encoding="utf-8")
    (assets / "main.js").write_text("console.log('ok');", encoding="utf-8")

    app = create_app(out, tmp_path / ".secrets", dist)
    client = TestClient(app)

    assert client.get("/").status_code == 200
    assert "App OK" in client.get("/").text
    assert client.get("/assets/main.js").status_code == 200
    assert "console.log('ok')" in client.get("/assets/main.js").text
    assert client.get("/api/does-not-exist").status_code == 404

    monkeypatch.setattr(
        "app.api.export_channel_excel",
        lambda *a, **kw: (_ for _ in ()).throw(ExcelLockedError("Đang mở Excel")),
    )
    locked = client.post("/api/channels/tiktok_shop/export-excel")
    assert locked.status_code == 423
    assert "Excel" in locked.json()["detail"]
    assert client.post("/api/channels/missing/export-excel").status_code == 404


def test_cookies_check_endpoint_supports_file_and_browser(tmp_path: Path, monkeypatch):
    out = tmp_path / "output"
    out.mkdir()
    cookies_file = tmp_path / "cookies.txt"
    cookies_file.write_text(
        "# Netscape HTTP Cookie File\n"
        ".tiktok.com\tTRUE\t/\tTRUE\t2147483647\tsessionid\tabc\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        "app.api.check_browser_cookies",
        lambda browser: CookieCheckResult(
            ok=True,
            message=f"Đã kiểm tra cookies từ {browser}.",
            domain_counts={"tiktok.com": 1, "instagram.com": 0, "facebook.com": 0, "youtube.com": 0},
        ),
    )

    app = create_app(out, tmp_path / ".secrets", tmp_path / "dist")
    client = TestClient(app)

    file_resp = client.post(
        "/api/cookies/check",
        json={"source": "file", "cookies_file": str(cookies_file)},
    )
    assert file_resp.status_code == 200
    assert file_resp.json()["ok"] is True
    assert file_resp.json()["domain_counts"]["tiktok.com"] == 1

    browser_resp = client.post(
        "/api/cookies/check",
        json={"source": "browser", "cookies_browser": "chrome"},
    )
    assert browser_resp.status_code == 200
    assert browser_resp.json()["ok"] is True

    missing_browser = client.post("/api/cookies/check", json={"source": "browser"})
    assert missing_browser.status_code == 200
    assert missing_browser.json()["ok"] is False


def test_jobs_batch_selective_cancel_status_and_output_dir_sync(tmp_path: Path):
    entered = threading.Event()
    release = threading.Event()

    class FakeService:
        def process_channel(self, url, output_dir, **kwargs):
            entered.set()
            assert release.wait(timeout=3)
            return ChannelProcessResult(
                channel_key="tiktok_shop",
                channel_dir=str(output_dir / "tiktok_shop"),
                processed=1,
                succeeded=1,
            )

        def download_selected(self, channel_dir, video_ids, **kwargs):
            return ChannelProcessResult(
                channel_key="tiktok_shop",
                channel_dir=str(channel_dir),
                processed=len(video_ids),
                succeeded=len(video_ids),
            )

    out1 = tmp_path / "out1"
    out2 = tmp_path / "out2"
    cdir2 = out2 / "tiktok_shop"
    cdir2.mkdir(parents=True)
    save_channel_metadata(
        cdir2,
        ChannelMetadata(
            channel_key="tiktok_shop",
            platform="tiktok",
            channel_slug="shop",
            channel_name="Shop 2",
            channel_url="https://tiktok.com/@shop",
            updated_at="2026-12-15 21:00:00",
            videos={
                "v1": VideoRecord(video_id="v1", platform="tiktok", status="metadata_only")
            },
        ),
    )

    runner = JobRunner(out1, service=FakeService())
    app = create_app(out1, tmp_path / ".secrets", tmp_path / "dist", runner=runner)
    client = TestClient(app)

    empty_resp = client.post("/api/jobs", json={"urls": ["   "]})
    assert empty_resp.status_code in (400, 422)

    assert client.post("/api/jobs/cancel").json() == {"cancelled": False}

    start_resp = client.post(
        "/api/jobs",
        json={"urls": ["https://tiktok.com/@shop"], "mode": "metadata"},
    )
    assert start_resp.status_code == 200
    job_id = start_resp.json()["job_id"]
    assert entered.wait(timeout=2)

    conflict_resp = client.post("/api/jobs", json={"urls": ["https://tiktok.com/@other"]})
    assert conflict_resp.status_code == 409

    settings_conflict = client.put("/api/settings", json={"output_dir": str(out2)})
    assert settings_conflict.status_code == 409

    status_running = client.get("/api/jobs/status").json()
    assert status_running["running"] is True
    assert status_running["job_id"] == job_id

    cancel_resp = client.post("/api/jobs/cancel")
    assert cancel_resp.status_code == 200
    assert cancel_resp.json() == {"cancelled": True}

    release.set()
    _wait_until_idle(runner)

    # Updating settings with a new output_dir keeps channels, open-path, and runner in sync.
    put_resp = client.put("/api/settings", json={"output_dir": str(out2)})
    assert put_resp.status_code == 200
    assert runner.output_dir == out2
    assert client.get("/api/channels").json()[0]["channel_name"] == "Shop 2"

    missing_sel = client.post(
        "/api/channels/nonexistent/download-selected",
        json={"video_ids": ["v1"]},
    )
    assert missing_sel.status_code == 404

    sel_resp = client.post(
        "/api/channels/tiktok_shop/download-selected",
        json={"video_ids": ["v1"], "quality": "720p"},
    )
    assert sel_resp.status_code == 200
    assert "job_id" in sel_resp.json()
    _wait_until_idle(runner)


def test_sse_events_streams_json_and_heartbeat(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("app.api._SSE_HEARTBEAT_SECONDS", 0.05)

    out = tmp_path / "output"
    out.mkdir()
    runner = JobRunner(out)
    app = create_app(out, tmp_path / ".secrets", tmp_path / "dist", runner=runner)

    lines: list[str] = []
    sent_live = False
    client = TestClient(app)
    with client.stream("GET", "/api/jobs/events") as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        for line in response.iter_lines():
            lines.append(line)
            if not sent_live and line.startswith("data: "):
                runner._broadcast({"type": "log", "level": "info", "message": "hello sse"})
                sent_live = True
            if ": ping" in lines and any("hello sse" in entry for entry in lines):
                break
            if len(lines) >= 20:
                break

    data_lines = [line for line in lines if line.startswith("data: ")]
    payloads = [json.loads(line.removeprefix("data: ")) for line in data_lines]
    assert payloads[0]["type"] == "status"
    assert any(p.get("type") == "log" and p.get("message") == "hello sse" for p in payloads)
    assert ": ping" in lines
    # Give async generator finally block a moment to clean up subscriber if needed.
    time.sleep(0.05)
    assert len(runner._subscribers) == 0


def test_find_available_port_skips_occupied_port_and_main_binds_localhost(monkeypatch):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as occupied:
        occupied.bind(("127.0.0.1", 0))
        busy_port = occupied.getsockname()[1]
        chosen_port = find_available_port("127.0.0.1", busy_port)
        assert chosen_port > busy_port

    captured: dict = {}

    class FakeTimer:
        def __init__(self, interval, function, args=None, kwargs=None):
            captured["timer_interval"] = interval
            captured["timer_fn"] = function
            self.daemon = False

        def start(self):
            captured["timer_started"] = True

        def cancel(self):
            captured["timer_cancelled"] = True

    monkeypatch.setattr("app.server.find_available_port", lambda host="127.0.0.1", start_port=8765: 8799)
    monkeypatch.setattr("app.server.threading.Timer", FakeTimer)
    monkeypatch.setattr(
        "app.server.uvicorn.run",
        lambda app, host, port: captured.update({"app": app, "host": host, "port": port}),
    )

    main()

    assert captured["host"] == "127.0.0.1"
    assert captured["port"] == 8799
    assert captured["timer_started"] is True
    assert captured["timer_cancelled"] is True

    import pytest

    with pytest.raises(ValueError):
        find_available_port("127.0.0.1", 0)
    with pytest.raises(ValueError):
        find_available_port("127.0.0.1", 65536)


def test_channel_export_template_endpoint_and_global_fallback_and_locked_excel(
    tmp_path: Path, monkeypatch
):
    out = tmp_path / "output"
    cdir = out / "tiktok_shop"
    (cdir / "videos").mkdir(parents=True)
    (cdir / "videos" / "20260315_v1_clip.mp4").write_bytes(b"mp4")

    # Legacy settings.json and metadata.json without export_template key must still load cleanly.
    (out / "settings.json").write_text(
        json.dumps({"output_dir": str(out), "quality": "1080p"}),
        encoding="utf-8",
    )
    (cdir / "metadata.json").write_text(
        json.dumps(
            {
                "channel_key": "tiktok_shop",
                "platform": "tiktok",
                "channel_slug": "shop",
                "channel_name": "Shop",
                "channel_url": "https://tiktok.com/@shop",
                "updated_at": "2026-12-15 21:00:00",
                "videos": {
                    "v1": {
                        "video_id": "v1",
                        "local_file": "20260315_v1_clip.mp4",
                        "title": "Clip ngắn",
                        "duration": 30,
                        "platform": "tiktok",
                        "status": "downloaded",
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    app = create_app(out, tmp_path / ".secrets", tmp_path / "dist")
    client = TestClient(app)

    assert client.get("/api/settings").json()["export_template"] == {
        "default_comment": "",
        "description_suffix": "",
        "extra_tags": "",
        "max_duration_seconds": None,
    }
    assert client.get("/api/channels/tiktok_shop").json()["export_template"] is None

    # Save global default template via PUT /api/settings
    global_tpl = {
        "default_comment": "Global comment",
        "description_suffix": "Global suffix",
        "extra_tags": "GlobalTag",
        "max_duration_seconds": 60,
    }
    put_settings = client.put(
        "/api/settings",
        json={"output_dir": str(out), "export_template": global_tpl},
    )
    assert put_settings.status_code == 200
    assert put_settings.json()["export_template"] == global_tpl

    # POST /export-excel uses global default_template when channel export_template is None
    exp_resp = client.post("/api/channels/tiktok_shop/export-excel")
    assert exp_resp.status_code == 200
    wb = openpyxl.load_workbook(cdir / "tiktok_shop.xlsx")
    ws = wb["Videos"]
    assert ws.cell(2, 3).value == "Global suffix"
    assert ws.cell(2, 4).value == "GlobalTag"
    assert ws.cell(2, 5).value == "Global comment"

    # PUT /export-template sets per-channel override and re-exports Excel
    channel_tpl = {
        "default_comment": "Channel comment",
        "description_suffix": "Channel suffix",
        "extra_tags": "ChannelTag",
        "max_duration_seconds": 20,
    }
    put_tpl = client.put(
        "/api/channels/tiktok_shop/export-template",
        json={"export_template": channel_tpl},
    )
    assert put_tpl.status_code == 200
    body = put_tpl.json()
    assert body["metadata"]["export_template"] == channel_tpl
    assert body["excel_path"] == str(cdir / "tiktok_shop.xlsx")
    assert body["excel_locked_message"] is None

    wb_override = openpyxl.load_workbook(cdir / "tiktok_shop.xlsx")
    assert wb_override["Videos"].max_row == 1  # duration 30 > 20 moved to Skipped
    assert wb_override["Skipped"].cell(2, 6).value == "Vượt thời lượng tối đa (30s > 20s)"

    # Locked Excel still persists metadata.json and returns HTTP 200 with excel_locked_message
    monkeypatch.setattr(
        "app.api.export_channel_excel",
        lambda *a, **kw: (_ for _ in ()).throw(ExcelLockedError("File locked by Excel")),
    )
    locked_tpl = {
        "default_comment": "Saved even when locked",
        "description_suffix": "",
        "extra_tags": "",
        "max_duration_seconds": 45,
    }
    locked_resp = client.put(
        "/api/channels/tiktok_shop/export-template",
        json={"export_template": locked_tpl},
    )
    assert locked_resp.status_code == 200
    locked_body = locked_resp.json()
    assert locked_body["metadata"]["export_template"] == locked_tpl
    assert locked_body["excel_path"] is None
    assert locked_body["excel_locked_message"]
    persisted = load_channel_metadata(cdir)
    assert persisted is not None
    assert persisted.export_template == ExportTemplate(**locked_tpl)

    # Clearing export_template back to null persists None (even when locked)
    clear_resp = client.put(
        "/api/channels/tiktok_shop/export-template",
        json={"export_template": None},
    )
    assert clear_resp.status_code == 200
    assert clear_resp.json()["metadata"]["export_template"] is None
    persisted_cleared = load_channel_metadata(cdir)
    assert persisted_cleared is not None
    assert persisted_cleared.export_template is None

    assert (
        client.put(
            "/api/channels/missing/export-template",
            json={"export_template": None},
        ).status_code
        == 404
    )
    assert (
        client.put(
            "/api/channels/tiktok_shop/export-template",
            json={"export_template": {"max_duration_seconds": 0}},
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/api/channels/tiktok_shop/export-template",
            json={"export_template": {"max_duration_seconds": 86401}},
        ).status_code
        == 422
    )


def test_concurrent_export_template_and_persist_and_export_preserve_both_updates(
    tmp_path: Path, monkeypatch
):
    out = tmp_path / "output"
    cdir = out / "tiktok_shop"
    (cdir / "videos").mkdir(parents=True)
    (cdir / "videos" / "20260315_v1_clip.mp4").write_bytes(b"mp4-1")
    (cdir / "videos" / "20260316_v2_clip.mp4").write_bytes(b"mp4-2")

    save_settings(out, AppSettings(output_dir=str(out)))
    save_channel_metadata(
        cdir,
        ChannelMetadata(
            channel_key="tiktok_shop",
            platform="tiktok",
            channel_slug="shop",
            channel_name="Shop",
            channel_url="https://tiktok.com/@shop",
            updated_at="2026-12-15 21:00:00",
            videos={
                "v1": VideoRecord(
                    video_id="v1",
                    local_file="20260315_v1_clip.mp4",
                    title="Clip 1",
                    upload_date="2026-03-15",
                    duration=20,
                    platform="tiktok",
                    status="downloaded",
                )
            },
        ),
    )

    persist_entered_export = threading.Event()
    original_service_export = YtDlpService._persist_and_export
    from app import excel_exporter as real_excel_exporter

    real_export_fn = real_excel_exporter.export_channel_excel
    first_export_done = False

    def slow_first_export(channel_dir: Path, metadata: ChannelMetadata, default_template=None):
        nonlocal first_export_done
        if not first_export_done and "v2" in metadata.videos:
            first_export_done = True
            persist_entered_export.set()
            time.sleep(0.1)
        return real_export_fn(channel_dir, metadata, default_template=default_template)

    monkeypatch.setattr("app.ytdlp_service.export_channel_excel", slow_first_export)
    monkeypatch.setattr("app.api.export_channel_excel", slow_first_export)

    app = create_app(out, tmp_path / ".secrets", tmp_path / "dist")
    client = TestClient(app)
    service = YtDlpService(settings_dir=out)

    new_video = VideoRecord(
        video_id="v2",
        local_file="20260316_v2_clip.mp4",
        title="Clip 2 mới quét",
        upload_date="2026-03-16",
        duration=25,
        platform="tiktok",
        status="downloaded",
    )
    updated_tpl = {
        "default_comment": "Comment đồng thời",
        "description_suffix": "Hậu tố đồng thời",
        "extra_tags": "RaceTag",
        "max_duration_seconds": 60,
    }

    errors: list[BaseException] = []
    put_results: list[dict] = []

    def run_persist():
        try:
            _, excel_err = original_service_export(
                service,
                cdir,
                platform="tiktok",
                channel_slug="shop",
                channel_name="Shop",
                channel_url="https://tiktok.com/@shop",
                incoming_records=[new_video],
            )
            assert excel_err is None
        except BaseException as exc:  # pragma: no cover - surfaced below
            errors.append(exc)

    def run_put_template():
        try:
            assert persist_entered_export.wait(timeout=3)
            resp = client.put(
                "/api/channels/tiktok_shop/export-template",
                json={"export_template": updated_tpl},
            )
            assert resp.status_code == 200
            put_results.append(resp.json())
        except BaseException as exc:  # pragma: no cover - surfaced below
            errors.append(exc)

    t1 = threading.Thread(target=run_persist)
    t2 = threading.Thread(target=run_put_template)
    t1.start()
    t2.start()
    t1.join(timeout=5)
    t2.join(timeout=5)

    assert not errors
    assert len(put_results) == 1
    assert put_results[0]["excel_locked_message"] is None

    persisted = load_channel_metadata(cdir)
    assert persisted is not None
    assert set(persisted.videos.keys()) == {"v1", "v2"}
    assert persisted.export_template == ExportTemplate(**updated_tpl)

    # Also verify concurrent POST /export-excel + PUT /export-template do not collide on temp files
    def run_post_export(idx: int):
        try:
            resp = client.post("/api/channels/tiktok_shop/export-excel")
            assert resp.status_code == 200
        except BaseException as exc:  # pragma: no cover
            errors.append(exc)

    workers = [threading.Thread(target=run_post_export, args=(i,)) for i in range(4)]
    for w in workers:
        w.start()
    for w in workers:
        w.join(timeout=5)

    assert not errors
    assert list(cdir.glob("*.tmp")) == []
    assert list(cdir.glob(".*.tmp")) == []

    wb = openpyxl.load_workbook(cdir / "tiktok_shop.xlsx")
    ws = wb["Videos"]
    assert ws.max_row == 3
    assert [ws.cell(r, 13).value for r in (2, 3)] == ["v1", "v2"]
    assert ws.cell(3, 3).value == "Hậu tố đồng thời"
    assert ws.cell(3, 4).value == "RaceTag"
    assert ws.cell(3, 5).value == "Comment đồng thời"
