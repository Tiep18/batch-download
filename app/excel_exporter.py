"""Excel workbook exporter for per-channel video metadata and summaries."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from app.models import ChannelMetadata, VideoRecord
from app.naming import sanitize_slug

EXCEL_COLUMNS: list[str] = [
    "Video ID",
    "Tên file video",
    "Link mở file",
    "Tiêu đề",
    "Mô tả / Caption",
    "Hashtags",
    "Ngày đăng",
    "Thời lượng (giây)",
    "Lượt xem",
    "Lượt thích",
    "Bình luận",
    "Chia sẻ",
    "Nền tảng",
    "Tên kênh / User",
    "Link gốc",
    "Trạng thái tải",
    "Ghi chú lỗi",
    "Thời điểm quét",
]

_NUMERIC_COLUMN_INDICES = frozenset({8, 9, 10, 11, 12})
_DESCRIPTION_COLUMN_INDEX = 5
_FILE_LINK_COLUMN_INDEX = 3
_SOURCE_LINK_COLUMN_INDEX = 15
_MIN_COL_WIDTH = 12
_MAX_COL_WIDTH = 55

_HEADER_FONT = Font(bold=True)
_HEADER_FILL = PatternFill(fill_type="solid", start_color="EEF2F7", end_color="EEF2F7")
_HEADER_ALIGNMENT = Alignment(vertical="center")
_TOP_ALIGNMENT = Alignment(vertical="top")
_WRAP_TOP_ALIGNMENT = Alignment(wrap_text=True, vertical="top")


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


def _sorted_records(metadata: ChannelMetadata) -> list[VideoRecord]:
    records = sorted(metadata.videos.values(), key=lambda rec: rec.video_id)
    records.sort(key=lambda rec: rec.upload_date or "", reverse=True)
    return records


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


def _write_videos_sheet(ws: Worksheet, records: list[VideoRecord]) -> None:
    ws.title = "Videos"
    ws.append(EXCEL_COLUMNS)
    for cell in ws[1]:
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = _HEADER_ALIGNMENT

    ws.freeze_panes = "A2"

    for row_idx, rec in enumerate(records, start=2):
        local_file = _clean_text(rec.local_file)
        file_link_target = f"videos/{local_file.lstrip('/')}" if local_file else None
        source_url = _clean_text(rec.webpage_url)

        row_values: list[Any] = [
            _clean_text(rec.video_id),
            local_file or None,
            file_link_target,
            _clean_text(rec.title),
            _clean_text(rec.description),
            _clean_text(rec.hashtags),
            _clean_text(rec.upload_date) or None,
            rec.duration,
            rec.view_count,
            rec.like_count,
            rec.comment_count,
            rec.repost_count,
            _clean_text(rec.platform),
            _clean_text(rec.channel_name),
            source_url or None,
            rec.status,
            _clean_text(rec.error_note),
            _clean_text(rec.scraped_at),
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

            if col_idx == _DESCRIPTION_COLUMN_INDEX:
                cell.alignment = _WRAP_TOP_ALIGNMENT
            else:
                cell.alignment = _TOP_ALIGNMENT

    last_col = get_column_letter(len(EXCEL_COLUMNS))
    ws.auto_filter.ref = f"A1:{last_col}{max(1, ws.max_row)}"
    _apply_column_widths(ws)


def _write_summary_sheet(ws: Worksheet, metadata: ChannelMetadata, records: list[VideoRecord]) -> None:
    downloaded_count = sum(1 for rec in records if rec.status == "downloaded")
    total_views = sum(rec.view_count or 0 for rec in records)
    total_likes = sum(rec.like_count or 0 for rec in records)

    rows: list[tuple[str, Any, bool]] = [
        ("Tên kênh / User", _clean_text(metadata.channel_name), False),
        ("Nền tảng", _clean_text(metadata.platform), False),
        ("URL kênh gốc", _clean_text(metadata.channel_url), False),
        ("Tổng số video đã quét", len(records), True),
        ("Số video đã tải", downloaded_count, True),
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


def export_channel_excel(channel_dir: Path, metadata: ChannelMetadata) -> Path:
    """Export `metadata` into `<channel_dir>/<channel_key>.xlsx` atomically."""
    channel_dir.mkdir(parents=True, exist_ok=True)
    stem = _resolve_workbook_stem(metadata)
    xlsx_path = channel_dir / f"{stem}.xlsx"
    tmp_path = channel_dir / f"{stem}.xlsx.tmp"

    records = _sorted_records(metadata)
    wb = openpyxl.Workbook()
    _write_videos_sheet(wb.active, records)
    summary_ws = wb.create_sheet(title="Summary")
    _write_summary_sheet(summary_ws, metadata, records)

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
