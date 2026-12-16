"""yt-dlp extraction, date/scope filtering, download engine, and error classification."""

from __future__ import annotations

import inspect
import re
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, urlunparse

import yt_dlp
from pydantic import BaseModel

from app.excel_exporter import ExcelLockedError, export_channel_excel
from app.models import (
    BrowserName,
    ChannelMetadata,
    CookieSource,
    ExportTemplate,
    JobMode,
    QualityPreset,
    VideoRecord,
    YoutubeScope,
)
from app.naming import build_channel_slug, build_video_filename, extract_hashtags, normalize_platform
from app.storage import (
    append_archive_id,
    channel_lock,
    get_channel_dir,
    load_channel_metadata,
    load_settings,
    merge_video_records,
    read_archive_ids,
    save_channel_metadata,
)

_CONSECUTIVE_OLDER_LIMIT = 5
_YOUTUBE_ROOT_PREFIXES = frozenset({"channel", "c", "user"})
_TEMP_SUFFIXES = frozenset({".part", ".ytdl", ".tmp"})

_FORMAT_SELECTORS: dict[QualityPreset, str] = {
    "1080p": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best[height<=1080]/best",
    "720p": "bestvideo[height<=720][ext=mp4]+bestaudio[ext=m4a]/best[height<=720][ext=mp4]/best[height<=720]/best",
    "480p": "bestvideo[height<=480][ext=mp4]+bestaudio[ext=m4a]/best[height<=480][ext=mp4]/best[height<=480]/best",
    "best": "bestvideo+bestaudio/best",
}


class ChannelProcessResult(BaseModel):
    channel_key: str
    channel_dir: str
    processed: int = 0
    succeeded: int = 0
    skipped: int = 0
    failed: int = 0
    cancelled: bool = False
    excel_error: str | None = None


@dataclass
class _ScanState:
    records: list[VideoRecord] = field(default_factory=list)
    extractors: dict[str, str] = field(default_factory=dict)
    seen_ids: set[str] = field(default_factory=set)
    matched_count: int = 0
    failed_count: int = 0
    cancelled: bool = False
    limit_reached: bool = False


def resolve_youtube_url(url: str, scope: YoutubeScope) -> str:
    """Append `/shorts` for YouTube channel root URLs when `scope == 'shorts'`."""
    raw = url.strip()
    if not raw or scope != "shorts":
        return raw

    has_scheme = "://" in raw
    parsed = urlparse(raw if has_scheme else f"https://{raw}")
    host = parsed.netloc.lower().split(":", 1)[0]
    if host != "youtube.com" and not host.endswith(".youtube.com"):
        return raw

    segments = [seg for seg in parsed.path.split("/") if seg]
    is_channel_root = (
        (len(segments) == 1 and segments[0].startswith("@"))
        or (len(segments) == 2 and segments[0].lower() in _YOUTUBE_ROOT_PREFIXES)
    )
    if not is_channel_root:
        return raw

    new_path = "/" + "/".join(segments) + "/shorts"
    rebuilt = urlunparse(parsed._replace(path=new_path))
    if not has_scheme and rebuilt.startswith("https://"):
        return rebuilt[len("https://") :]
    return rebuilt


def build_format_selector(quality: QualityPreset) -> str:
    """Return the yt-dlp format selector string for the requested quality preset."""
    return _FORMAT_SELECTORS.get(quality, _FORMAT_SELECTORS["best"])


