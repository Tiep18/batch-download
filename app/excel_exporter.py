"""Excel workbook exporter for per-channel video metadata and Handle TT-ready queues."""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app.models import ChannelMetadata, ExportTemplate, VideoRecord
from app.naming import extract_hashtags, sanitize_slug

EXCEL_COLUMNS: list[str] = [
    "video_filename",
    "title",
    "description",
    "tag",
    "comment",
    "Link mở file",
    "Ngày đăng",
    "Thời lượng (giây)",
    "Lượt xem",
    "Lượt thích",
    "Lượt bình luận",
    "Chia sẻ",
    "Video ID",
    "Nền tảng",
    "Tên kênh / User",
    "Link gốc",
]

SKIPPED_COLUMNS: list[str] = [
    "Video ID",
    "Tên file",
    "Tiêu đề",
    "Ngày đăng",
    "Trạng thái tải",
    "Lý do bỏ qua",
    "Ghi chú lỗi",
    "Link gốc",
]

_NUMERIC_COLUMN_INDICES = frozenset({8, 9, 10, 11, 12})
_WRAP_COLUMN_INDICES = frozenset({2, 3, 4, 5})
_FILE_LINK_COLUMN_INDEX = 6
_SOURCE_LINK_COLUMN_INDEX = 16
_SKIPPED_LINK_COLUMN_INDEX = 8
_MIN_COL_WIDTH = 12
_MAX_COL_WIDTH = 55
_YOUTUBE_MAX_TITLE_LEN = 100
_YOUTUBE_MAX_TAGS_LEN = 500

_HEADER_FONT = Font(bold=True)
_HEADER_FILL = PatternFill(fill_type="solid", start_color="EEF2F7", end_color="EEF2F7")
_HEADER_ALIGNMENT = Alignment(vertical="center")
_TOP_ALIGNMENT = Alignment(vertical="top")
_WRAP_TOP_ALIGNMENT = Alignment(wrap_text=True, vertical="top")

_INLINE_HASHTAG_RE = re.compile(r"(?<!\S)#[\w\u00C0-\u1EF9]+(?:\.{2,}|…)?")
_TRUNCATED_TAIL_RE = re.compile(r"(?:\.{2,}|…)+\s*$")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


class ExcelLockedError(PermissionError):
    """Raised when the target Excel workbook is locked (e.g. open in Excel on Windows)."""


def _clean_text(value: str | None) -> str:
    if not value:
        return ""
    return ILLEGAL_CHARACTERS_RE.sub("", value)


def _resolve_workbook_stem(metadata: ChannelMetadata) -> str:
    raw = metadata.channel_key.strip() if metadata.channel_key else ""
    if not raw:
        raw = f"{metadata.platform}_{metadata.channel_slug}"
    return sanitize_slug(raw, max_len=100, fallback="channel")


def resolve_export_template(
    channel_template: ExportTemplate | None,
    default_template: ExportTemplate | None,
) -> ExportTemplate:
    """Return per-channel template if set, otherwise fall back to global default or empty template."""
    if channel_template is not None:
        return channel_template
    if default_template is not None:
        return default_template
    return ExportTemplate()


def is_ready_mp4(rec: VideoRecord, max_duration_seconds: int | None = None) -> bool:
    """Return True if the record has a downloaded `.mp4` file within any max duration limit."""
    if not (
        rec.status == "downloaded"
        and bool(rec.local_file)
        and rec.local_file.strip().lower().endswith(".mp4")
    ):
        return False
    if (
        max_duration_seconds is not None
        and rec.duration is not None
        and rec.duration > max_duration_seconds
    ):
        return False
    return True


def _skip_reason(rec: VideoRecord, max_duration_seconds: int | None = None) -> str:
    if rec.status == "downloaded":
        clean_file = (rec.local_file or "").strip()
        suffix = Path(clean_file).suffix.lower()
        if suffix == ".mp4":
            if (
                max_duration_seconds is not None
                and rec.duration is not None
                and rec.duration > max_duration_seconds
            ):
                return f"Vượt thời lượng tối đa ({rec.duration}s > {max_duration_seconds}s)"
        elif suffix:
            return f"Không phải file video .mp4 ({suffix})"
        else:
            return "Thiếu tên file video .mp4"
        return "Không đủ điều kiện xuất"
    if rec.status == "metadata_only":
        return "Chưa tải video (metadata_only)"
    if rec.status == "skipped_archive":
        return "Đã bỏ qua theo archive (chưa có file trong lần quét)"
    return "Tải video thất bại"


