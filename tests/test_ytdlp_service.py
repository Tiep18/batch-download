from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import openpyxl

from app.models import AppSettings, ChannelMetadata, ExportTemplate, VideoRecord
from app.storage import (
    append_archive_id,
    load_channel_metadata,
    read_archive_ids,
    save_channel_metadata,
    save_settings,
)
from app.ytdlp_service import (
    ChannelProcessResult,
    YtDlpService,
    build_format_selector,
    classify_ytdlp_error,
    resolve_youtube_url,
)


class FakeYdl:
    """Minimal mock of yt_dlp.YoutubeDL supporting context manager, extract_info, and download."""

    def __init__(
        self,
        opts: dict[str, Any],
        *,
        info_map: dict[str, Any] | None = None,
        extract_calls: list[str] | None = None,
        download_calls: list[tuple[str, dict[str, Any]]] | None = None,
        download_errors: dict[str, Exception] | None = None,
        extract_errors: dict[str, Exception] | None = None,
        cancel_after_download: tuple[threading.Event, int] | None = None,
    ) -> None:
        self.opts = opts
        self._info_map = info_map or {}
        self._extract_calls = extract_calls if extract_calls is not None else []
        self._download_calls = download_calls if download_calls is not None else []
        self._download_errors = download_errors or {}
        self._extract_errors = extract_errors or {}
        self._cancel_after_download = cancel_after_download

    def __enter__(self) -> FakeYdl:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False

    def extract_info(self, url: str, download: bool = False) -> Any:
        self._extract_calls.append(url)
        if url in self._extract_errors:
            raise self._extract_errors[url]
        if url not in self._info_map:
            raise KeyError(f"Unexpected extract_info url: {url}")
        return self._info_map[url]

    def download(self, urls: list[str]) -> int:
        for url in urls:
            self._download_calls.append((url, dict(self.opts)))
            if url in self._download_errors:
                raise self._download_errors[url]

            outtmpl = str(self.opts["outtmpl"])
            target = Path(outtmpl.replace("%(ext)s", "mp4"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"fake-mp4-data")

            for hook in self.opts.get("progress_hooks", []):
                hook(
                    {
                        "status": "finished",
                        "filename": str(target),
                        "downloaded_bytes": 13,
                        "total_bytes": 13,
                    }
                )

            if self._cancel_after_download is not None:
                event, threshold = self._cancel_after_download
                if len(self._download_calls) >= threshold:
                    event.set()
        return 0


def test_resolve_youtube_url_honors_scope_and_explicit_tabs():
    assert resolve_youtube_url("https://www.youtube.com/@shop", "shorts") == "https://www.youtube.com/@shop/shorts"
    assert resolve_youtube_url("https://www.youtube.com/@shop/", "shorts") == "https://www.youtube.com/@shop/shorts"
    assert resolve_youtube_url("https://www.youtube.com/@shop", "all") == "https://www.youtube.com/@shop"
    assert resolve_youtube_url("https://www.youtube.com/@shop/videos", "shorts") == "https://www.youtube.com/@shop/videos"
    assert resolve_youtube_url("https://www.youtube.com/@shop/shorts", "shorts") == "https://www.youtube.com/@shop/shorts"
    assert resolve_youtube_url("https://www.youtube.com/channel/UC123456", "shorts") == "https://www.youtube.com/channel/UC123456/shorts"
    assert resolve_youtube_url("https://www.youtube.com/c/MyShop", "shorts") == "https://www.youtube.com/c/MyShop/shorts"
    assert resolve_youtube_url("https://www.youtube.com/user/Legacy", "shorts") == "https://www.youtube.com/user/Legacy/shorts"
    assert resolve_youtube_url("https://www.youtube.com/channel/UC123456/streams", "shorts") == "https://www.youtube.com/channel/UC123456/streams"
    assert resolve_youtube_url("https://www.youtube.com/playlists", "shorts") == "https://www.youtube.com/playlists"
    assert resolve_youtube_url("https://www.youtube.com/watch?v=abc123", "shorts") == "https://www.youtube.com/watch?v=abc123"
    assert resolve_youtube_url("https://www.tiktok.com/@shop", "shorts") == "https://www.tiktok.com/@shop"


def test_build_format_selector_and_classify_ytdlp_error():
    assert "height<=1080" in build_format_selector("1080p")
    assert "height<=720" in build_format_selector("720p")
    assert "height<=480" in build_format_selector("480p")
    assert build_format_selector("best") == "bestvideo+bestaudio/best"

    dpapi_msg = classify_ytdlp_error(RuntimeError("Failed to decrypt with DPAPI / App-Bound Encryption"))
    assert "DPAPI" in dpapi_msg or "cookies" in dpapi_msg.lower()

    login_msg = classify_ytdlp_error(RuntimeError("Sign in to confirm you're not a bot. Use --cookies"))
    assert "đăng nhập" in login_msg.lower() or "cookies" in login_msg.lower()

    rate_msg = classify_ytdlp_error(RuntimeError("HTTP Error 429: Too Many Requests"))
    assert "429" in rate_msg

    priv_msg = classify_ytdlp_error(RuntimeError("Video unavailable. This video is private"))
    assert "riêng tư" in priv_msg.lower() or "khả dụng" in priv_msg.lower()


def test_limit_counts_archived_videos_and_updates_metrics_without_backfill(tmp_path: Path):
    channel_url = "https://www.tiktok.com/@shop_a"
    channel_dir = tmp_path / "tiktok_shop_a"
    videos_dir = channel_dir / "videos"
    videos_dir.mkdir(parents=True)

    # Pre-existing downloaded files & archive for v4 and v3
    (videos_dir / "20260314_v4_Video_4.mp4").write_bytes(b"v4")
    (videos_dir / "20260313_v3_Video_3.mp4").write_bytes(b"v3")
    archive_path = channel_dir / "archive.txt"
    append_archive_id(archive_path, "tiktok", "v4")
    append_archive_id(archive_path, "tiktok", "v3")

    save_channel_metadata(
        channel_dir,
        ChannelMetadata(
            channel_key="tiktok_shop_a",
            platform="tiktok",
            channel_slug="shop_a",
            channel_name="Shop A",
            channel_url=channel_url,
            updated_at="2026-03-14 10:00:00",
            videos={
                "v4": VideoRecord(
                    video_id="v4",
                    local_file="20260314_v4_Video_4.mp4",
                    title="Video 4",
                    upload_date="2026-03-14",
                    view_count=100,
                    platform="tiktok",
                    channel_name="Shop A",
                    webpage_url="https://www.tiktok.com/@shop_a/video/v4",
                    status="downloaded",
                ),
                "v3": VideoRecord(
                    video_id="v3",
                    local_file="20260313_v3_Video_3.mp4",
                    title="Video 3",
                    upload_date="2026-03-13",
                    view_count=200,
                    platform="tiktok",
                    channel_name="Shop A",
                    webpage_url="https://www.tiktok.com/@shop_a/video/v3",
                    status="downloaded",
                ),
            },
        ),
    )

    info_map = {
        channel_url: {
            "_type": "playlist",
            "extractor_key": "TikTokUser",
            "uploader_id": "shop_a",
            "channel": "Shop A",
            "entries": [
                {
                    "id": "v4",
                    "title": "Video 4",
                    "description": "#sale",
                    "upload_date": "20260314",
                    "view_count": 999,
                    "like_count": 50,
                    "webpage_url": "https://www.tiktok.com/@shop_a/video/v4",
                },
                {
                    "id": "v3",
                    "title": "Video 3",
                    "description": "#new",
                    "upload_date": "20260313",
                    "view_count": 888,
                    "like_count": 40,
                    "webpage_url": "https://www.tiktok.com/@shop_a/video/v3",
                },
                {
                    "id": "v2",
                    "title": "Video 2",
                    "description": "should not be touched",
                    "upload_date": "20260312",
                    "view_count": 777,
                    "webpage_url": "https://www.tiktok.com/@shop_a/video/v2",
                },
                {
                    "id": "v1",
                    "title": "Video 1",
                    "description": "should not be touched",
                    "upload_date": "20260311",
                    "view_count": 666,
                    "webpage_url": "https://www.tiktok.com/@shop_a/video/v1",
                },
            ],
        }
    }

    download_calls: list[tuple[str, dict[str, Any]]] = []
    service = YtDlpService(
        ydl_factory=lambda opts: FakeYdl(opts, info_map=info_map, download_calls=download_calls)
    )

    result = service.process_channel(channel_url, tmp_path, mode="download", limit=2)

    assert isinstance(result, ChannelProcessResult)
    assert result.processed == 2
    assert result.skipped == 2
    assert result.succeeded == 0
    assert result.failed == 0
    assert download_calls == []

    meta = load_channel_metadata(channel_dir)
    assert meta is not None
    assert set(meta.videos.keys()) == {"v4", "v3"}
    assert meta.videos["v4"].view_count == 999
    assert meta.videos["v3"].view_count == 888
    assert meta.videos["v4"].status == "downloaded"

    wb = openpyxl.load_workbook(channel_dir / "tiktok_shop_a.xlsx")
    ws = wb["Videos"]
    assert ws.max_row == 3
    assert ws.cell(2, 13).value == "v3"
    assert ws.cell(2, 9).value == 888
    assert ws.cell(3, 13).value == "v4"
    assert ws.cell(3, 9).value == 999


def test_pinned_old_videos_do_not_abort_before_five_consecutive(tmp_path: Path):
    channel_url = "https://www.tiktok.com/@pinned"
    extract_calls: list[str] = []

    entries = [
        {"id": "pin1", "url": "https://www.tiktok.com/@pinned/video/pin1", "upload_date": "20260101", "view_count": 10},
        {"id": "pin2", "url": "https://www.tiktok.com/@pinned/video/pin2", "upload_date": "20260102", "view_count": 20},
        {"id": "ok1", "url": "https://www.tiktok.com/@pinned/video/ok1", "upload_date": "20260315", "view_count": 100},
        {"id": "ok2", "url": "https://www.tiktok.com/@pinned/video/ok2", "upload_date": "20260310", "view_count": 200},
        {"id": "old1", "url": "https://www.tiktok.com/@pinned/video/old1", "upload_date": "20260220", "view_count": 1},
        {"id": "old2", "url": "https://www.tiktok.com/@pinned/video/old2", "upload_date": "20260219", "view_count": 1},
        {"id": "old3", "url": "https://www.tiktok.com/@pinned/video/old3", "upload_date": "20260218", "view_count": 1},
        {"id": "old4", "url": "https://www.tiktok.com/@pinned/video/old4", "upload_date": "20260217", "view_count": 1},
        {"id": "old5", "url": "https://www.tiktok.com/@pinned/video/old5", "upload_date": "20260216", "view_count": 1},
        # Must NOT be inspected/collected because 5 consecutive older triggered early stop
        {"id": "after_cutoff", "url": "https://www.tiktok.com/@pinned/video/after"},
    ]
    info_map = {
        channel_url: {
            "_type": "playlist",
            "extractor_key": "TikTokUser",
            "uploader_id": "pinned",
            "channel": "Pinned Shop",
            "entries": entries,
        }
    }

    service = YtDlpService(
        ydl_factory=lambda opts: FakeYdl(opts, info_map=info_map, extract_calls=extract_calls)
    )
    result = service.process_channel(
        channel_url,
        tmp_path,
        mode="metadata",
        date_from="2026-03-01",
        date_to="2026-03-31",
    )

    assert result.processed == 2
    assert result.succeeded == 2
    assert "https://www.tiktok.com/@pinned/video/after" not in extract_calls

    meta = load_channel_metadata(Path(result.channel_dir))
    assert meta is not None
    assert sorted(meta.videos.keys()) == ["ok1", "ok2"]


def test_youtube_all_tabs_cutoff_is_independent_per_tab(tmp_path: Path):
    channel_url = "https://www.youtube.com/@creator"
    extract_calls: list[str] = []

    info_map = {
        channel_url: {
            "_type": "playlist",
            "extractor_key": "YoutubeTab",
            "uploader_id": "@creator",
            "channel": "Creator",
            "entries": [
                {
                    "_type": "playlist",
                    "title": "Shorts",
                    "entries": [
                        {"id": "s_ok", "upload_date": "20260312", "view_count": 50, "webpage_url": "https://www.youtube.com/shorts/s_ok"},
                        {"id": "s_old1", "upload_date": "20260201", "view_count": 1, "webpage_url": "https://www.youtube.com/shorts/s_old1"},
                        {"id": "s_old2", "upload_date": "20260201", "view_count": 1, "webpage_url": "https://www.youtube.com/shorts/s_old2"},
                        {"id": "s_old3", "upload_date": "20260201", "view_count": 1, "webpage_url": "https://www.youtube.com/shorts/s_old3"},
                        {"id": "s_old4", "upload_date": "20260201", "view_count": 1, "webpage_url": "https://www.youtube.com/shorts/s_old4"},
                        {"id": "s_old5", "upload_date": "20260201", "view_count": 1, "webpage_url": "https://www.youtube.com/shorts/s_old5"},
                        {"id": "s_unreached", "url": "https://www.youtube.com/shorts/s_unreached"},
                    ],
                },
                {
                    "_type": "playlist",
                    "title": "Videos",
                    "entries": [
                        {"id": "v_ok", "upload_date": "20260314", "view_count": 300, "webpage_url": "https://www.youtube.com/watch?v=v_ok"},
                    ],
                },
            ],
        }
    }

    service = YtDlpService(
        ydl_factory=lambda opts: FakeYdl(opts, info_map=info_map, extract_calls=extract_calls)
    )
    result = service.process_channel(
        channel_url,
        tmp_path,
        mode="metadata",
        youtube_scope="all",
        date_from="2026-03-01",
    )

    assert extract_calls == [channel_url]
    assert result.processed == 2
    assert result.succeeded == 2
    meta = load_channel_metadata(Path(result.channel_dir))
    assert meta is not None
    assert sorted(meta.videos.keys()) == ["s_ok", "v_ok"]


def test_download_selected_bypasses_archive_for_missing_file(tmp_path: Path):
    channel_dir = tmp_path / "youtube_creator"
    (channel_dir / "videos").mkdir(parents=True)
    archive_path = channel_dir / "archive.txt"
    append_archive_id(archive_path, "youtube", "v1")

    save_channel_metadata(
        channel_dir,
        ChannelMetadata(
            channel_key="youtube_creator",
            platform="youtube",
            channel_slug="creator",
            channel_name="Creator",
            channel_url="https://www.youtube.com/@creator",
            updated_at="2026-03-15 10:00:00",
            videos={
                "v1": VideoRecord(
                    video_id="v1",
                    local_file=None,
                    title="Missing Local File",
                    upload_date="2026-03-10",
                    view_count=500,
                    platform="youtube",
                    channel_name="Creator",
                    webpage_url="https://www.youtube.com/watch?v=v1",
                    status="skipped_archive",
                )
            },
        ),
    )

    download_calls: list[tuple[str, dict[str, Any]]] = []
    service = YtDlpService(
        ydl_factory=lambda opts: FakeYdl(opts, download_calls=download_calls)
    )
    result = service.download_selected(channel_dir, ["v1"], quality="720p")

    assert result.succeeded == 1
    assert result.failed == 0
    assert len(download_calls) == 1
    dl_url, dl_opts = download_calls[0]
    assert dl_url == "https://www.youtube.com/watch?v=v1"
    assert "download_archive" not in dl_opts
    assert dl_opts["merge_output_format"] == "mp4"
    assert "height<=720" in dl_opts["format"]

    meta = load_channel_metadata(channel_dir)
    assert meta is not None
    assert meta.videos["v1"].status == "downloaded"
    assert meta.videos["v1"].local_file is not None
    assert (channel_dir / "videos" / meta.videos["v1"].local_file).is_file()
    assert "v1" in read_archive_ids(archive_path)
    assert (channel_dir / "youtube_creator.xlsx").is_file()


def test_per_video_error_does_not_abort_channel(tmp_path: Path):
    channel_url = "https://www.instagram.com/brand_vn/"
    info_map = {
        channel_url: {
            "_type": "playlist",
            "extractor_key": "InstagramUser",
            "uploader_id": "brand_vn",
            "channel": "Brand VN",
            "entries": [
                {"id": "ig1", "url": "https://www.instagram.com/reel/ig1/"},
                {
                    "id": "ig2",
                    "title": "Good Reel",
                    "description": "Nice #reel",
                    "upload_date": "20260315",
                    "view_count": 1200,
                    "webpage_url": "https://www.instagram.com/reel/ig2/",
                },
            ],
        }
    }
    extract_errors = {
        "https://www.instagram.com/reel/ig1/": RuntimeError("Private video. Sign in with cookies")
    }
    download_calls: list[tuple[str, dict[str, Any]]] = []

    service = YtDlpService(
        ydl_factory=lambda opts: FakeYdl(
            opts,
            info_map=info_map,
            extract_errors=extract_errors,
            download_calls=download_calls,
        )
    )
    result = service.process_channel(channel_url, tmp_path, mode="download")

    assert result.processed == 2
    assert result.succeeded == 1
    assert result.failed == 1
    assert len(download_calls) == 1
    assert download_calls[0][0] == "https://www.instagram.com/reel/ig2/"

    meta = load_channel_metadata(Path(result.channel_dir))
    assert meta is not None
    assert meta.videos["ig1"].status == "failed"
    assert meta.videos["ig1"].error_note != ""
    assert meta.videos["ig2"].status == "downloaded"


def test_excel_locked_error_preserves_metadata_and_returns_excel_error(tmp_path: Path, monkeypatch):
    channel_url = "https://www.tiktok.com/@shop_lock"
    info_map = {
        channel_url: {
            "_type": "playlist",
            "extractor_key": "TikTokUser",
            "uploader_id": "shop_lock",
            "channel": "Shop Lock",
            "entries": [
                {
                    "id": "t1",
                    "title": "Clip 1",
                    "upload_date": "20260315",
                    "view_count": 100,
                    "webpage_url": "https://www.tiktok.com/@shop_lock/video/t1",
                }
            ],
        }
    }

    from app.excel_exporter import ExcelLockedError

    def fail_export(*args, **kwargs):
        raise ExcelLockedError("File Excel dang mo")

    monkeypatch.setattr("app.ytdlp_service.export_channel_excel", fail_export)

    service = YtDlpService(ydl_factory=lambda opts: FakeYdl(opts, info_map=info_map))
    result = service.process_channel(channel_url, tmp_path, mode="download")

    assert result.succeeded == 1
    assert result.excel_error == "File Excel dang mo"
    meta = load_channel_metadata(Path(result.channel_dir))
    assert meta is not None
    assert meta.videos["t1"].status == "downloaded"


def test_cancel_event_stops_cleanly_and_saves_processed_records(tmp_path: Path):
    channel_url = "https://www.tiktok.com/@cancel_shop"
    info_map = {
        channel_url: {
            "_type": "playlist",
            "extractor_key": "TikTokUser",
            "uploader_id": "cancel_shop",
            "channel": "Cancel Shop",
            "entries": [
                {
                    "id": "c1",
                    "title": "Clip 1",
                    "upload_date": "20260315",
                    "view_count": 100,
                    "webpage_url": "https://www.tiktok.com/@cancel_shop/video/c1",
                },
                {
                    "id": "c2",
                    "title": "Clip 2",
                    "upload_date": "20260314",
                    "view_count": 200,
                    "webpage_url": "https://www.tiktok.com/@cancel_shop/video/c2",
                },
            ],
        }
    }

    cancel_event = threading.Event()
    download_calls: list[tuple[str, dict[str, Any]]] = []
    service = YtDlpService(
        ydl_factory=lambda opts: FakeYdl(
            opts,
            info_map=info_map,
            download_calls=download_calls,
            cancel_after_download=(cancel_event, 1),
        )
    )
    result = service.process_channel(channel_url, tmp_path, mode="download", cancel_event=cancel_event)

    assert result.cancelled is True
    assert result.succeeded == 1
    assert len(download_calls) == 1
    meta = load_channel_metadata(Path(result.channel_dir))
    assert meta is not None
    assert meta.videos["c1"].status == "downloaded"
    assert meta.videos["c2"].status == "metadata_only"
    assert (Path(result.channel_dir) / "tiktok_cancel_shop.xlsx").is_file()


def test_cookie_and_sleep_options_and_lazy_tab_expansion(tmp_path: Path):
    channel_url = "https://www.youtube.com/@lazy"
    shorts_tab_url = "https://www.youtube.com/@lazy/shorts"
    cookies_txt = tmp_path / "cookies.txt"
    cookies_txt.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")

    info_map = {
        channel_url: {
            "_type": "playlist",
            "extractor_key": "YoutubeTab",
            "uploader_id": "@lazy",
            "channel": "Lazy Channel",
            "entries": [
                {"_type": "playlist", "url": shorts_tab_url, "title": "Shorts"},
            ],
        },
        shorts_tab_url: {
            "_type": "playlist",
            "entries": [
                {
                    "id": "y1",
                    "title": "Short 1",
                    "upload_date": "20260315",
                    "view_count": 42,
                    "webpage_url": "https://www.youtube.com/shorts/y1",
                }
            ],
        },
    }

    seen_opts: list[dict[str, Any]] = []
    download_calls: list[tuple[str, dict[str, Any]]] = []

    def factory(opts: dict[str, Any]) -> FakeYdl:
        seen_opts.append(dict(opts))
        return FakeYdl(opts, info_map=info_map, download_calls=download_calls)

    service = YtDlpService(ydl_factory=factory)
    result = service.process_channel(
        channel_url,
        tmp_path,
        mode="download",
        youtube_scope="all",
        sleep_min=3.0,
        sleep_max=7.0,
        cookie_source="file",
        cookies_file=str(cookies_txt),
    )

    assert result.succeeded == 1
    assert seen_opts[0]["cookiefile"] == str(cookies_txt)
    dl_url, dl_opts = download_calls[0]
    assert dl_url == "https://www.youtube.com/shorts/y1"
    assert dl_opts["sleep_interval"] == 3.0
    assert dl_opts["max_sleep_interval"] == 7.0
    assert dl_opts["cookiefile"] == str(cookies_txt)
    assert "download_archive" in dl_opts


def test_lazy_playlist_pagination_stops_early_without_exhausting_generator(tmp_path: Path):
    channel_url = "https://www.tiktok.com/@huge_channel"
    consumed: list[str] = []

    def lazy_entries():
        items = [
            {"id": "v1", "title": "New 1", "upload_date": "20260315", "view_count": 100, "webpage_url": "https://www.tiktok.com/@huge_channel/video/v1"},
            {"id": "v2", "title": "New 2", "upload_date": "20260314", "view_count": 200, "webpage_url": "https://www.tiktok.com/@huge_channel/video/v2"},
            {"id": "old1", "title": "Old 1", "upload_date": "20260201", "view_count": 10, "webpage_url": "https://www.tiktok.com/@huge_channel/video/old1"},
            {"id": "old2", "title": "Old 2", "upload_date": "20260201", "view_count": 10, "webpage_url": "https://www.tiktok.com/@huge_channel/video/old2"},
            {"id": "old3", "title": "Old 3", "upload_date": "20260201", "view_count": 10, "webpage_url": "https://www.tiktok.com/@huge_channel/video/old3"},
            {"id": "old4", "title": "Old 4", "upload_date": "20260201", "view_count": 10, "webpage_url": "https://www.tiktok.com/@huge_channel/video/old4"},
            {"id": "old5", "title": "Old 5", "upload_date": "20260201", "view_count": 10, "webpage_url": "https://www.tiktok.com/@huge_channel/video/old5"},
        ]
        for item in items:
            consumed.append(item["id"])
            yield item
        raise AssertionError("Lazy generator should not be pulled past 5-consecutive-older cutoff")

    seen_process_flags: list[bool] = []

    class LazyFakeYdl(FakeYdl):
        def extract_info(self, url: str, download: bool = False, process: bool = True) -> Any:
            seen_process_flags.append(process)
            assert process is False, "Channel extraction should pass process=False"
            return {
                "_type": "playlist",
                "extractor_key": "TikTokUser",
                "uploader_id": "huge_channel",
                "channel": "Huge Channel",
                "entries": lazy_entries(),
            }

    service = YtDlpService(ydl_factory=lambda opts: LazyFakeYdl(opts))
    res = service.process_channel(
        channel_url,
        tmp_path,
        mode="metadata",
        date_from="2026-03-01",
    )

    assert seen_process_flags == [False]
    assert res.succeeded == 2
    assert consumed == ["v1", "v2", "old1", "old2", "old3", "old4", "old5"]

    # Also verify limit stops generator before reading item 3
    consumed_limit: list[str] = []

    def limited_entries():
        for i in range(1, 100):
            if i > 2:
                raise AssertionError("Lazy generator pulled past limit=2")
            vid = f"lim_{i}"
            consumed_limit.append(vid)
            yield {
                "id": vid,
                "title": f"Lim {i}",
                "upload_date": "20260315",
                "view_count": i,
                "webpage_url": f"https://www.tiktok.com/@huge_channel/video/{vid}",
            }

    class LimitLazyYdl(FakeYdl):
        def extract_info(self, url: str, download: bool = False, process: bool = True) -> Any:
            assert process is False
            return {
                "_type": "playlist",
                "extractor_key": "TikTokUser",
                "uploader_id": "huge_channel",
                "channel": "Huge Channel",
                "entries": limited_entries(),
            }

    service2 = YtDlpService(ydl_factory=lambda opts: LimitLazyYdl(opts))
    res2 = service2.process_channel(channel_url, tmp_path / "limit_test", mode="metadata", limit=2)
    assert res2.succeeded == 2
    assert consumed_limit == ["lim_1", "lim_2"]


def test_download_progress_is_throttled_but_always_emits_finished(tmp_path: Path):
    channel_url = "https://www.tiktok.com/@prog"
    info_map = {
        channel_url: {
            "_type": "playlist",
            "extractor_key": "TikTokUser",
            "uploader_id": "prog",
            "channel": "Prog",
            "entries": [
                {
                    "id": "p1",
                    "title": "Clip",
                    "upload_date": "20260315",
                    "view_count": 10,
                    "webpage_url": "https://www.tiktok.com/@prog/video/p1",
                }
            ],
        }
    }

    class BurstProgressYdl(FakeYdl):
        def download(self, urls: list[str]) -> int:
            outtmpl = str(self.opts["outtmpl"])
            target = Path(outtmpl.replace("%(ext)s", "mp4"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"mp4")
            for hook in self.opts.get("progress_hooks", []):
                for idx in range(25):
                    hook(
                        {
                            "status": "downloading",
                            "filename": str(target),
                            "downloaded_bytes": idx * 100,
                            "total_bytes": 2500,
                        }
                    )
                hook(
                    {
                        "status": "finished",
                        "filename": str(target),
                        "downloaded_bytes": 2500,
                        "total_bytes": 2500,
                    }
                )
            return 0

    emitted: list[dict[str, Any]] = []
    service = YtDlpService(ydl_factory=lambda opts: BurstProgressYdl(opts, info_map=info_map))
    res = service.process_channel(channel_url, tmp_path, mode="download", on_event=emitted.append)

    assert res.succeeded == 1
    prog_events = [e for e in emitted if e.get("type") == "download_progress"]
    downloading_events = [e for e in prog_events if e.get("status") == "downloading"]
    finished_events = [e for e in prog_events if e.get("status") == "finished"]
    assert 1 <= len(downloading_events) <= 3
    assert len(finished_events) == 1


def test_rescrape_preserves_channel_export_template_and_applies_global_fallback(tmp_path: Path):
    settings_dir = tmp_path / "base"
    out_dir = tmp_path / "active_output"
    settings_dir.mkdir()
    out_dir.mkdir()

    global_tpl = ExportTemplate(
        default_comment="Global comment",
        description_suffix="Global suffix",
        extra_tags="GlobalTag",
        max_duration_seconds=60,
    )
    save_settings(
        settings_dir,
        AppSettings(output_dir=str(out_dir), export_template=global_tpl),
    )

    # Channel 1: already has a custom export_template in metadata.json
    c1_url = "https://www.tiktok.com/@shop_custom"
    c1_dir = out_dir / "tiktok_shop_custom"
    (c1_dir / "videos").mkdir(parents=True)
    (c1_dir / "videos" / "20260315_v1_Clip_1.mp4").write_bytes(b"mp4")
    custom_tpl = ExportTemplate(
        default_comment="Custom comment",
        description_suffix="Custom suffix",
        extra_tags="CustomTag",
        max_duration_seconds=120,
    )
    save_channel_metadata(
        c1_dir,
        ChannelMetadata(
            channel_key="tiktok_shop_custom",
            platform="tiktok",
            channel_slug="shop_custom",
            channel_name="Shop Custom",
            channel_url=c1_url,
            updated_at="2026-03-15 10:00:00",
            export_template=custom_tpl,
            videos={
                "v1": VideoRecord(
                    video_id="v1",
                    local_file="20260315_v1_Clip_1.mp4",
                    title="Clip 1",
                    duration=90,
                    upload_date="2026-03-15",
                    platform="tiktok",
                    status="downloaded",
                )
            },
        ),
    )

    # Channel 2: has export_template=None, should fall back to global_tpl from settings_dir
    c2_url = "https://www.tiktok.com/@shop_default"
    c2_dir = out_dir / "tiktok_shop_default"
    (c2_dir / "videos").mkdir(parents=True)
    (c2_dir / "videos" / "20260315_v2_Clip_2.mp4").write_bytes(b"mp4")
    save_channel_metadata(
        c2_dir,
        ChannelMetadata(
            channel_key="tiktok_shop_default",
            platform="tiktok",
            channel_slug="shop_default",
            channel_name="Shop Default",
            channel_url=c2_url,
            updated_at="2026-03-15 10:00:00",
            export_template=None,
            videos={
                "v2": VideoRecord(
                    video_id="v2",
                    local_file="20260315_v2_Clip_2.mp4",
                    title="Clip 2",
                    duration=45,
                    upload_date="2026-03-15",
                    platform="tiktok",
                    status="downloaded",
                )
            },
        ),
    )

    info_map = {
        c1_url: {
            "_type": "playlist",
            "extractor_key": "TikTokUser",
            "uploader_id": "shop_custom",
            "channel": "Shop Custom",
            "entries": [
                {
                    "id": "v1",
                    "title": "Clip 1",
                    "duration": 90,
                    "upload_date": "20260315",
                    "view_count": 200,
                    "webpage_url": f"{c1_url}/video/v1",
                }
            ],
        },
        c2_url: {
            "_type": "playlist",
            "extractor_key": "TikTokUser",
            "uploader_id": "shop_default",
            "channel": "Shop Default",
            "entries": [
                {
                    "id": "v2",
                    "title": "Clip 2",
                    "duration": 45,
                    "upload_date": "20260315",
                    "view_count": 300,
                    "webpage_url": f"{c2_url}/video/v2",
                }
            ],
        },
    }

    service = YtDlpService(
        ydl_factory=lambda opts: FakeYdl(opts, info_map=info_map),
        settings_dir=settings_dir,
    )
    res1 = service.process_channel(c1_url, out_dir, mode="metadata")
    assert res1.succeeded == 1
    meta1 = load_channel_metadata(c1_dir)
    assert meta1 is not None
    assert meta1.export_template == custom_tpl

    wb1 = openpyxl.load_workbook(c1_dir / "tiktok_shop_custom.xlsx")
    ws1 = wb1["Videos"]
    assert ws1.max_row == 2  # 90s <= 120s custom max_duration_seconds
    assert ws1.cell(2, 3).value == "Custom suffix"
    assert ws1.cell(2, 4).value == "CustomTag"
    assert ws1.cell(2, 5).value == "Custom comment"

    res2 = service.process_channel(c2_url, out_dir, mode="metadata")
    assert res2.succeeded == 1
    meta2 = load_channel_metadata(c2_dir)
    assert meta2 is not None
    assert meta2.export_template is None

    wb2 = openpyxl.load_workbook(c2_dir / "tiktok_shop_default.xlsx")
    ws2 = wb2["Videos"]
    assert ws2.max_row == 2
    assert ws2.cell(2, 3).value == "Global suffix"
    assert ws2.cell(2, 4).value == "GlobalTag"
    assert ws2.cell(2, 5).value == "Global comment"

    # download_selected also preserves channel export_template
    dl_res = service.download_selected(c1_dir, ["v1"])
    assert dl_res.succeeded == 1
    meta1_after_dl = load_channel_metadata(c1_dir)
    assert meta1_after_dl is not None
    assert meta1_after_dl.export_template == custom_tpl
