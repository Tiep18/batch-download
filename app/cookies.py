"""Local Netscape cookies.txt storage and browser/file cookie inspection."""

from __future__ import annotations

import http.cookiejar
import time
from collections.abc import Iterable
from pathlib import Path

import yt_dlp.cookies

from app.models import BrowserName, CookieCheckResult
from app.naming import is_path_within_root, sanitize_slug

TARGET_COOKIE_DOMAINS: tuple[str, ...] = (
    "tiktok.com",
    "instagram.com",
    "facebook.com",
    "youtube.com",
)


def _empty_domain_counts() -> dict[str, int]:
    return {domain: 0 for domain in TARGET_COOKIE_DOMAINS}


def _sanitize_cookie_filename(filename: str) -> str:
    raw = (filename or "").replace("\\", "/").strip()
    basename = Path(raw).name if raw else ""
    if not basename or basename in {".", ".."}:
        return "cookies.txt"

    parsed = Path(basename)
    stem = sanitize_slug(parsed.stem, max_len=64, fallback="cookies")
    if not parsed.suffix:
        return f"{stem}.txt"

    ext = sanitize_slug(parsed.suffix.lstrip("."), max_len=10, fallback="txt").lower()
    return f"{stem}.{ext}"


def save_uploaded_cookies(content: bytes, secrets_dir: Path, filename: str = "cookies.txt") -> Path:
    """Safely save uploaded cookies.txt bytes inside secrets_dir without path traversal."""
    resolved_dir = secrets_dir.resolve()
    resolved_dir.mkdir(parents=True, exist_ok=True)

    safe_name = _sanitize_cookie_filename(filename)
    target = (resolved_dir / safe_name).resolve()
    if not is_path_within_root(target, resolved_dir) or target.parent != resolved_dir:
        raise ValueError("Invalid cookies filename path.")

    target.write_bytes(content)
    return target


def _match_target_domain(cookie_domain: str) -> str | None:
    normalized = cookie_domain.strip().lower().lstrip(".")
    for target in TARGET_COOKIE_DOMAINS:
        if normalized == target or normalized.endswith(f".{target}"):
            return target
    return None


def _is_cookie_active(expires: int | None, now: float) -> bool:
    return expires is None or expires == 0 or expires > now


def _count_domain_cookies(
    entries: Iterable[tuple[str, int | None]],
    now: float | None = None,
) -> dict[str, int]:
    current_time = time.time() if now is None else now
    counts = _empty_domain_counts()
    for domain, expires in entries:
        matched = _match_target_domain(domain)
        if matched is not None and _is_cookie_active(expires, current_time):
            counts[matched] += 1
    return counts


def _parse_netscape_lines(path: Path) -> list[tuple[str, int | None]]:
    """Fallback Netscape cookies.txt parser tolerant of missing headers or flag mismatches."""
    entries: list[tuple[str, int | None]] = []
    text = path.read_text(encoding="utf-8", errors="replace")
    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r\n")
        if line.startswith("#HttpOnly_"):
            line = line[len("#HttpOnly_") :]
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "$")):
            continue

        parts = line.split("\t")
        if len(parts) < 6:
            continue

        domain = parts[0].strip()
        expires_raw = parts[4].strip()
        if not domain:
            continue

        if expires_raw == "":
            expires: int | None = None
        else:
            try:
                expires = int(float(expires_raw))
            except ValueError:
                continue

        entries.append((domain, expires))
    return entries


def _build_cookie_check_result(counts: dict[str, int], source_label: str) -> CookieCheckResult:
    total = sum(counts.values())
    if total == 0:
        return CookieCheckResult(
            ok=False,
            message=(
                f"Không tìm thấy cookie còn hạn cho TikTok, Instagram, Facebook hoặc YouTube "
                f"từ {source_label}."
            ),
            domain_counts=counts,
        )

    summary = ", ".join(f"{domain}: {count}" for domain, count in counts.items() if count > 0)
    return CookieCheckResult(
        ok=True,
        message=f"Đã kiểm tra cookies cục bộ từ {source_label} ({summary}).",
        domain_counts=counts,
    )


def check_cookies_file(path: Path) -> CookieCheckResult:
    """Inspect a local Netscape cookies.txt file without making any network requests."""
    if not path.exists() or not path.is_file():
        return CookieCheckResult(
            ok=False,
            message=f"Không tìm thấy file cookies: {path}",
            domain_counts=_empty_domain_counts(),
        )

    jar = http.cookiejar.MozillaCookieJar(str(path))
    try:
        try:
            jar.load(ignore_discard=True, ignore_expires=True)
            entries: Iterable[tuple[str, int | None]] = [(c.domain, c.expires) for c in jar]
        except (http.cookiejar.LoadError, ValueError, UnicodeDecodeError):
            entries = _parse_netscape_lines(path)
    except OSError as exc:
        return CookieCheckResult(
            ok=False,
            message=f"Không thể đọc file cookies {path}: {exc}",
            domain_counts=_empty_domain_counts(),
        )

    counts = _count_domain_cookies(entries)
    return _build_cookie_check_result(counts, "file cookies.txt")


def _load_browser_cookie_jar(browser: BrowserName) -> http.cookiejar.CookieJar:
    """Load cookies locally from a browser profile via yt-dlp without HTTP requests."""
    return yt_dlp.cookies.extract_cookies_from_browser(browser)


def check_browser_cookies(browser: BrowserName) -> CookieCheckResult:
    """Inspect local browser cookies and return Vietnamese fallback guidance on Windows errors."""
    try:
        jar = _load_browser_cookie_jar(browser)
    except Exception as exc:
        err = str(exc).lower()
        if any(token in err for token in ("dpapi", "app-bound", "decrypt")):
            message = (
                f"Không thể giải mã cookies từ trình duyệt {browser} do cơ chế mã hóa "
                f"DPAPI / App-Bound Encryption trên Windows. Vui lòng đóng trình duyệt hoặc "
                f"xuất file cookies.txt để tải lên."
            )
        elif any(token in err for token in ("lock", "permission", "sqlite", "used by another", "could not copy")):
            message = (
                f"Không thể đọc cookies từ trình duyệt {browser} do cơ sở dữ liệu SQLite đang bị khóa. "
                f"Vui lòng đóng trình duyệt {browser} rồi thử lại, hoặc xuất file cookies.txt để tải lên."
            )
        else:
            message = (
                f"Không thể đọc cookies từ trình duyệt {browser}: {exc}. "
                f"Vui lòng đóng trình duyệt rồi thử lại hoặc xuất file cookies.txt để tải lên."
            )
        return CookieCheckResult(
            ok=False,
            message=message,
            domain_counts=_empty_domain_counts(),
        )

    counts = _count_domain_cookies((c.domain, c.expires) for c in jar)
    return _build_cookie_check_result(counts, f"trình duyệt {browser}")
