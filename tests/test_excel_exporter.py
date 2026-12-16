from pathlib import Path

import openpyxl
import pytest

from app.excel_exporter import (
    EXCEL_COLUMNS,
    SKIPPED_COLUMNS,
    ExcelLockedError,
    _skip_reason,
    build_handle_tt_fields,
    export_channel_excel,
    is_ready_mp4,
    resolve_export_template,
)
from app.models import ChannelMetadata, ExportTemplate, VideoRecord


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
    assert list(cdir.glob("*.tmp")) == []
    assert list(cdir.glob(".*.tmp")) == []
    assert existing_xlsx.read_bytes() == b"original-xlsx"
    assert metadata_file.read_text(encoding="utf-8") == '{"keep": true}'


def test_build_handle_tt_fields_applies_suffix_and_extra_tags_with_dedup_and_limit():
    short_rec = VideoRecord(
        video_id="v_short",
        platform="tiktok",
        local_file="short.mp4",
        title="Mẹo làm hoa cườm #HoaCuom #Handmade",
        description="",
        status="downloaded",
    )
    long_tags = ", ".join(f"#ExtraTag{i:02d}_abcdefghij" for i in range(40))
    tpl = ExportTemplate(
        default_comment="Mua nguyên liệu tại https://shop.vn",
        description_suffix="Theo dõi kênh để xem phần tiếp theo!",
        extra_tags=f"#hoacuom, #HANDMADE, ShopVN, <bad>, bad>tag, {long_tags}",
    )

    title, description, tags = build_handle_tt_fields(short_rec, template=tpl)
    assert title == "Mẹo làm hoa cườm"
    assert description == "Theo dõi kênh để xem phần tiếp theo!"
    assert "#" not in tags
    assert "<" not in tags and ">" not in tags
    assert "bad" not in tags.lower()
    tag_items = [t.strip() for t in tags.split(",")]
    assert tag_items[:3] == ["HoaCuom", "Handmade", "ShopVN"]
    assert len({t.casefold() for t in tag_items}) == len(tag_items)
    assert len(tags) <= 500

    long_rec = VideoRecord(
        video_id="v_long",
        platform="youtube",
        local_file="long.mp4",
        title="Tiêu đề gốc",
        description=(
            "Đây là mô tả dài hơn một trăm ký tự để đảm bảo nội dung chính nằm ở cột description "
            "khi xuất sang Handle TT và giữ nguyên phần thân. #VideoTag"
        ),
        status="downloaded",
    )
    l_title, l_desc, l_tags = build_handle_tt_fields(long_rec, template=tpl)
    assert len(l_title) <= 100
    assert l_desc.endswith("\n\nTheo dõi kênh để xem phần tiếp theo!")
    assert l_tags.startswith("VideoTag, hoacuom, HANDMADE, ShopVN")
    assert len(l_tags) <= 500


def test_export_excel_filters_max_duration_writes_comment_and_resolves_template(tmp_path: Path):
    cdir = tmp_path / "tiktok_shop"
    cdir.mkdir(parents=True)

    rec_ok = VideoRecord(
        video_id="v_ok",
        local_file="20260301_v_ok_clip.mp4",
        title="Clip ngắn vừa đủ",
        duration=60,
        upload_date="2026-03-01",
        status="downloaded",
        platform="tiktok",
        webpage_url="https://tiktok.com/@shop/video/v_ok",
    )
    rec_too_long = VideoRecord(
        video_id="v_long",
        local_file="20260302_v_long_clip.mp4",
        title="Clip quá dài",
        duration=95,
        upload_date="2026-03-02",
        status="downloaded",
        platform="tiktok",
        webpage_url="https://tiktok.com/@shop/video/v_long",
    )
    assert is_ready_mp4(rec_ok, max_duration_seconds=60) is True
    assert is_ready_mp4(rec_too_long, max_duration_seconds=60) is False

    default_tpl = ExportTemplate(
        default_comment="=DEFAULT_FORMULA_SAFE",
        description_suffix="Hậu tố mặc định",
        extra_tags="GlobalTag",
        max_duration_seconds=60,
    )
    channel_tpl = ExportTemplate(
        default_comment="=CHANNEL_COMMENT",
        description_suffix="Hậu tố riêng",
        extra_tags="ChannelTag",
        max_duration_seconds=60,
    )

    assert resolve_export_template(None, default_tpl) == default_tpl
    assert resolve_export_template(channel_tpl, default_tpl) == channel_tpl
    assert resolve_export_template(None, None) == ExportTemplate()

    # Fallback to default_template when channel export_template is None
    meta_default = ChannelMetadata(
        channel_key="tiktok_shop",
        platform="tiktok",
        channel_slug="shop",
        channel_name="Shop",
        channel_url="https://tiktok.com/@shop",
        updated_at="2026-12-16 10:00:00",
        videos={"v_ok": rec_ok, "v_long": rec_too_long},
        export_template=None,
    )
    xlsx_path = export_channel_excel(cdir, meta_default, default_template=default_tpl)
    wb = openpyxl.load_workbook(xlsx_path)
    ws = wb["Videos"]
    assert ws.max_row == 2
    assert ws.cell(2, 1).value == "20260301_v_ok_clip.mp4"
    assert ws.cell(2, 3).value == "Hậu tố mặc định"
    assert ws.cell(2, 4).value == "GlobalTag"
    assert ws.cell(2, 5).value == "=DEFAULT_FORMULA_SAFE"
    assert ws.cell(2, 5).data_type == "s"

    skipped_ws = wb["Skipped"]
    assert skipped_ws.max_row == 2
    assert skipped_ws.cell(2, 1).value == "v_long"
    assert skipped_ws.cell(2, 6).value == "Vượt thời lượng tối đa (95s > 60s)"

    # Channel export_template overrides default_template
    meta_override = meta_default.model_copy(update={"export_template": channel_tpl})
    export_channel_excel(cdir, meta_override, default_template=default_tpl)
    wb2 = openpyxl.load_workbook(xlsx_path)
    ws2 = wb2["Videos"]
    assert ws2.cell(2, 3).value == "Hậu tố riêng"
    assert ws2.cell(2, 4).value == "ChannelTag"
    assert ws2.cell(2, 5).value == "=CHANNEL_COMMENT"
    assert ws2.cell(2, 5).data_type == "s"


def test_skip_reason_strips_local_file_and_handles_duration_and_fallback():
    trailing_space_long = VideoRecord(
        video_id="v_space",
        local_file="clip.mp4 ",
        duration=120,
        platform="tiktok",
        status="downloaded",
    )
    assert is_ready_mp4(trailing_space_long, max_duration_seconds=60) is False
    assert _skip_reason(trailing_space_long, max_duration_seconds=60) == "Vượt thời lượng tối đa (120s > 60s)"

    fallback_rec = VideoRecord(
        video_id="v_ok_fallback",
        local_file="clip.mp4 ",
        duration=30,
        platform="tiktok",
        status="downloaded",
    )
    assert _skip_reason(fallback_rec, max_duration_seconds=60) == "Không đủ điều kiện xuất"
