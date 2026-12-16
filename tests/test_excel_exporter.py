from pathlib import Path

import openpyxl
import pytest

from app.excel_exporter import (
    EXCEL_COLUMNS,
    SKIPPED_COLUMNS,
    ExcelLockedError,
    build_handle_tt_fields,
    export_channel_excel,
)
from app.models import ChannelMetadata, VideoRecord


def test_export_excel_creates_handle_tt_videos_skipped_and_summary_sheets(tmp_path: Path):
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
            "v_new": VideoRecord(
                video_id="v_new",
                local_file="20260310_v_new_part2.mp4",
                title="Hướng dẫn hoa cườm part2 rất hay nhưng bị cắt giữa chừng #hoac...",
                description=(
                    "Hướng dẫn hoa cườm part2 đây nhé mọi người. "
                    "Bấm theo dõi kênh để xem thêm nhiều mẫu hoa đẹp hơn nữa nha! "
                    "#miellebloombead #hoacuom #tutorial"
                ),
                hashtags="#miellebloombead, #hoac, #hoacuom",
                upload_date="2026-03-10",
                duration=20,
                view_count=2500,
                like_count=120,
                comment_count=8,
                repost_count=1,
                platform="tiktok",
                channel_name="Shop A",
                webpage_url="https://tiktok.com/@shop/video/v_new",
                status="downloaded",
                scraped_at="2026-12-15 21:00:00",
            ),
            "v_old": VideoRecord(
                video_id="v_old",
                local_file="20260301_v_old_part1.mp4",
                title="Part 1 hướng dẫn nhanh",
                description="=== Part 1 hướng dẫn nhanh ===\n#promo #part1",
                hashtags="#promo, #part1",
                upload_date="2026-03-01",
                duration=15,
                view_count=1000,
                like_count=50,
                comment_count=12,
                repost_count=3,
                platform="tiktok",
                channel_name="Shop A",
                webpage_url="https://tiktok.com/@shop/video/v_old",
                status="downloaded",
                scraped_at="2026-12-15 21:00:00",
            ),
            "v_audio": VideoRecord(
                video_id="v_audio",
                local_file="20260302_v_audio_slide.mp3",
                title="Ảnh slideshow nhạc nền",
                upload_date="2026-03-02",
                view_count=300,
                like_count=10,
                platform="tiktok",
                channel_name="Shop A",
                webpage_url="https://tiktok.com/@shop/video/v_audio",
                status="downloaded",
                scraped_at="2026-12-15 21:00:00",
            ),
            "v_pending": VideoRecord(
                video_id="v_pending",
                local_file=None,
                title="Chưa tải",
                upload_date="2026-03-11",
                view_count=500,
                like_count=20,
                platform="tiktok",
                channel_name="Shop A",
                webpage_url="https://tiktok.com/@shop/video/v_pending",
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
    assert wb.sheetnames == ["Videos", "Skipped", "Summary"]

    ws = wb["Videos"]
    assert EXCEL_COLUMNS[:5] == ["video_filename", "title", "description", "tag", "comment"]
    assert [cell.value for cell in ws[1]] == EXCEL_COLUMNS
    assert ws.freeze_panes == "A2"
    assert ws.auto_filter.ref == "A1:P3"
    assert ws.max_row == 3
    assert ws.cell(1, 1).font.bold is True

    # Oldest -> newest (v_old on row 2, v_new on row 3)
    assert ws.cell(2, 1).value == "20260301_v_old_part1.mp4"
    assert ws.cell(2, 2).value == "=== Part 1 hướng dẫn nhanh ==="
    assert ws.cell(2, 3).value in (None, "")
    assert ws.cell(2, 4).value == "promo, part1"
    assert ws.cell(2, 5).value in (None, "")
    assert ws.cell(2, 2).data_type == "s"
    assert ws.cell(2, 6).hyperlink.target == "videos/20260301_v_old_part1.mp4"
    assert ws.cell(2, 6).style == "Hyperlink"
    assert ws.cell(2, 16).hyperlink.target == "https://tiktok.com/@shop/video/v_old"
    for col_idx in (8, 9, 10, 11, 12):
        assert ws.cell(2, col_idx).number_format == "#,##0"

    assert ws.cell(3, 1).value == "20260310_v_new_part2.mp4"
    assert ws.cell(3, 2).value == "Hướng dẫn hoa cườm part2 đây nhé mọi người."
    assert ws.cell(3, 3).value == (
        "Hướng dẫn hoa cườm part2 đây nhé mọi người. "
        "Bấm theo dõi kênh để xem thêm nhiều mẫu hoa đẹp hơn nữa nha!"
    )
    assert ws.cell(3, 4).value == "miellebloombead, hoacuom, tutorial"
    assert ws.cell(3, 3).alignment.wrap_text is True

    skipped_ws = wb["Skipped"]
    assert [cell.value for cell in skipped_ws[1]] == SKIPPED_COLUMNS
    assert skipped_ws.max_row == 3
    assert [skipped_ws.cell(r, 1).value for r in range(2, 4)] == ["v_pending", "v_audio"]
    assert skipped_ws.cell(3, 6).value == "Không phải file video .mp4 (.mp3)"
    assert skipped_ws.cell(3, 8).hyperlink.target == "https://tiktok.com/@shop/video/v_audio"

    summary_ws = wb["Summary"]
    summary_values = {
        summary_ws.cell(r, 1).value: summary_ws.cell(r, 2).value
        for r in range(1, summary_ws.max_row + 1)
    }
    assert summary_values["Tên kênh / User"] == "Shop A"
    assert summary_values["Nền tảng"] == "tiktok"
    assert summary_values["URL kênh gốc"] == "https://tiktok.com/@shop"
    assert summary_values["Tổng số video đã quét"] == 4
    assert summary_values["Số video đã tải"] == 3
    assert summary_values["Số video .mp4 sẵn sàng (Handle TT)"] == 2
    assert summary_values["Số mục bỏ qua / chưa tải"] == 2
    assert summary_values["Tổng lượt xem"] == 4300
    assert summary_values["Tổng lượt thích"] == 200
    assert summary_values["Thời điểm cập nhật gần nhất"] == "2026-12-15 21:00:00"


def test_export_excel_empty_channel_and_chronological_tiebreaker(tmp_path: Path):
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
    assert ws.auto_filter.ref == "A1:P1"
    assert ws.max_row == 1

    # Tie-breaker on ready .mp4 rows: same upload_date sorts by video_id ascending; None dates go last
    meta_tie = empty_meta.model_copy(
        update={
            "videos": {
                "b": VideoRecord(
                    video_id="b",
                    platform="youtube",
                    upload_date="2026-03-05",
                    status="downloaded",
                    local_file="b.mp4",
                    title="Video B",
                ),
                "a": VideoRecord(
                    video_id="a",
                    platform="youtube",
                    upload_date="2026-03-05",
                    status="downloaded",
                    local_file="a.mp4",
                    title="Video A",
                ),
                "none_date": VideoRecord(
                    video_id="none_date",
                    platform="youtube",
                    upload_date=None,
                    status="downloaded",
                    local_file="c.mp4",
                    title="Video C",
                ),
            }
        }
    )
    export_channel_excel(cdir, meta_tie)
    wb2 = openpyxl.load_workbook(xlsx_path)
    ws2 = wb2["Videos"]
    assert [ws2.cell(r, 13).value for r in range(2, 5)] == ["a", "b", "none_date"]


def test_build_handle_tt_fields_caps_title_and_tags_to_youtube_limits():
    long_desc = ("Một câu rất dài không có dấu chấm để kiểm tra cắt theo ranh giới từ " * 3) + "#a #b"
    rec = VideoRecord(
        video_id="yt_1",
        platform="tiktok",
        local_file="clip.mp4",
        title="Cut...",
        description=long_desc,
        status="downloaded",
    )
    title, description, tags = build_handle_tt_fields(rec)
    assert len(title) <= 100
    assert title.endswith("…")
    assert "#" not in description
    assert tags == "a, b"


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
