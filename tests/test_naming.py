from pathlib import Path
from app.naming import (
    build_channel_slug,
    build_video_filename,
    extract_hashtags,
    is_path_within_root,
    normalize_platform,
    sanitize_slug,
)


def test_normalize_platform_maps_sub_extractors():
    assert normalize_platform("YoutubeTab", "https://www.youtube.com/@abc/shorts") == "youtube"
    assert normalize_platform("tiktok:user", "https://www.tiktok.com/@shop") == "tiktok"
    assert normalize_platform(None, "https://www.instagram.com/reel/123/") == "instagram"
    assert normalize_platform(None, "https://fb.watch/xyz/") == "facebook"


def test_build_channel_slug_prefers_canonical_id_and_strips_at():
    assert build_channel_slug({"uploader_id": "@MyShop.VN", "channel": "Shop Chính Hãng"}, "https://tiktok.com/@other") == "MyShop.VN"
    assert build_channel_slug({"channel_id": "UC12345"}, "https://youtube.com/@abc/shorts") == "UC12345"
    assert build_channel_slug({}, "https://www.tiktok.com/@fallback_user?lang=vi") == "fallback_user"


def test_build_video_filename_sanitizes_windows_chars_newlines_and_emoji():
    name = build_video_filename("20260315", "734819201", 'Test: <>"/\\|?*\n🔥🚀 ' + ("a" * 80))
    assert name.startswith("20260315_734819201_")
    assert name.endswith(".mp4")
    for ch in '<>:"/\\|?*\n\r':
        assert ch not in name
    slug_part = name[len("20260315_734819201_") : -len(".mp4")]
    assert 1 <= len(slug_part) <= 50

    emoji_only = build_video_filename(None, "vid99", "🔥🔥🔥")
    assert emoji_only == "unknown_vid99_video.mp4"


def test_build_video_filename_preserves_video_id_hyphens_and_underscores():
    assert build_video_filename("20260315", "-9xK2abc12_", "Demo") == "20260315_-9xK2abc12__Demo.mp4"
    assert build_video_filename("20260315", "_a-B__9-", "Demo") == "20260315__a-B__9-_Demo.mp4"


def test_extract_hashtags_deduplicates_preserving_order():
    tags = extract_hashtags("Sale #hot #Reels", "Caption #hot #xu_huong #2026")
    assert tags == "#hot, #Reels, #xu_huong, #2026"


def test_is_path_within_root(tmp_path: Path):
    out = tmp_path / "output"
    out.mkdir()
    inside = out / "tiktok_a" / "tiktok_a.xlsx"
    outside = tmp_path / "secret.txt"
    assert is_path_within_root(inside, out) is True
    assert is_path_within_root(out / ".." / "secret.txt", out) is False
    assert is_path_within_root(outside, out) is False


def test_normalize_platform_and_sanitize_slug_nfc_and_max_len_edge_cases():
    # Path/handle containing 'youtube' on another domain must not misclassify as youtube.
    assert normalize_platform(None, "https://example.com/@youtube") == "unknown"
    assert normalize_platform(None, "youtube.com/@creator") == "youtube"

    # NFD decomposed Vietnamese characters should normalize to NFC.
    nfd_title = "Vie\u0302\u0323t Nam"
    assert sanitize_slug(nfd_title) == "Vi\u1ec7t_Nam"
    nfd_tag = "#Vie\u0302\u0323tNam"
    assert extract_hashtags(nfd_tag, "") == "#Vi\u1ec7tNam"

    # max_len <= 0 means no truncation limit, including empty and reserved names.
    assert sanitize_slug("", max_len=0, fallback="item") == "item"
    assert sanitize_slug("CON", max_len=0, fallback="item") == "CON_item"


def test_extract_hashtags_ignores_truncated_title_fragments():
    tags = extract_hashtags(
        "Mê mẩn màu vàng #miellebloombead #hoac...",
        "Mê mẩn màu vàng #miellebloombead #hoacuoi #hoacuom",
    )
    assert tags == "#miellebloombead, #hoacuoi, #hoacuom"