def classify_ytdlp_error(exc: Exception) -> str:
    """Map common yt-dlp error strings to concise Vietnamese diagnostic messages."""
    raw = str(exc).strip()
    lower = raw.lower()

    if any(tok in lower for tok in ("dpapi", "app-bound", "failed to decrypt", "cookie database", "could not copy", "sqlite")):
        return (
            "Không thể đọc cookies từ trình duyệt (DPAPI/App-Bound Encryption hoặc trình duyệt đang mở). "
            "Hãy đóng trình duyệt hoặc dùng file cookies.txt."
        )
    if any(tok in lower for tok in ("429", "too many requests", "rate limit", "rate-limit", "throttl")):
        return "Bị giới hạn tốc độ (HTTP 429). Hãy tăng thời gian nghỉ hoặc thử lại sau."
    if any(
        tok in lower
        for tok in (
            "sign in",
            "login",
            "logged in",
            "cookies",
            "not a bot",
            "age",
            "members-only",
            "members only",
            "401",
            "403",
            "forbidden",
            "unauthorized",
            "authentication",
        )
    ):
        return "Yêu cầu đăng nhập hoặc cookies hợp lệ để truy cập video này."
    if any(
        tok in lower
        for tok in ("private", "unavailable", "deleted", "removed", "does not exist", "404", "not available", "terminated", "copyright")
    ):
        return "Video ở chế độ riêng tư, đã bị xóa hoặc không khả dụng."
    if any(tok in lower for tok in ("geo", "country", "region")):
        return "Video bị giới hạn khu vực địa lý."
    if any(tok in lower for tok in ("timed out", "timeout", "connection", "network", "ssl", "dns", "temporary failure")):
        return "Lỗi kết nối mạng hoặc quá thời gian chờ khi tải video."

    if not raw:
        return "Lỗi không xác định khi xử lý video."
    return f"Lỗi yt-dlp: {raw[:200]}"


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _normalize_date_digits(raw: str | None) -> str | None:
    if not raw:
        return None
    digits = re.sub(r"\D", "", raw.strip())
    return digits if len(digits) == 8 else None


def _format_iso_date(digits: str | None) -> str | None:
    if not digits or len(digits) != 8:
        return None
    return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"


def _extract_upload_date_digits(entry: dict[str, Any]) -> str | None:
    for key in ("upload_date", "release_date"):
        val = entry.get(key)
        if isinstance(val, str):
            digits = _normalize_date_digits(val)
            if digits:
                return digits

    for key in ("timestamp", "release_timestamp"):
        ts = entry.get(key)
        if isinstance(ts, (int, float)) and ts > 0:
            try:
                return datetime.fromtimestamp(float(ts), tz=timezone.utc).strftime("%Y%m%d")
            except (OverflowError, OSError, ValueError):
                continue
    return None


def _to_optional_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _is_cancelled(cancel_event: threading.Event | None) -> bool:
    return cancel_event is not None and cancel_event.is_set()


def _accepts_kwarg(fn: Any, kwarg: str) -> bool:
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.kind == inspect.Parameter.VAR_KEYWORD or param.name == kwarg:
            return True
    return False


def _emit(on_event: Callable[[dict[str, Any]], None] | None, payload: dict[str, Any]) -> None:
    if on_event is not None:
        on_event(payload)


def _find_downloaded_file(videos_dir: Path, stem: str, captured_paths: list[Path]) -> str | None:
    preferred_mp4 = videos_dir / f"{stem}.mp4"
    if preferred_mp4.is_file():
        return preferred_mp4.name

    resolved_dir = videos_dir.resolve()
    for path in reversed(captured_paths):
        try:
            if (
                path.is_file()
                and path.parent.resolve() == resolved_dir
                and path.suffix.lower() not in _TEMP_SUFFIXES
            ):
                return path.name
        except OSError:
            continue

    for candidate in sorted(videos_dir.glob(f"{stem}.*")):
        if candidate.is_file() and candidate.suffix.lower() not in _TEMP_SUFFIXES:
            return candidate.name

    return None


