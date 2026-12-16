"""Windows-safe naming, platform normalization, hashtag extraction, and path guard utilities."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

_PLATFORM_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("youtube", ("youtube", "youtu.be")),
    ("tiktok", ("tiktok",)),
    ("instagram", ("instagram", "instagr.am")),
    ("facebook", ("facebook", "fb.watch", "fb.com")),
)

_WINDOWS_RESERVED_CHARS_RE = re.compile(r'[<>:"/\\|?*]')
_WHITESPACE_OR_SEP_RE = re.compile(r"[\s]+")
_MULTI_UNDERSCORE_RE = re.compile(r"_+")
_HASHTAG_RE = re.compile(r"#[\w\u00C0-\u1EF9]+")
_TRUNCATED_HASHTAG_TAIL_RE = re.compile(r"(?:^|\s)#[\w\u00C0-\u1EF9]*(?:\.{2,}|…)+\s*$")
_GENERIC_URL_SEGMENTS = frozenset(
    {"shorts", "videos", "reels", "posts", "featured", "streams", "live", "playlists", "about"}
)
_WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


def normalize_platform(extractor_key: str | None, url: str = "") -> str:
    """Map yt-dlp extractor keys and URLs to a canonical lowercase platform name."""
    candidates: list[str] = []
    if extractor_key:
        candidates.append(extractor_key.strip().lower())
    if url:
        parsed = urlparse(url.strip())
        if parsed.netloc:
            candidates.append(parsed.netloc.lower())
        else:
            candidates.append(url.strip().lower())

    for candidate in candidates:
        for platform, keywords in _PLATFORM_KEYWORDS:
            if any(keyword in candidate for keyword in keywords):
                return platform

    if extractor_key:
        base = extractor_key.split(":", 1)[0].strip().lower()
        if base:
            return sanitize_slug(base, max_len=30, fallback="unknown")
    return "unknown"


def _is_allowed_slug_char(ch: str) -> bool:
    if ch in "._-":
        return True
    cat = unicodedata.category(ch)
    # Keep Unicode letters and numbers; exclude symbols (So/emoji), control chars (Cc), etc.
    return cat[0] in ("L", "N")


def sanitize_slug(
    text: str,
    max_len: int = 80,
    fallback: str = "item",
    strip_chars: str = "._- ",
    collapse_underscores: bool = True,
) -> str:
    """Produce a Windows-safe slug without reserved chars, control chars, or emojis."""
    if not text:
        return fallback[:max_len] if max_len > 0 else fallback

    text = unicodedata.normalize("NFC", text)

    cleaned = _WINDOWS_RESERVED_CHARS_RE.sub(" ", text)
    filtered_chars: list[str] = []
    for ch in cleaned:
        if ch.isspace():
            filtered_chars.append(" ")
        elif unicodedata.category(ch).startswith("C"):
            filtered_chars.append(" ")
        elif _is_allowed_slug_char(ch):
            filtered_chars.append(ch)
        else:
            filtered_chars.append(" ")

    normalized = _WHITESPACE_OR_SEP_RE.sub("_", "".join(filtered_chars))
    if collapse_underscores:
        normalized = _MULTI_UNDERSCORE_RE.sub("_", normalized)
    normalized = normalized.strip(strip_chars)

    if max_len > 0 and len(normalized) > max_len:
        normalized = normalized[:max_len].strip(strip_chars)

    if not normalized or not normalized.strip("._- "):
        return fallback[:max_len] if max_len > 0 else fallback

    stem = normalized.split(".", 1)[0].upper()
    if stem in _WINDOWS_RESERVED_NAMES:
        suffix = "_item"
        if max_len <= 0:
            normalized = f"{normalized}{suffix}"
        elif max_len > len(suffix):
            normalized = f"{normalized[: max_len - len(suffix)]}{suffix}"
        else:
            normalized = fallback[:max_len]

    return normalized


def build_channel_slug(info: dict[str, Any], url: str) -> str:
    """Choose a stable channel slug from extractor metadata or URL path."""
    candidates: list[str] = []
    for key in ("uploader_id", "channel_id", "uploader"):
        val = info.get(key)
        if isinstance(val, str) and val.strip():
            candidates.append(val.strip())

    parsed = urlparse(url.strip()) if url else None
    if parsed and parsed.path:
        segments = [seg for seg in parsed.path.split("/") if seg]
        if segments:
            chosen = segments[-1]
            if chosen.lower() in _GENERIC_URL_SEGMENTS and len(segments) >= 2:
                chosen = segments[-2]
            candidates.append(chosen)

    for raw in candidates:
        stripped = raw.lstrip("@").strip()
        if not stripped:
            continue
        slug = sanitize_slug(stripped, max_len=60, fallback="")
        if slug:
            return slug

    return "channel"


def _normalize_upload_date(upload_date_raw: str | None) -> str:
    if not upload_date_raw:
        return "unknown"
    digits = re.sub(r"\D", "", upload_date_raw.strip())
    if len(digits) == 8:
        return digits
    cleaned = sanitize_slug(upload_date_raw.strip(), max_len=16, fallback="unknown")
    return cleaned or "unknown"


def build_video_filename(
    upload_date_raw: str | None,
    video_id: str,
    title: str,
    ext: str = "mp4",
) -> str:
    """Build `<YYYYMMDD>_<video_id>_<short_title_slug>.<ext>` safe for Windows."""
    date_part = _normalize_upload_date(upload_date_raw)
    id_part = sanitize_slug(
        video_id,
        max_len=64,
        fallback="id",
        strip_chars=". ",
        collapse_underscores=False,
    )
    title_slug = sanitize_slug(title, max_len=50, fallback="video")
    ext_part = sanitize_slug(ext.lstrip("."), max_len=10, fallback="mp4").lower()
    return f"{date_part}_{id_part}_{title_slug}.{ext_part}"


def extract_hashtags(title: str, description: str) -> str:
    """Extract unique hashtags from title and description preserving first-seen order."""
    seen: set[str] = set()
    ordered: list[str] = []
    clean_title = _TRUNCATED_HASHTAG_TAIL_RE.sub("", unicodedata.normalize("NFC", title or ""))
    clean_desc = _TRUNCATED_HASHTAG_TAIL_RE.sub("", unicodedata.normalize("NFC", description or ""))
    combined = f"{clean_title}\n{clean_desc}"
    for match in _HASHTAG_RE.finditer(combined):
        tag = match.group(0)
        key = tag.lower()
        if key not in seen:
            seen.add(key)
            ordered.append(tag)
    return ", ".join(ordered)


def is_path_within_root(target: Path, root: Path) -> bool:
    """Return True if resolved target lies inside (or equals) resolved root."""
    try:
        resolved_target = target.resolve()
        resolved_root = root.resolve()
        resolved_target.relative_to(resolved_root)
        return True
    except (ValueError, OSError):
        return False