def _sorted_ready_records(
    metadata: ChannelMetadata,
    max_duration_seconds: int | None = None,
) -> list[VideoRecord]:
    ready = [
        rec
        for rec in metadata.videos.values()
        if is_ready_mp4(rec, max_duration_seconds=max_duration_seconds)
    ]
    # Oldest -> newest so episodic content (Part 1, Part 2, ...) queues in chronological order.
    ready.sort(key=lambda rec: (0 if rec.upload_date else 1, rec.upload_date or "", rec.video_id))
    return ready


def _sorted_skipped_records(
    metadata: ChannelMetadata,
    max_duration_seconds: int | None = None,
) -> list[VideoRecord]:
    skipped = [
        rec
        for rec in metadata.videos.values()
        if not is_ready_mp4(rec, max_duration_seconds=max_duration_seconds)
    ]
    skipped.sort(key=lambda rec: rec.video_id)
    skipped.sort(key=lambda rec: rec.upload_date or "", reverse=True)
    return skipped


def _strip_hashtags(text: str) -> str:
    without_tags = _INLINE_HASHTAG_RE.sub("", text)
    lines = [re.sub(r"[ \t]{2,}", " ", line).strip() for line in without_tags.splitlines()]
    non_empty = [line for line in lines if line]
    return "\n".join(non_empty).strip()


def _split_tag_tokens(raw_tags: str) -> list[str]:
    tokens: list[str] = []
    for chunk in raw_tags.split(","):
        stripped_chunk = chunk.strip()
        if not stripped_chunk:
            continue
        if "#" in stripped_chunk and re.search(r"(?:^|\s)#", stripped_chunk):
            parts = re.split(r"\s+(?=#)", stripped_chunk)
        else:
            parts = [stripped_chunk]
        for part in parts:
            cleaned = part.strip().lstrip("#").strip()
            if cleaned:
                tokens.append(cleaned)
    return tokens


def _fit_youtube_tags(raw_tags: str) -> str:
    tokens = _split_tag_tokens(raw_tags)
    selected: list[str] = []
    seen: set[str] = set()
    used = 0
    for tag in tokens:
        if "<" in tag or ">" in tag:
            continue
        key = tag.casefold()
        if key in seen:
            continue
        piece_len = len(tag) + 2 if any(ch.isspace() for ch in tag) else len(tag)
        added_len = piece_len if not selected else piece_len + 2
        if used + added_len > _YOUTUBE_MAX_TAGS_LEN:
            break
        seen.add(key)
        selected.append(tag)
        used += added_len
    return ", ".join(selected)


def _derive_short_title(clean_body: str, fallback_title: str) -> str:
    candidate = clean_body or _TRUNCATED_TAIL_RE.sub("", fallback_title).strip()
    if len(candidate) <= _YOUTUBE_MAX_TITLE_LEN:
        return candidate
    first_line = next((line.strip() for line in candidate.splitlines() if line.strip()), candidate)
    sentences = _SENTENCE_SPLIT_RE.split(first_line)
    lead = sentences[0].strip() if sentences else first_line
    if 0 < len(lead) <= _YOUTUBE_MAX_TITLE_LEN:
        return lead
    prefix = first_line[: _YOUTUBE_MAX_TITLE_LEN - 1]
    if " " in prefix:
        word_cut = prefix.rsplit(" ", 1)[0].strip()
        if word_cut:
            return f"{word_cut}…"
    return f"{prefix.strip()}…"