class YtDlpService:
    """Wrapper over yt-dlp for metadata scraping, filtering, downloading, and persistence."""

    def __init__(
        self,
        ydl_factory: Callable[[dict[str, Any]], Any] | None = None,
        settings_dir: Path | None = None,
    ) -> None:
        self._ydl_factory = ydl_factory or yt_dlp.YoutubeDL
        self.settings_dir = Path(settings_dir) if settings_dir is not None else None

    def _build_base_opts(
        self,
        cookie_source: CookieSource,
        cookies_file: str | None,
        cookies_browser: BrowserName | None,
    ) -> dict[str, Any]:
        opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": False,
        }
        if cookie_source == "file" and cookies_file:
            opts["cookiefile"] = str(cookies_file)
        elif cookie_source == "browser" and cookies_browser:
            opts["cookiesfrombrowser"] = (cookies_browser,)
        return opts

    def _entry_to_record(
        self,
        entry: dict[str, Any],
        *,
        platform: str,
        fallback_channel_name: str,
        scraped_at: str,
        status: str = "metadata_only",
        error_note: str = "",
    ) -> VideoRecord:
        video_id = str(entry.get("id") or entry.get("display_id") or "")
        title = str(entry.get("title") or "")
        description = str(entry.get("description") or "")
        upload_digits = _extract_upload_date_digits(entry)
        repost_raw = entry.get("repost_count")
        if repost_raw is None:
            repost_raw = entry.get("share_count")

        return VideoRecord(
            video_id=video_id,
            local_file=None,
            title=title,
            description=description,
            hashtags=extract_hashtags(title, description),
            upload_date=_format_iso_date(upload_digits),
            duration=_to_optional_int(entry.get("duration")),
            view_count=_to_optional_int(entry.get("view_count")),
            like_count=_to_optional_int(entry.get("like_count")),
            comment_count=_to_optional_int(entry.get("comment_count")),
            repost_count=_to_optional_int(repost_raw),
            platform=platform,
            channel_name=str(entry.get("channel") or entry.get("uploader") or fallback_channel_name),
            webpage_url=str(entry.get("webpage_url") or entry.get("url") or ""),
            status=status,  # type: ignore[arg-type]
            error_note=error_note,
            scraped_at=scraped_at,
        )

    def _extract_info_lazy(
        self,
        ydl: Any,
        url: str,
        *,
        ie_key: str | None = None,
    ) -> Any:
        """Extract channel/playlist info without eagerly exhausting lazy entry generators."""
        if not _accepts_kwarg(ydl.extract_info, "process"):
            return ydl.extract_info(url, download=False)

        kwargs: dict[str, Any] = {"download": False, "process": False}
        if ie_key and _accepts_kwarg(ydl.extract_info, "ie_key"):
            kwargs["ie_key"] = ie_key
        info = ydl.extract_info(url, **kwargs)

        visited: set[str] = {url}
        for _ in range(5):
            if not isinstance(info, dict) or info.get("entries") is not None:
                break
            rtype = info.get("_type")
            if rtype not in ("url", "url_transparent"):
                break
            next_url = info.get("url")
            if not next_url or next_url in visited:
                break
            visited.add(next_url)
            next_kwargs: dict[str, Any] = {"download": False, "process": False}
            if info.get("ie_key") and _accepts_kwarg(ydl.extract_info, "ie_key"):
                next_kwargs["ie_key"] = info["ie_key"]
            next_info = ydl.extract_info(next_url, **next_kwargs)
            if rtype == "url_transparent" and isinstance(next_info, dict):
                exempt = {"_type", "url", "ie_key"}
                merged = dict(next_info)
                for key, val in info.items():
                    if val is not None and key not in exempt:
                        merged.setdefault(key, val)
                info = merged
            else:
                info = next_info

        if (
            isinstance(info, dict)
            and info.get("entries") is None
            and info.get("_type") in (None, "video")
            and hasattr(ydl, "process_ie_result")
        ):
            return ydl.process_ie_result(info, download=False)
        return info

    def _scan_node(
        self,
        ydl: Any,
        node: dict[str, Any],
        *,
        target_url: str,
        platform: str,
        channel_name: str,
        date_from_digits: str | None,
        date_to_digits: str | None,
        limit: int | None,
        cancel_event: threading.Event | None,
        on_event: Callable[[dict[str, Any]], None] | None,
        state: _ScanState,
    ) -> None:
        if _is_cancelled(cancel_event):
            state.cancelled = True
            return
        if state.limit_reached:
            return

        entries_obj = node.get("entries")
        if entries_obj is None:
            entries_iter: Iterable[Any] = [node] if node.get("id") else []
        else:
            entries_iter = entries_obj

        consecutive_older = 0
        it = iter(entries_iter)

        while True:
            if _is_cancelled(cancel_event):
                state.cancelled = True
                return
            if state.limit_reached:
                return
            try:
                entry = next(it)
            except StopIteration:
                break
            if not isinstance(entry, dict):
                continue

            if entry.get("entries") is not None:
                self._scan_node(
                    ydl,
                    entry,
                    target_url=target_url,
                    platform=platform,
                    channel_name=channel_name,
                    date_from_digits=date_from_digits,
                    date_to_digits=date_to_digits,
                    limit=limit,
                    cancel_event=cancel_event,
                    on_event=on_event,
                    state=state,
                )
                continue

            if entry.get("_type") in ("playlist", "multi_video"):
                tab_url = entry.get("url") or entry.get("webpage_url")
                if tab_url and tab_url != target_url:
                    try:
                        tab_info = self._extract_info_lazy(
                            ydl,
                            tab_url,
                            ie_key=entry.get("ie_key"),
                        )
                    except Exception:
                        continue
                    if isinstance(tab_info, dict):
                        self._scan_node(
                            ydl,
                            tab_info,
                            target_url=tab_url,
                            platform=platform,
                            channel_name=channel_name,
                            date_from_digits=date_from_digits,
                            date_to_digits=date_to_digits,
                            limit=limit,
                            cancel_event=cancel_event,
                            on_event=on_event,
                            state=state,
                        )
                continue

            if (
                entry.get("_type") in ("url", "url_transparent")
                and hasattr(ydl, "process_ie_result")
                and isinstance(getattr(ydl, "params", None), dict)
                and ydl.params.get("extract_flat")
            ):
                processed_entry = ydl.process_ie_result(
                    dict(entry),
                    download=False,
                    extra_info={"playlist": channel_name},
                )
                if isinstance(processed_entry, dict):
                    entry = processed_entry

            entry_url = str(entry.get("webpage_url") or entry.get("url") or "")
            merged = dict(entry)
            upload_digits = _extract_upload_date_digits(merged)
            needs_detail = (
                (not (merged.get("id") or merged.get("display_id")))
                or (not upload_digits)
                or (merged.get("description") is None and merged.get("view_count") is None)
            )

            if needs_detail and entry_url and entry_url != target_url:
                if _is_cancelled(cancel_event):
                    state.cancelled = True
                    return
                try:
                    detail = ydl.extract_info(entry_url, download=False)
                except Exception as exc:
                    vid = str(merged.get("id") or merged.get("display_id") or entry_url)
                    err_note = classify_ytdlp_error(exc)
                    if vid and vid not in state.seen_ids:
                        state.seen_ids.add(vid)
                        failed_rec = self._entry_to_record(
                            merged,
                            platform=platform,
                            fallback_channel_name=channel_name,
                            scraped_at=_now_str(),
                            status="failed",
                            error_note=err_note,
                        )
                        if not failed_rec.video_id:
                            failed_rec = failed_rec.model_copy(update={"video_id": vid})
                        state.records.append(failed_rec)
                        state.failed_count += 1
                        _emit(
                            on_event,
                            {
                                "type": "video_done",
                                "video_id": failed_rec.video_id,
                                "status": "failed",
                                "error_note": err_note,
                            },
                        )
                    continue

                if isinstance(detail, dict):
                    for key, value in detail.items():
                        if value is not None:
                            merged[key] = value
                    upload_digits = _extract_upload_date_digits(merged)

            if date_to_digits and upload_digits and upload_digits > date_to_digits:
                consecutive_older = 0
                continue

            if date_from_digits and upload_digits and upload_digits < date_from_digits:
                consecutive_older += 1
                if consecutive_older >= _CONSECUTIVE_OLDER_LIMIT:
                    break
                continue

            if (date_from_digits or date_to_digits) and not upload_digits:
                continue

            consecutive_older = 0
            rec = self._entry_to_record(
                merged,
                platform=platform,
                fallback_channel_name=channel_name,
                scraped_at=_now_str(),
                status="metadata_only",
            )
            if not rec.video_id or rec.video_id in state.seen_ids:
                continue

            state.seen_ids.add(rec.video_id)
            state.records.append(rec)
            state.extractors[rec.video_id] = str(
                merged.get("extractor_key") or merged.get("extractor") or platform
            )
            state.matched_count += 1
            _emit(
                on_event,
                {
                    "type": "video_metadata",
                    "video_id": rec.video_id,
                    "title": rec.title,
                    "index": state.matched_count,
                    "total": limit,
                },
            )

            if limit is not None and limit > 0 and state.matched_count >= limit:
                state.limit_reached = True
                break

    def _download_single_video(
        self,
        record: VideoRecord,
        *,
        extractor_name: str,
        videos_dir: Path,
        archive_path: Path,
        quality: QualityPreset,
        sleep_min: float,
        sleep_max: float,
        cookie_source: CookieSource,
        cookies_file: str | None,
        cookies_browser: BrowserName | None,
        use_download_archive: bool,
        on_event: Callable[[dict[str, Any]], None] | None,
    ) -> VideoRecord:
        video_url = record.webpage_url
        if not video_url:
            if record.platform == "youtube" and record.video_id:
                video_url = f"https://www.youtube.com/watch?v={record.video_id}"
            else:
                return record.model_copy(
                    update={
                        "status": "failed",
                        "local_file": None,
                        "error_note": "Không có URL gốc của video để tải.",
                        "scraped_at": _now_str(),
                    }
                )

        min_s = max(0.0, float(sleep_min))
        max_s = max(min_s, float(sleep_max))
        stem = Path(build_video_filename(record.upload_date, record.video_id, record.title, ext="mp4")).stem
        captured_paths: list[Path] = []

        last_progress_emit = 0.0

        def _progress_hook(data: dict[str, Any]) -> None:
            nonlocal last_progress_emit
            filename = data.get("filename")
            if filename:
                captured_paths.append(Path(str(filename)))
            status = data.get("status")
            now = time.monotonic()
            if status != "finished" and (now - last_progress_emit) < 0.4:
                return
            last_progress_emit = now
            _emit(
                on_event,
                {
                    "type": "download_progress",
                    "video_id": record.video_id,
                    "status": status,
                    "downloaded_bytes": data.get("downloaded_bytes"),
                    "total_bytes": data.get("total_bytes") or data.get("total_bytes_estimate"),
                    "speed": data.get("speed"),
                    "eta": data.get("eta"),
                },
            )

        def _postprocessor_hook(data: dict[str, Any]) -> None:
            info_dict = data.get("info_dict") or {}
            filepath = info_dict.get("filepath") or data.get("filepath")
            if filepath:
                captured_paths.append(Path(str(filepath)))

        dl_opts = self._build_base_opts(cookie_source, cookies_file, cookies_browser)
        dl_opts.update(
            {
                "format": build_format_selector(quality),
                "merge_output_format": "mp4",
                "outtmpl": str(videos_dir / f"{stem}.%(ext)s"),
                "sleep_interval": min_s,
                "max_sleep_interval": max_s,
                "progress_hooks": [_progress_hook],
                "postprocessor_hooks": [_postprocessor_hook],
            }
        )
        if use_download_archive:
            dl_opts["download_archive"] = str(archive_path)

        try:
            with self._ydl_factory(dl_opts) as ydl:
                ydl.download([video_url])
        except Exception as exc:
            return record.model_copy(
                update={
                    "status": "failed",
                    "local_file": None,
                    "error_note": classify_ytdlp_error(exc),
                    "scraped_at": _now_str(),
                }
            )

        local_file = _find_downloaded_file(videos_dir, stem, captured_paths)
        if not local_file:
            return record.model_copy(
                update={
                    "status": "failed",
                    "local_file": None,
                    "error_note": "Tải xong nhưng không tìm thấy file video đầu ra.",
                    "scraped_at": _now_str(),
                }
            )

        append_archive_id(archive_path, extractor_name, record.video_id)
        return record.model_copy(
            update={
                "status": "downloaded",
                "local_file": local_file,
                "error_note": "",
                "scraped_at": _now_str(),
            }
        )

    def _persist_and_export(
        self,
        channel_dir: Path,
        *,
        platform: str,
        channel_slug: str,
        channel_name: str,
        channel_url: str,
        incoming_records: list[VideoRecord],
        default_template: ExportTemplate | None = None,
    ) -> tuple[ChannelMetadata, str | None]:
        with channel_lock(channel_dir):
            videos_dir = channel_dir / "videos"
            videos_dir.mkdir(parents=True, exist_ok=True)
            archive_ids = read_archive_ids(channel_dir / "archive.txt")

            existing_meta = load_channel_metadata(channel_dir)
            existing_videos = existing_meta.videos if existing_meta is not None else {}
            merged_videos = merge_video_records(
                existing_videos, incoming_records, videos_dir, archive_ids
            )

            resolved_name = channel_name or (
                existing_meta.channel_name if existing_meta else channel_slug
            )
            resolved_url = channel_url or (existing_meta.channel_url if existing_meta else "")
            preserved_template = (
                existing_meta.export_template if existing_meta is not None else None
            )
            metadata = ChannelMetadata(
                channel_key=channel_dir.name,
                platform=platform,
                channel_slug=channel_slug,
                channel_name=resolved_name,
                channel_url=resolved_url,
                updated_at=_now_str(),
                videos=merged_videos,
                export_template=preserved_template,
            )
            save_channel_metadata(channel_dir, metadata)

            if default_template is None:
                settings_root = (
                    self.settings_dir if self.settings_dir is not None else channel_dir.parent
                )
                default_template = load_settings(settings_root).export_template

            excel_error: str | None = None
            try:
                export_channel_excel(channel_dir, metadata, default_template=default_template)
            except ExcelLockedError as exc:
                excel_error = str(exc)

            return metadata, excel_error

    def process_channel(
        self,
        url: str,
        output_dir: Path,
        mode: JobMode = "metadata",
        limit: int | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        youtube_scope: YoutubeScope = "shorts",
        quality: QualityPreset = "1080p",
        sleep_min: float = 2.0,
        sleep_max: float = 5.0,
        cookie_source: CookieSource = "none",
        cookies_file: str | None = None,
        cookies_browser: BrowserName | None = None,
        cancel_event: threading.Event | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> ChannelProcessResult:
        """Extract channel metadata, filter by date/limit, optionally download videos, and export Excel."""
        target_url = resolve_youtube_url(url, youtube_scope)
        _emit(on_event, {"type": "channel_scan_start", "url": target_url})

        list_opts = self._build_base_opts(cookie_source, cookies_file, cookies_browser)
        list_opts["extract_flat"] = "in_playlist"

        date_from_digits = _normalize_date_digits(date_from)
        date_to_digits = _normalize_date_digits(date_to)

        with self._ydl_factory(list_opts) as ydl:
            root_info = self._extract_info_lazy(ydl, target_url)
            if not isinstance(root_info, dict):
                raise RuntimeError(f"Không thể lấy thông tin kênh từ URL: {target_url}")

            extractor_key = root_info.get("extractor_key") or root_info.get("extractor")
            platform = normalize_platform(extractor_key, url)
            channel_slug = build_channel_slug(root_info, url)
            channel_dir = get_channel_dir(output_dir, platform, channel_slug)
            channel_name = str(
                root_info.get("channel")
                or root_info.get("uploader")
                or root_info.get("playlist_uploader")
                or channel_slug
            )

            state = _ScanState()
            if limit is None or limit > 0:
                self._scan_node(
                    ydl,
                    root_info,
                    target_url=target_url,
                    platform=platform,
                    channel_name=channel_name,
                    date_from_digits=date_from_digits,
                    date_to_digits=date_to_digits,
                    limit=limit,
                    cancel_event=cancel_event,
                    on_event=on_event,
                    state=state,
                )

        videos_dir = channel_dir / "videos"
        videos_dir.mkdir(parents=True, exist_ok=True)
        archive_path = channel_dir / "archive.txt"
        archive_ids = read_archive_ids(archive_path)

        processed = 0
        succeeded = 0
        skipped = 0
        failed = state.failed_count
        cancelled = state.cancelled
        final_records: list[VideoRecord] = []

        if mode == "metadata":
            final_records = state.records
            succeeded = state.matched_count
            processed = state.matched_count + state.failed_count
        elif cancelled:
            final_records = state.records
            succeeded = 0
            processed = len(state.records)
        else:
            download_candidates = [rec for rec in state.records if rec.status != "failed"]
            failed_phase1 = [rec for rec in state.records if rec.status == "failed"]
            final_records.extend(failed_phase1)
            processed += len(failed_phase1)

            total_candidates = len(download_candidates)
            for idx, rec in enumerate(download_candidates, start=1):
                if _is_cancelled(cancel_event):
                    cancelled = True
                    final_records.extend(download_candidates[idx - 1 :])
                    break

                if rec.video_id in archive_ids:
                    skipped += 1
                    processed += 1
                    skipped_rec = rec.model_copy(update={"status": "skipped_archive"})
                    final_records.append(skipped_rec)
                    _emit(
                        on_event,
                        {
                            "type": "video_done",
                            "video_id": rec.video_id,
                            "status": "skipped_archive",
                        },
                    )
                    continue

                _emit(
                    on_event,
                    {
                        "type": "video_start",
                        "video_id": rec.video_id,
                        "title": rec.title,
                        "index": idx,
                        "total": total_candidates,
                    },
                )
                updated_rec = self._download_single_video(
                    rec,
                    extractor_name=state.extractors.get(rec.video_id, platform),
                    videos_dir=videos_dir,
                    archive_path=archive_path,
                    quality=quality,
                    sleep_min=sleep_min,
                    sleep_max=sleep_max,
                    cookie_source=cookie_source,
                    cookies_file=cookies_file,
                    cookies_browser=cookies_browser,
                    use_download_archive=True,
                    on_event=on_event,
                )
                final_records.append(updated_rec)
                processed += 1
                if updated_rec.status == "downloaded":
                    succeeded += 1
                else:
                    failed += 1

                _emit(
                    on_event,
                    {
                        "type": "video_done",
                        "video_id": updated_rec.video_id,
                        "status": updated_rec.status,
                        "local_file": updated_rec.local_file,
                        "error_note": updated_rec.error_note,
                    },
                )

        metadata, excel_error = self._persist_and_export(
            channel_dir,
            platform=platform,
            channel_slug=channel_slug,
            channel_name=channel_name,
            channel_url=url,
            incoming_records=final_records,
        )

        return ChannelProcessResult(
            channel_key=metadata.channel_key,
            channel_dir=str(channel_dir),
            processed=processed,
            succeeded=succeeded,
            skipped=skipped,
            failed=failed,
            cancelled=cancelled,
            excel_error=excel_error,
        )

    def download_selected(
        self,
        channel_dir: Path,
        video_ids: list[str],
        quality: QualityPreset = "1080p",
        sleep_min: float = 2.0,
        sleep_max: float = 5.0,
        cookie_source: CookieSource = "none",
        cookies_file: str | None = None,
        cookies_browser: BrowserName | None = None,
        cancel_event: threading.Event | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
    ) -> ChannelProcessResult:
        """Force-download selected video IDs from an existing channel, bypassing download_archive."""
        existing_meta = load_channel_metadata(channel_dir)
        if existing_meta is None:
            raise FileNotFoundError(f"Channel metadata not found in {channel_dir}")

        videos_dir = channel_dir / "videos"
        videos_dir.mkdir(parents=True, exist_ok=True)
        archive_path = channel_dir / "archive.txt"

        unique_ids: list[str] = []
        seen: set[str] = set()
        for raw_id in video_ids:
            vid = raw_id.strip()
            if vid and vid not in seen:
                seen.add(vid)
                unique_ids.append(vid)

        processed = 0
        succeeded = 0
        failed = 0
        cancelled = False
        updated_records: list[VideoRecord] = []

        total = len(unique_ids)
        for idx, vid in enumerate(unique_ids, start=1):
            if _is_cancelled(cancel_event):
                cancelled = True
                break

            rec = existing_meta.videos.get(vid)
            if rec is None:
                failed += 1
                processed += 1
                continue

            _emit(
                on_event,
                {
                    "type": "video_start",
                    "video_id": vid,
                    "title": rec.title,
                    "index": idx,
                    "total": total,
                },
            )
            updated_rec = self._download_single_video(
                rec,
                extractor_name=rec.platform or existing_meta.platform,
                videos_dir=videos_dir,
                archive_path=archive_path,
                quality=quality,
                sleep_min=sleep_min,
                sleep_max=sleep_max,
                cookie_source=cookie_source,
                cookies_file=cookies_file,
                cookies_browser=cookies_browser,
                use_download_archive=False,
                on_event=on_event,
            )
            updated_records.append(updated_rec)
            processed += 1
            if updated_rec.status == "downloaded":
                succeeded += 1
            else:
                failed += 1

            _emit(
                on_event,
                {
                    "type": "video_done",
                    "video_id": vid,
                    "status": updated_rec.status,
                    "local_file": updated_rec.local_file,
                    "error_note": updated_rec.error_note,
                },
            )

        metadata, excel_error = self._persist_and_export(
            channel_dir,
            platform=existing_meta.platform,
            channel_slug=existing_meta.channel_slug,
            channel_name=existing_meta.channel_name,
            channel_url=existing_meta.channel_url,
            incoming_records=updated_records,
        )

        return ChannelProcessResult(
            channel_key=metadata.channel_key,
            channel_dir=str(channel_dir),
            processed=processed,
            succeeded=succeeded,
            skipped=0,
            failed=failed,
            cancelled=cancelled,
            excel_error=excel_error,
        )
