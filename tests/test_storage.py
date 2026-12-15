from pathlib import Path
from app.models import AppSettings, ChannelMetadata, VideoRecord
from app.storage import (
    append_archive_id,
    get_channel_dir,
    list_channels,
    load_channel_metadata,
    load_settings,
    merge_video_records,
    read_archive_ids,
    save_channel_metadata,
    save_settings,
)


def test_settings_roundtrip_and_defaults(tmp_path: Path):
    assert load_settings(tmp_path).quality == "1080p"
    custom = AppSettings(
        output_dir=str(tmp_path),
        quality="720p",
        youtube_scope="all",
        sleep_min=1.0,
        sleep_max=3.0,
    )
    saved_path = save_settings(tmp_path, custom)
    assert saved_path == tmp_path / "settings.json"
    assert saved_path.is_file()
    loaded = load_settings(tmp_path)
    assert loaded.quality == "720p" and loaded.youtube_scope == "all"
    assert not list(tmp_path.glob("*.tmp"))


def test_archive_read_and_append_dedup(tmp_path: Path):
    arch = tmp_path / "archive.txt"
    assert read_archive_ids(arch) == set()

    append_archive_id(arch, "TikTok", "111")
    append_archive_id(arch, "TikTok", "111")
    append_archive_id(arch, "TikTok", "222")
    assert read_archive_ids(arch) == {"111", "222"}
    assert len(arch.read_text(encoding="utf-8").splitlines()) == 2


def test_append_archive_id_handles_missing_trailing_newline(tmp_path: Path):
    arch = tmp_path / "archive.txt"
    arch.write_text("youtube abc", encoding="utf-8")
    append_archive_id(arch, "youtube", "xyz")
    assert read_archive_ids(arch) == {"abc", "xyz"}
    assert arch.read_text(encoding="utf-8").splitlines() == ["youtube abc", "youtube xyz"]


def test_merge_preserves_downloaded_file_and_marks_deleted_archived_video(tmp_path: Path):
    videos_dir = tmp_path / "videos"
    videos_dir.mkdir()
    kept_file = videos_dir / "20260315_v1_kept.mp4"
    kept_file.write_bytes(b"mp4")

    existing = {
        "v1": VideoRecord(
            video_id="v1",
            local_file="20260315_v1_kept.mp4",
            platform="tiktok",
            title="Keep Title",
            view_count=100,
            status="downloaded",
        ),
        "v2": VideoRecord(
            video_id="v2",
            local_file="20260314_v2_deleted.mp4",
            platform="tiktok",
            view_count=200,
            status="downloaded",
        ),
    }
    incoming = [
        VideoRecord(video_id="v1", platform="tiktok", view_count=500, status="metadata_only"),
        VideoRecord(video_id="v2", platform="tiktok", view_count=900, status="metadata_only"),
        VideoRecord(video_id="v3", platform="tiktok", view_count=50, status="metadata_only"),
    ]
    merged = merge_video_records(existing, incoming, videos_dir, archive_ids={"v1", "v2"})
    assert merged["v1"].status == "downloaded"
    assert merged["v1"].local_file == "20260315_v1_kept.mp4"
    assert merged["v1"].view_count == 500
    assert merged["v1"].title == "Keep Title"
    assert merged["v2"].status == "skipped_archive"
    assert merged["v2"].local_file is None
    assert merged["v2"].view_count == 900
    assert merged["v3"].status == "metadata_only"


def test_merge_keeps_old_records_and_handles_newly_downloaded_and_deleted_unseen(tmp_path: Path):
    videos_dir = tmp_path / "videos"
    videos_dir.mkdir()
    new_file = videos_dir / "20260316_v2_new.mp4"
    new_file.write_bytes(b"mp4")

    existing = {
        "v0_deleted": VideoRecord(
            video_id="v0_deleted",
            local_file="20260310_v0_gone.mp4",
            platform="youtube",
            view_count=10,
            status="downloaded",
        ),
        "v1_unseen": VideoRecord(
            video_id="v1_unseen",
            platform="youtube",
            view_count=20,
            status="metadata_only",
        ),
    }
    incoming = [
        VideoRecord(
            video_id="v2",
            platform="youtube",
            local_file="20260316_v2_new.mp4",
            view_count=300,
            status="downloaded",
        ),
    ]
    merged = merge_video_records(existing, incoming, videos_dir, archive_ids={"v0_deleted", "v2"})
    assert merged["v0_deleted"].status == "skipped_archive"
    assert merged["v0_deleted"].local_file is None
    assert merged["v1_unseen"].status == "metadata_only"
    assert merged["v2"].status == "downloaded"
    assert merged["v2"].local_file == "20260316_v2_new.mp4"


