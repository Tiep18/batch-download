"""Channel persistence, settings management, archive tracking, and metadata merging."""

from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path

from app.models import AppSettings, ChannelMetadata, ChannelSummary, DownloadStatus, VideoRecord
from app.naming import is_path_within_root, sanitize_slug

SETTINGS_FILENAME = "settings.json"
METADATA_FILENAME = "metadata.json"

_NUMERIC_OPTIONAL_FIELDS = ("duration", "view_count", "like_count", "comment_count", "repost_count")
_STRING_FIELDS = ("title", "description", "hashtags", "channel_name", "webpage_url", "scraped_at", "platform")

_CHANNEL_LOCKS_GUARD = threading.Lock()
_CHANNEL_LOCKS: dict[str, threading.RLock] = {}


def channel_lock(channel_dir: Path) -> threading.RLock:
    """Return a reentrant lock scoped to the normalized `channel_dir` path."""
    try:
        resolved = channel_dir.resolve()
    except OSError:
        resolved = Path(os.path.abspath(channel_dir))
    key = os.path.normcase(str(resolved))
    with _CHANNEL_LOCKS_GUARD:
        lock = _CHANNEL_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _CHANNEL_LOCKS[key] = lock
        return lock


def _atomic_write_text(target: Path, content: str) -> Path:
    """Write UTF-8 text atomically via a temp file in the target directory."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=str(target.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise
    return target


def load_settings(output_dir: Path) -> AppSettings:
    """Load `settings.json` from `output_dir`, falling back to defaults if absent."""
    settings_path = output_dir / SETTINGS_FILENAME
    if not settings_path.is_file():
        return AppSettings()
    return AppSettings.model_validate_json(settings_path.read_text(encoding="utf-8"))


def save_settings(output_dir: Path, settings: AppSettings) -> Path:
    """Persist `AppSettings` atomically into `<output_dir>/settings.json`."""
    settings_path = output_dir / SETTINGS_FILENAME
    return _atomic_write_text(settings_path, settings.model_dump_json(indent=2) + "\n")


def get_channel_dir(output_dir: Path, platform: str, channel_slug: str) -> Path:
    """Return the canonical `<output_dir>/<platform>_<channel_slug>` directory path."""
    safe_platform = sanitize_slug(platform, max_len=30, fallback="unknown").lower()
    safe_slug = sanitize_slug(channel_slug, max_len=60, fallback="channel")
    return output_dir / f"{safe_platform}_{safe_slug}"


def read_archive_ids(archive_path: Path) -> set[str]:
    """Read yt-dlp archive lines (`<extractor> <video_id>`) and return video IDs."""
    if not archive_path.is_file():
        return set()
    ids: set[str] = set()
    for line in archive_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        parts = stripped.split()
        if len(parts) >= 2:
            ids.add(parts[1])
    return ids


def append_archive_id(archive_path: Path, extractor: str, video_id: str) -> None:
    """Append `<extractor> <video_id>` to `archive_path` if `video_id` is not recorded."""
    clean_id = video_id.strip()
    if not clean_id:
        return
    if clean_id in read_archive_ids(archive_path):
        return

    clean_extractor = "_".join(extractor.split()) or "unknown"
    archive_path.parent.mkdir(parents=True, exist_ok=True)

    needs_leading_newline = False
    if archive_path.is_file() and archive_path.stat().st_size > 0:
        existing_text = archive_path.read_text(encoding="utf-8")
        if existing_text and not existing_text.endswith(("\n", "\r")):
            needs_leading_newline = True

    prefix = "\n" if needs_leading_newline else ""
    with archive_path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(f"{prefix}{clean_extractor} {clean_id}\n")


def load_channel_metadata(channel_dir: Path) -> ChannelMetadata | None:
    """Load `<channel_dir>/metadata.json` if present, otherwise return None."""
    meta_path = channel_dir / METADATA_FILENAME
    if not meta_path.is_file():
        return None
    return ChannelMetadata.model_validate_json(meta_path.read_text(encoding="utf-8"))


def save_channel_metadata(channel_dir: Path, metadata: ChannelMetadata) -> Path:
    """Persist `ChannelMetadata` atomically into `<channel_dir>/metadata.json`."""
    meta_path = channel_dir / METADATA_FILENAME
    return _atomic_write_text(meta_path, metadata.model_dump_json(indent=2) + "\n")


def _local_file_exists(videos_dir: Path, local_file: str | None) -> bool:
    if not local_file:
        return False
    candidate = videos_dir / local_file
    return is_path_within_root(candidate, videos_dir) and candidate.is_file()


def _merge_record_fields(prev: VideoRecord, inc: VideoRecord) -> VideoRecord:
    """Overlay non-empty/non-None metadata fields from `inc` onto a copy of `prev`."""
    updates: dict[str, object] = {}
    for field in _STRING_FIELDS:
        val = getattr(inc, field)
        if val:
            updates[field] = val
    for field in _NUMERIC_OPTIONAL_FIELDS:
        val = getattr(inc, field)
        if val is not None:
            updates[field] = val
    if inc.upload_date:
        updates["upload_date"] = inc.upload_date
    updates["error_note"] = inc.error_note
    return prev.model_copy(update=updates)


def _resolve_status_and_file(
    prev: VideoRecord | None,
    inc: VideoRecord | None,
    videos_dir: Path,
    archive_ids: set[str],
    video_id: str,
) -> tuple[DownloadStatus, str | None]:
    if inc is not None and _local_file_exists(videos_dir, inc.local_file):
        return "downloaded", inc.local_file
    if prev is not None and _local_file_exists(videos_dir, prev.local_file):
        return "downloaded", prev.local_file
    if inc is not None and inc.status == "failed":
        return "failed", None
    if video_id in archive_ids:
        return "skipped_archive", None

    source_status: DownloadStatus = inc.status if inc is not None else prev.status  # type: ignore[union-attr]
    if source_status == "downloaded":
        return "metadata_only", None
    return source_status, None


def merge_video_records(
    existing: dict[str, VideoRecord],
    incoming: list[VideoRecord],
    videos_dir: Path,
    archive_ids: set[str],
) -> dict[str, VideoRecord]:
    """Merge incoming video records into `existing` while syncing disk and archive state."""
    merged: dict[str, VideoRecord] = {vid: rec.model_copy(deep=True) for vid, rec in existing.items()}
    seen_incoming: set[str] = set()

    for inc in incoming:
        vid = inc.video_id
        seen_incoming.add(vid)
        prev = merged.get(vid)
        base = _merge_record_fields(prev, inc) if prev is not None else inc.model_copy(deep=True)
        status, local_file = _resolve_status_and_file(prev, inc, videos_dir, archive_ids, vid)
        error_note = "" if status in ("downloaded", "skipped_archive") else base.error_note
        merged[vid] = base.model_copy(
            update={"status": status, "local_file": local_file, "error_note": error_note}
        )

    for vid, prev in list(merged.items()):
        if vid in seen_incoming:
            continue
        status, local_file = _resolve_status_and_file(prev, None, videos_dir, archive_ids, vid)
        error_note = "" if status in ("downloaded", "skipped_archive") else prev.error_note
        if status != prev.status or local_file != prev.local_file or error_note != prev.error_note:
            merged[vid] = prev.model_copy(
                update={"status": status, "local_file": local_file, "error_note": error_note}
            )

    return merged


def list_channels(output_dir: Path) -> list[ChannelSummary]:
    """Scan subdirectories of `output_dir` for channels and summarize them newest-first."""
    if not output_dir.is_dir():
        return []

    summaries: list[ChannelSummary] = []
    for entry in output_dir.iterdir():
        if not entry.is_dir():
            continue
        try:
            meta = load_channel_metadata(entry)
        except (OSError, ValueError):
            continue
        if meta is None:
            continue

        videos = list(meta.videos.values())
        downloaded_videos = sum(1 for v in videos if v.status == "downloaded")
        total_views = sum(v.view_count or 0 for v in videos)
        total_likes = sum(v.like_count or 0 for v in videos)
        excel_exists = (entry / f"{meta.channel_key}.xlsx").is_file() or (
            entry / f"{entry.name}.xlsx"
        ).is_file()

        summaries.append(
            ChannelSummary(
                channel_key=meta.channel_key,
                platform=meta.platform,
                channel_name=meta.channel_name,
                channel_url=meta.channel_url,
                total_videos=len(videos),
                downloaded_videos=downloaded_videos,
                total_views=total_views,
                total_likes=total_likes,
                updated_at=meta.updated_at,
                channel_dir=str(entry),
                excel_exists=excel_exists,
            )
        )

    summaries.sort(key=lambda item: item.updated_at, reverse=True)
    return summaries
