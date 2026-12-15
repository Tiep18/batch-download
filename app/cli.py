"""Command-line interface sharing the core YtDlpService engine."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, get_args

from app.models import BrowserName, CookieSource, JobMode, QualityPreset, YoutubeScope
from app.ytdlp_service import ChannelProcessResult, YtDlpService, classify_ytdlp_error


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser matching spec section 5.5 flags."""
    parser = argparse.ArgumentParser(
        prog="python -m app.cli",
        description="Social Batch Downloader CLI (TikTok & YouTube)",
    )
    parser.add_argument(
        "--url",
        action="append",
        default=[],
        help="Channel or profile URL (can be passed multiple times).",
    )
    parser.add_argument(
        "--urls-file",
        default=None,
        help="Path to text file containing channel URLs (one per line, # for comments).",
    )
    parser.add_argument(
        "--mode",
        choices=get_args(JobMode),
        default="metadata",
        help="Execution mode: metadata only or download videos (default: metadata).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of matching videos to process per channel.",
    )
    parser.add_argument(
        "--date-from",
        default=None,
        help="Start upload date filter (YYYY-MM-DD).",
    )
    parser.add_argument(
        "--date-to",
        default=None,
        help="End upload date filter (YYYY-MM-DD).",
    )
    parser.add_argument(
        "--youtube-scope",
        choices=get_args(YoutubeScope),
        default="shorts",
        help="YouTube channel scope: shorts or all (default: shorts).",
    )
    parser.add_argument(
        "--quality",
        choices=get_args(QualityPreset),
        default="1080p",
        help="Video quality preset (default: 1080p).",
    )
    parser.add_argument(
        "--cookies-file",
        default=None,
        help="Path to Netscape cookies.txt file.",
    )
    parser.add_argument(
        "--cookies-browser",
        choices=get_args(BrowserName),
        default=None,
        help="Browser name to load cookies from.",
    )
    parser.add_argument(
        "--sleep-min",
        type=float,
        default=2.0,
        help="Minimum sleep seconds between downloads (default: 2.0).",
    )
    parser.add_argument(
        "--sleep-max",
        type=float,
        default=5.0,
        help="Maximum sleep seconds between downloads (default: 5.0).",
    )
    parser.add_argument(
        "--output-dir",
        default="output",
        help="Root output directory (default: output).",
    )
    return parser


def _collect_urls(cli_urls: list[str], urls_file: str | None) -> list[str]:
    raw_urls = list(cli_urls)
    if urls_file:
        path = Path(urls_file)
        content = path.read_text(encoding="utf-8-sig")
        for line in content.splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                raw_urls.append(stripped)

    deduped: list[str] = []
    seen: set[str] = set()
    for item in raw_urls:
        cleaned = item.strip()
        if cleaned and not cleaned.startswith("#") and cleaned not in seen:
            seen.add(cleaned)
            deduped.append(cleaned)
    return deduped


def _resolve_cookies(
    cookies_file: str | None,
    cookies_browser: BrowserName | None,
) -> tuple[CookieSource, str | None, BrowserName | None]:
    cleaned_file = cookies_file.strip() if cookies_file and cookies_file.strip() else None
    if cleaned_file and cookies_browser:
        raise ValueError("Chỉ được chọn một trong hai: --cookies-file hoặc --cookies-browser.")
    if cleaned_file:
        return "file", cleaned_file, None
    if cookies_browser:
        return "browser", None, cookies_browser
    return "none", None, None


def _handle_service_event(payload: dict[str, Any]) -> None:
    event_type = payload.get("type")
    if event_type == "video_metadata":
        idx = payload.get("index", "")
        total = payload.get("total")
        progress = f"{idx}/{total}" if total else str(idx)
        print(f"  [metadata {progress}] {payload.get('video_id', '')}: {payload.get('title', '')}")
    elif event_type == "video_start":
        idx = payload.get("index", "")
        total = payload.get("total")
        progress = f"{idx}/{total}" if total else str(idx)
        print(f"  [download {progress}] {payload.get('video_id', '')}: {payload.get('title', '')}")
    elif event_type == "video_done" and payload.get("status") == "failed":
        err = payload.get("error_note") or "Lỗi xử lý video."
        print(f"  [error] Video {payload.get('video_id', '')}: {err}", file=sys.stderr)


def _report_channel_result(res: ChannelProcessResult) -> bool:
    print(
        f"  Hoàn tất {res.channel_key}: {res.succeeded} thành công, "
        f"{res.skipped} bỏ qua, {res.failed} lỗi (thư mục: {res.channel_dir})."
    )
    channel_has_error = res.failed > 0
    if res.excel_error:
        print(f"  [warning] {res.excel_error}", file=sys.stderr)
        channel_has_error = True
    return channel_has_error


def run_cli(argv: list[str] | None = None, service: YtDlpService | None = None) -> int:
    """Parse CLI arguments, execute batch channel processing, and return exit code (0 or 1)."""
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        urls = _collect_urls(args.url, args.urls_file)
    except OSError as exc:
        print(f"Lỗi đọc file URL ({args.urls_file}): {exc}", file=sys.stderr)
        return 1

    if not urls:
        print("Lỗi: Vui lòng cung cấp ít nhất một URL qua --url hoặc --urls-file.", file=sys.stderr)
        return 1

    try:
        cookie_source, cookies_file, cookies_browser = _resolve_cookies(
            args.cookies_file, args.cookies_browser
        )
    except ValueError as exc:
        print(f"Lỗi cấu hình cookies: {exc}", file=sys.stderr)
        return 1

    if args.sleep_min < 0 or args.sleep_max < 0:
        print("Lỗi: --sleep-min và --sleep-max không được âm.", file=sys.stderr)
        return 1

    engine = service or YtDlpService()
    output_dir = Path(args.output_dir)
    total = len(urls)
    has_error = False

    for idx, url in enumerate(urls, start=1):
        print(f"[{idx}/{total}] Đang xử lý: {url}")
        try:
            res = engine.process_channel(
                url,
                output_dir=output_dir,
                mode=args.mode,
                limit=args.limit,
                date_from=args.date_from,
                date_to=args.date_to,
                youtube_scope=args.youtube_scope,
                quality=args.quality,
                sleep_min=args.sleep_min,
                sleep_max=args.sleep_max,
                cookie_source=cookie_source,
                cookies_file=cookies_file,
                cookies_browser=cookies_browser,
                on_event=_handle_service_event,
            )
        except Exception as exc:
            friendly = classify_ytdlp_error(exc)
            print(f"[{idx}/{total}] Lỗi kênh {url}: {friendly}", file=sys.stderr)
            has_error = True
            continue

        if _report_channel_result(res):
            has_error = True

    return 1 if has_error else 0


if __name__ == "__main__":
    raise SystemExit(run_cli())