def test_metadata_roundtrip_and_list_channels(tmp_path: Path):
    cdir = get_channel_dir(tmp_path, "tiktok", "shop_a")
    assert cdir == tmp_path / "tiktok_shop_a"
    assert load_channel_metadata(cdir) is None

    meta = ChannelMetadata(
        channel_key="tiktok_shop_a",
        platform="tiktok",
        channel_slug="shop_a",
        channel_name="Shop A",
        channel_url="https://tiktok.com/@shop_a",
        updated_at="2026-12-15 20:00:00",
        videos={
            "v1": VideoRecord(
                video_id="v1",
                platform="tiktok",
                view_count=120,
                like_count=10,
                status="downloaded",
                local_file="a.mp4",
            )
        },
    )
    save_channel_metadata(cdir, meta)
    assert load_channel_metadata(cdir).channel_name == "Shop A"

    cdir2 = get_channel_dir(tmp_path, "youtube", "creator_b")
    meta2 = ChannelMetadata(
        channel_key="youtube_creator_b",
        platform="youtube",
        channel_slug="creator_b",
        channel_name="Creator B",
        channel_url="https://youtube.com/@creator_b",
        updated_at="2026-12-16 10:00:00",
        videos={
            "y1": VideoRecord(
                video_id="y1",
                platform="youtube",
                view_count=500,
                like_count=40,
                status="metadata_only",
            )
        },
    )
    save_channel_metadata(cdir2, meta2)
    (cdir2 / "youtube_creator_b.xlsx").write_bytes(b"xlsx")

    # Non-channel folder without metadata.json should be ignored
    (tmp_path / "misc").mkdir()

    channels = list_channels(tmp_path)
    assert len(channels) == 2
    assert channels[0].channel_key == "youtube_creator_b"
    assert channels[0].excel_exists is True
    assert channels[0].total_likes == 40
    assert channels[1].channel_key == "tiktok_shop_a"
    assert channels[1].excel_exists is False
    assert channels[1].total_videos == 1
    assert channels[1].downloaded_videos == 1
    assert channels[1].total_views == 120
    assert channels[1].total_likes == 10


def test_get_channel_dir_sanitizes_inputs(tmp_path: Path):
    cdir = get_channel_dir(tmp_path, "TikTok:User", "../Shop*A?")
    assert cdir.parent == tmp_path
    assert ".." not in cdir.name
    assert "*" not in cdir.name
    assert "?" not in cdir.name


def test_merge_failed_selective_retry_of_deleted_archived_video_preserves_failed(tmp_path: Path):
    videos_dir = tmp_path / "videos"
    videos_dir.mkdir()

    existing = {
        "v1": VideoRecord(
            video_id="v1",
            local_file=None,
            platform="tiktok",
            title="Deleted Locally",
            status="skipped_archive",
            error_note="",
        ),
    }
    incoming = [
        VideoRecord(
            video_id="v1",
            local_file=None,
            platform="tiktok",
            title="Deleted Locally",
            status="failed",
            error_note="Yêu cầu đăng nhập hoặc cookies hợp lệ.",
        ),
    ]

    merged = merge_video_records(existing, incoming, videos_dir, archive_ids={"v1"})
    assert merged["v1"].status == "failed"
    assert merged["v1"].local_file is None
    assert "cookies" in merged["v1"].error_note


def test_list_channels_skips_corrupted_or_invalid_metadata(tmp_path: Path):
    valid_dir = get_channel_dir(tmp_path, "tiktok", "good_chan")
    save_channel_metadata(
        valid_dir,
        ChannelMetadata(
            channel_key="tiktok_good_chan",
            platform="tiktok",
            channel_slug="good_chan",
            channel_name="Good Channel",
            channel_url="https://tiktok.com/@good_chan",
            updated_at="2026-12-16 12:00:00",
        ),
    )

    corrupt_json_dir = tmp_path / "tiktok_broken_json"
    corrupt_json_dir.mkdir()
    (corrupt_json_dir / "metadata.json").write_text("{not valid json", encoding="utf-8")

    invalid_schema_dir = tmp_path / "youtube_bad_schema"
    invalid_schema_dir.mkdir()
    (invalid_schema_dir / "metadata.json").write_text('{"unexpected": 123}', encoding="utf-8")

    channels = list_channels(tmp_path)
    assert len(channels) == 1
    assert channels[0].channel_key == "tiktok_good_chan"