def build_handle_tt_fields(
    rec: VideoRecord,
    template: ExportTemplate | None = None,
) -> tuple[str, str, str]:
    """Build clean `(title, description, tag)` columns compatible with Handle TT."""
    raw_desc = _clean_text(rec.description).strip()
    raw_title = _clean_text(rec.title).strip()
    raw_hashtags = (
        extract_hashtags("", raw_desc)
        if raw_desc
        else extract_hashtags(raw_title, "") or _clean_text(rec.hashtags)
    )
    if not raw_hashtags and raw_title:
        raw_hashtags = extract_hashtags(raw_title, "")

    extra_tags = _clean_text(template.extra_tags).strip() if template is not None else ""
    combined_tags = ", ".join(part for part in (raw_hashtags, extra_tags) if part)
    tag_text = _fit_youtube_tags(combined_tags)

    clean_desc = _strip_hashtags(raw_desc)
    clean_title = _strip_hashtags(raw_title)
    body = clean_desc or _TRUNCATED_TAIL_RE.sub("", clean_title).strip()
    suffix = _clean_text(template.description_suffix).strip() if template is not None else ""

    if not body:
        fallback = tag_text.split(",")[0].strip() if tag_text else (rec.video_id or "Video")
        return fallback[:_YOUTUBE_MAX_TITLE_LEN], suffix, tag_text

    if len(body) <= _YOUTUBE_MAX_TITLE_LEN:
        return body, suffix, tag_text

    derived_title = _derive_short_title(body, clean_title)
    description = f"{body}\n\n{suffix}" if suffix else body
    return derived_title, description, tag_text


def _apply_column_widths(ws: Worksheet, min_width: int = _MIN_COL_WIDTH, max_width: int = _MAX_COL_WIDTH) -> None:
    for col_cells in ws.columns:
        col_letter = get_column_letter(col_cells[0].column)
        longest = 0
        for cell in col_cells:
            val = cell.value
            if val is None:
                continue
            text = str(val)
            line_max = max((len(line) for line in text.splitlines()), default=0)
            if line_max > longest:
                longest = line_max
        width = max(min_width, min(max_width, longest + 3))
        ws.column_dimensions[col_letter].width = width


