from pathlib import Path

import openpyxl
import pytest

from app.excel_exporter import EXCEL_COLUMNS, ExcelLockedError, export_channel_excel
from app.models import ChannelMetadata, VideoRecord


def test_export_excel_creates_videos_and_summary_sheets_with_hyperlinks(tmp_path: Path):
    cdir = tmp_path / "tiktok_shop"
    (cdir / "videos").mkdir(parents=True)
    meta = ChannelMetadata(
        channel_key="tiktok_shop",
        platform="tiktok",
        channel_slug="shop",
        channel_name="Shop A",
        channel_url="https://tiktok.com/@shop",
        updated_at="2026-12-15 21:00:00",
        videos={
            "v1": VideoRecord(
                video_id="v1",
                local_file="20260301_v1_old.mp4",
                title="Old",
                description="=== PROMO ===\nLine 2 #promo",
                hashtags="#promo",
                upload_date="2026-03-01",
                duration=15,
                view_count=1000,
                like_count=50,
                comment_count=12,
                repost_count=3,
                platform="tiktok",
                channel_name="Shop A",
                webpage_url="https://tiktok.com/@shop/video/v1",
                status="downloaded",
                scraped_at="2026-12-15 21:00:00",
            ),
            "v2": VideoRecord(
                video_id="v2",
                local_file=None,
                title="New",
                upload_date="2026-03-10",
                duration=20,
                view_count=2500,
                like_count=120,
                platform="tiktok",
                channel_name="Shop A",
                webpage_url="https://tiktok.com/@shop/video/v2",
                status="metadata_only",
                error_note="",
                scraped_at="2026-12-15 21:00:00",
            ),
        },
    )

    xlsx_path = export_channel_excel(cdir, meta)
    assert xlsx_path == cdir / "tiktok_shop.xlsx"
    assert not (cdir / "tiktok_shop.xlsx.tmp").exists()

    wb = openpyxl.load_workbook(xlsx_path)
    assert wb.sheetnames == ["Videos", "Summary"]

    ws = wb["Videos"]
    assert len(EXCEL_COLUMNS) == 18
    assert [cell.value for cell in ws[1]] == EXCEL_COLUMNS
    assert ws.freeze_panes == "A2"
    assert ws.auto_filter.ref == "A1:R3"
    assert ws.cell(1, 1).font.bold is True

    # Newest first (v2 before v1)
    assert ws.cell(2, 1).value == "v2"
    assert ws.cell(2, 3).value is None
    assert ws.cell(2, 3).hyperlink is None
    assert ws.cell(2, 15).hyperlink.target == "https://tiktok.com/@shop/video/v2"

    assert ws.cell(3, 1).value == "v1"
    assert ws.cell(3, 2).value == "20260301_v1_old.mp4"
    assert ws.cell(3, 3).hyperlink.target == "videos/20260301_v1_old.mp4"
    assert ws.cell(3, 3).style == "Hyperlink"
    assert ws.cell(3, 3).alignment.vertical == "top"
    assert ws.cell(3, 5).value == "=== PROMO ===\nLine 2 #promo"
    assert ws.cell(3, 5).data_type == "s"
    assert ws.cell(3, 5).alignment.wrap_text is True
    for col_idx in (8, 9, 10, 11, 12):
        assert ws.cell(3, col_idx).number_format == "#,##0"
    assert ws.cell(3, 15).hyperlink.target == "https://tiktok.com/@shop/video/v1"
    assert ws.cell(3, 15).alignment.vertical == "top"

    summary_ws = wb["Summary"]
    summary_values = {
        summary_ws.cell(r, 1).value: summary_ws.cell(r, 2).value
        for r in range(1, summary_ws.max_row + 1)
    }
    assert summary_values["Tên kênh / User"] == "Shop A"
    assert summary_values["Nền tảng"] == "tiktok"
    assert summary_values["URL kênh gốc"] == "https://tiktok.com/@shop"
    assert summary_values["Tổng số video đã quét"] == 2
    assert summary_values["Số video đã tải"] == 1
    assert summary_values["Tổng lượt xem"] == 3500
    assert summary_values["Tổng lượt thích"] == 170
    assert summary_values["Thời điểm cập nhật gần nhất"] == "2026-12-15 21:00:00"


def test_export_excel_empty_channel_and_sorting_tiebreaker(tmp_path: Path):
    cdir = tmp_path / "youtube_creator"
    cdir.mkdir(parents=True)
    empty_meta = ChannelMetadata(
        channel_key="youtube_creator",
        platform="youtube",
        channel_slug="creator",
        channel_name="Creator",
        channel_url="https://youtube.com/@creator",
        updated_at="2026-12-15 21:00:00",
        videos={},
    )
    xlsx_path = export_channel_excel(cdir, empty_meta)
    wb = openpyxl.load_workbook(xlsx_path)
    ws = wb["Videos"]
    assert ws.auto_filter.ref == "A1:R1"
    assert ws.max_row == 1

    # Tie-breaker: same upload_date sorts by video_id ascending; None dates go last
    meta_tie = empty_meta.model_copy(
        update={
            "videos": {
                "b": VideoRecord(video_id="b", platform="youtube", upload_date="2026-03-05"),
                "a": VideoRecord(video_id="a", platform="youtube", upload_date="2026-03-05"),
                "none_date": VideoRecord(video_id="none_date", platform="youtube", upload_date=None),
            }
        }
    )
    export_channel_excel(cdir, meta_tie)
    wb2 = openpyxl.load_workbook(xlsx_path)
    ws2 = wb2["Videos"]
    assert [ws2.cell(r, 1).value for r in range(2, 5)] == ["a", "b", "none_date"]


def test_export_excel_raises_locked_error_and_cleans_tmp(tmp_path: Path, monkeypatch):
    cdir = tmp_path / "tiktok_shop"
    cdir.mkdir()
    existing_xlsx = cdir / "tiktok_shop.xlsx"
    existing_xlsx.write_bytes(b"original-xlsx")
    metadata_file = cdir / "metadata.json"
    metadata_file.write_text('{"keep": true}', encoding="utf-8")

    meta = ChannelMetadata(
        channel_key="tiktok_shop",
        platform="tiktok",
        channel_slug="shop",
        channel_name="Shop",
        channel_url="https://tiktok.com/@shop",
        updated_at="2026-12-15 21:00:00",
    )

    def fail_replace(src, dst):
        raise PermissionError("File is open in Excel")

    monkeypatch.setattr("app.excel_exporter.os.replace", fail_replace)
    with pytest.raises(ExcelLockedError):
        export_channel_excel(cdir, meta)

    assert not (cdir / "tiktok_shop.xlsx.tmp").exists()
    assert existing_xlsx.read_bytes() == b"original-xlsx"
    assert metadata_file.read_text(encoding="utf-8") == '{"keep": true}'