def _write_videos_sheet(
    ws: Worksheet,
    records: list[VideoRecord],
    template: ExportTemplate | None = None,
) -> None:
    ws.title = "Videos"
    ws.append(EXCEL_COLUMNS)
    for cell in ws[1]:
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = _HEADER_ALIGNMENT

    ws.freeze_panes = "A2"
    default_comment = _clean_text(template.default_comment).strip() if template is not None else ""

    for row_idx, rec in enumerate(records, start=2):
        local_file = _clean_text(rec.local_file).strip()
        file_link_target = f"videos/{local_file.lstrip('/')}" if local_file else None
        source_url = _clean_text(rec.webpage_url)
        title, description, tag = build_handle_tt_fields(rec, template=template)

        row_values: list[Any] = [
            local_file or None,
            title,
            description,
            tag,
            default_comment,
            file_link_target,
            _clean_text(rec.upload_date) or None,
            rec.duration,
            rec.view_count,
            rec.like_count,
            rec.comment_count,
            rec.repost_count,
            _clean_text(rec.video_id),
            _clean_text(rec.platform),
            _clean_text(rec.channel_name),
            source_url or None,
        ]

        for col_idx, value in enumerate(row_values, start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            if isinstance(value, str) and value.startswith("="):
                cell.data_type = "s"

            if col_idx in _NUMERIC_COLUMN_INDICES:
                cell.number_format = "#,##0"
            elif col_idx == _FILE_LINK_COLUMN_INDEX and file_link_target:
                cell.hyperlink = file_link_target
                cell.style = "Hyperlink"
            elif col_idx == _SOURCE_LINK_COLUMN_INDEX and source_url:
                cell.hyperlink = source_url
                cell.style = "Hyperlink"

            if col_idx in _WRAP_COLUMN_INDICES:
                cell.alignment = _WRAP_TOP_ALIGNMENT
            else:
                cell.alignment = _TOP_ALIGNMENT

    last_col = get_column_letter(len(EXCEL_COLUMNS))
    ws.auto_filter.ref = f"A1:{last_col}{max(1, ws.max_row)}"
    _apply_column_widths(ws)


def _write_skipped_sheet(
    ws: Worksheet,
    records: list[VideoRecord],
    max_duration_seconds: int | None = None,
) -> None:
    ws.append(SKIPPED_COLUMNS)
    for cell in ws[1]:
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = _HEADER_ALIGNMENT

    ws.freeze_panes = "A2"

    for row_idx, rec in enumerate(records, start=2):
        source_url = _clean_text(rec.webpage_url)
        row_values: list[Any] = [
            _clean_text(rec.video_id),
            _clean_text(rec.local_file) or None,
            _clean_text(rec.title),
            _clean_text(rec.upload_date) or None,
            rec.status,
            _skip_reason(rec, max_duration_seconds=max_duration_seconds),
            _clean_text(rec.error_note),
            source_url or None,
        ]

        for col_idx, value in enumerate(row_values, start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            if isinstance(value, str) and value.startswith("="):
                cell.data_type = "s"
            if col_idx == _SKIPPED_LINK_COLUMN_INDEX and source_url:
                cell.hyperlink = source_url
                cell.style = "Hyperlink"
            cell.alignment = _TOP_ALIGNMENT

    last_col = get_column_letter(len(SKIPPED_COLUMNS))
    ws.auto_filter.ref = f"A1:{last_col}{max(1, ws.max_row)}"
    _apply_column_widths(ws)


def _write_summary_sheet(
    ws: Worksheet,
    metadata: ChannelMetadata,
    all_records: list[VideoRecord],
    ready_count: int,
    skipped_count: int,
) -> None:
    downloaded_count = sum(1 for rec in all_records if rec.status == "downloaded")
    total_views = sum(rec.view_count or 0 for rec in all_records)
    total_likes = sum(rec.like_count or 0 for rec in all_records)

    rows: list[tuple[str, Any, bool]] = [
        ("Tên kênh / User", _clean_text(metadata.channel_name), False),
        ("Nền tảng", _clean_text(metadata.platform), False),
        ("URL kênh gốc", _clean_text(metadata.channel_url), False),
        ("Tổng số video đã quét", len(all_records), True),
        ("Số video đã tải", downloaded_count, True),
        ("Số video .mp4 sẵn sàng (Handle TT)", ready_count, True),
        ("Số mục bỏ qua / chưa tải", skipped_count, True),
        ("Tổng lượt xem", total_views, True),
        ("Tổng lượt thích", total_likes, True),
        ("Thời điểm cập nhật gần nhất", _clean_text(metadata.updated_at), False),
    ]

    for row_idx, (label, value, is_numeric) in enumerate(rows, start=1):
        label_cell = ws.cell(row=row_idx, column=1, value=label)
        label_cell.font = _HEADER_FONT
        label_cell.fill = _HEADER_FILL

        val_cell = ws.cell(row=row_idx, column=2, value=value)
        if isinstance(value, str) and value.startswith("="):
            val_cell.data_type = "s"
        if is_numeric:
            val_cell.number_format = "#,##0"
        elif label == "URL kênh gốc" and value:
            val_cell.hyperlink = str(value)
            val_cell.style = "Hyperlink"

    _apply_column_widths(ws, min_width=18, max_width=65)


def export_channel_excel(
    channel_dir: Path,
    metadata: ChannelMetadata,
    default_template: ExportTemplate | None = None,
) -> Path:
    """Export `metadata` into `<channel_dir>/<channel_key>.xlsx` atomically."""
    channel_dir.mkdir(parents=True, exist_ok=True)
    stem = _resolve_workbook_stem(metadata)
    xlsx_path = channel_dir / f"{stem}.xlsx"

    effective_template = resolve_export_template(metadata.export_template, default_template)
    all_records = list(metadata.videos.values())
    ready_records = _sorted_ready_records(
        metadata,
        max_duration_seconds=effective_template.max_duration_seconds,
    )
    skipped_records = _sorted_skipped_records(
        metadata,
        max_duration_seconds=effective_template.max_duration_seconds,
    )

    wb = openpyxl.Workbook()
    _write_videos_sheet(wb.active, ready_records, template=effective_template)
    skipped_ws = wb.create_sheet(title="Skipped")
    _write_skipped_sheet(
        skipped_ws,
        skipped_records,
        max_duration_seconds=effective_template.max_duration_seconds,
    )
    summary_ws = wb.create_sheet(title="Summary")
    _write_summary_sheet(summary_ws, metadata, all_records, len(ready_records), len(skipped_records))

    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{stem}.",
        suffix=".xlsx.tmp",
        dir=str(channel_dir),
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        wb.save(tmp_path)
        os.replace(tmp_path, xlsx_path)
    except PermissionError as exc:
        raise ExcelLockedError(
            f"Cannot overwrite '{xlsx_path.name}'; close the file in Excel and retry."
        ) from exc
    finally:
        tmp_path.unlink(missing_ok=True)

    return xlsx_path
