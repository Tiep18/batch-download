# Social Batch Downloader Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Xây dựng ứng dụng local trên Windows dùng `yt-dlp` để quét metadata, lọc video theo số lượng/ngày, tải video hàng loạt chống trùng và xuất báo cáo Excel nhiều kênh, với giao diện Web (React + Ant Design phục vụ qua FastAPI) và CLI dùng chung lõi Python.

**Architecture:** Lõi Python đóng gói việc trích xuất/tải qua thư viện `yt_dlp.YoutubeDL`, lưu trạng thái hợp nhất từng kênh trong `metadata.json` + `archive.txt`, và dựng lại file `.xlsx` 2 sheet (`Videos`, `Summary`) qua `openpyxl`. Một `JobRunner` tuần tự chạy tác vụ nền và phát sự kiện realtime qua SSE cho frontend Vite + React + Ant Design (build tĩnh vào `frontend/dist` và phục vụ trực tiếp bởi FastAPI trên `127.0.0.1`), đồng thời `app/cli.py` gọi trực tiếp cùng lõi `YtDlpService`.

**Tech Stack:** Python 3.12 (`.venv`), `yt-dlp`, `ffmpeg` (trên `PATH`), `FastAPI`, `uvicorn`, `openpyxl`, `pydantic`, `pytest`, `httpx`; Frontend `Vite`, `React`, `TypeScript`, `antd`, `@ant-design/icons`, `dayjs`, `vitest`, `@testing-library/react`.

**Spec:** [2026-12-15-social-batch-downloader-design.md](file:///d:/IT/tools/batch-download/docs/superpowers/specs/2026-12-15-social-batch-downloader-design.md)

## Global Constraints

- Môi trường chạy đích là Windows; Python 3.12 dùng `.venv`, tận dụng `ffmpeg` có sẵn trên `PATH`.
- Web server chỉ bind `127.0.0.1` (mặc định port `8765`, tự dò port trống kế tiếp nếu bận).
- Mọi thao tác mở thư mục/file từ Web UI (`/api/open-path`) phải xác minh đường dẫn nằm bên trong `output_dir` cấu hình (trả 403 nếu vượt ra ngoài).
- File `cookies.txt` upload qua Web UI lưu trong `.secrets/` và `.secrets/` phải nằm trong `.gitignore` (cùng `.venv/`, `output/`, `frontend/node_modules/`, `frontend/dist/`).
- Cấu trúc đầu ra kênh: `<output_dir>/<platform>_<channel_slug>/` chứa `videos/<YYYYMMDD>_<video_id>_<short_title_slug>.mp4`, `archive.txt`, `metadata.json`, `<platform>_<channel_slug>.xlsx`.
- Sheet `Videos` có đúng 18 cột theo thứ tự: `Video ID`, `Tên file video`, `Link mở file`, `Tiêu đề`, `Mô tả / Caption`, `Hashtags`, `Ngày đăng`, `Thời lượng (giây)`, `Lượt xem`, `Lượt thích`, `Bình luận`, `Chia sẻ`, `Nền tảng`, `Tên kênh / User`, `Link gốc`, `Trạng thái tải`, `Ghi chú lỗi`, `Thời điểm quét`; `Link mở file` dùng hyperlink tương đối `videos/<filename>`.
- Sheet `Summary` tóm tắt kênh: Tên kênh/User, Nền tảng, URL kênh gốc, Tổng số video đã quét, Số video đã tải, Tổng lượt xem, Tổng lượt thích, Thời điểm cập nhật gần nhất.
- Xuất Excel qua file tạm `.xlsx.tmp` rồi đổi tên atomic; nếu bị `PermissionError` (file đang mở trên Windows), ném `ExcelLockedError` nhưng vẫn bảo toàn `metadata.json` và video đã tải.
- `limit` giới hạn tối đa N video mới nhất khớp khoảng ngày ở đầu kênh/tab (vẫn cập nhật metadata cho cả N video đó và chỉ tải video chưa có trong `archive.txt`).
- Link gốc kênh YouTube (`youtube.com/@handle`, `youtube.com/channel/UC...`) dùng tùy chọn phạm vi `Chỉ Shorts` (mặc định) hoặc `Toàn bộ kênh` (CLI `--youtube-scope shorts|all`); link tab cụ thể (`/shorts`, `/videos`, `/streams`, `/playlists`) luôn giữ nguyên.
- Lọc ngày bỏ qua video ngoài khoảng và chỉ dừng sớm khi gặp **5 video liên tiếp** cũ hơn `date_from` (áp dụng độc lập cho từng tab khi YouTube chạy `Toàn bộ kênh`).
- Độ trễ ngẫu nhiên giữa các video mặc định `2–5` giây; chỉ chạy tuần tự 1 tác vụ lô tại một thời điểm; lỗi ở 1 video hoặc 1 kênh không làm dừng các mục còn lại.
- Toàn bộ giao diện Web UI dùng tiếng Việt (`viVN`), build tĩnh vào `frontend/dist` để `start.bat` chạy duy nhất 1 server Python.

## Review Focus

1. **File Excel đang bị mở trên Windows (`PermissionError`)** — Khi xuất `.xlsx` lúc Excel đang mở file đích, `export_channel_excel` phải xóa sạch `.xlsx.tmp`, ném `ExcelLockedError`, không làm hỏng `metadata.json` hay file `.xlsx` cũ (Test: `test_export_excel_raises_locked_error_and_cleans_tmp` ở Task 3).
2. **Tên file/tiêu đề chứa ký tự cấm Windows, xuống dòng, emoji thuần hoặc dài >50 ký tự** — `build_video_filename` và `build_channel_slug` phải tạo tên hợp lệ trên Windows với `short_title_slug` ≤ 50 ký tự và không rỗng khi tiêu đề toàn emoji (Test: `test_build_video_filename_sanitizes_windows_chars_newlines_and_emoji` ở Task 1).
3. **Video ghim (pinned) cũ hơn `date_from` ở đầu kênh** — Gặp 1–4 video cũ hơn `date_from` ở đầu kênh không được dừng quét; chỉ dừng khi gặp 5 video cũ hơn `date_from` liên tiếp, và tách biệt theo từng tab ở chế độ YouTube `all` (Tests: `test_pinned_old_videos_do_not_abort_before_five_consecutive` và `test_youtube_all_tabs_cutoff_is_independent_per_tab` ở Task 5).
4. **Video `.mp4` bị xóa thủ công nhưng vẫn còn ID trong `archive.txt`** — Lần chạy lô bình thường phải giữ `archive.txt`, đặt trạng thái `skipped_archive` và `local_file=None`, không tải lại; ngược lại tải chọn lọc ở Tab 2 phải bỏ qua `archive.txt` cho các ID được chọn và khôi phục `downloaded` + `local_file` (Tests: `test_merge_deleted_file_in_archive_becomes_skipped_archive` ở Task 2 và `test_download_selected_bypasses_archive_for_missing_file` ở Task 5).
5. **Path traversal qua `/api/open-path` và lỗi App-Bound Encryption cookies trên Windows** — `/api/open-path` với đường dẫn ngoài `output_dir` phải trả `403`; đọc cookies trình duyệt bị khóa/mã hóa trên Windows phải trả `ok=False` kèm hướng dẫn dùng `cookies.txt`, không trả `500` (Tests: `test_open_path_rejects_outside_output_dir` ở Task 7 và `test_check_browser_cookies_handles_windows_encryption_error` ở Task 4).

---

## File Structure

- `.gitignore` — Bỏ qua `.venv/`, `.secrets/`, `output/`, `frontend/node_modules/`, `frontend/dist/`, `__pycache__/`, `.pytest_cache/`.
- `requirements.txt` — Khóa các thư viện Python (`yt-dlp`, `fastapi`, `uvicorn[standard]`, `openpyxl`, `python-multipart`, `pydantic`, `pytest`, `httpx`).
- `start.bat` — Script 1-click trên Windows kích hoạt `.venv`, khởi chạy `python -m app.server` và mở trình duyệt.
- `README.md` — Hướng dẫn cài đặt `.venv`, build frontend (nếu chỉnh sửa), chạy Web UI & CLI, và cách lấy `cookies.txt` cho FB/IG.
- `app/__init__.py` — Khởi tạo package Python.
- `app/models.py` — Các Pydantic model dùng chung cho cấu hình, metadata video/kênh, yêu cầu job, trạng thái và kết quả kiểm tra cookies.
- `app/naming.py` — Chuẩn hóa tên nền tảng, làm sạch slug/tên file Windows, tách hashtags và kiểm tra an toàn đường dẫn.
- `app/storage.py` — Đọc/ghi `settings.json`, `archive.txt`, `metadata.json`, gộp metadata giữ trạng thái tải, liệt kê các kênh trong `output/`.
- `app/excel_exporter.py` — Xuất file `<platform>_<channel_slug>.xlsx` 2 sheet (`Videos`, `Summary`) theo cơ chế atomic replace và báo lỗi `ExcelLockedError`.
- `app/cookies.py` — Lưu file `cookies.txt` upload vào `.secrets/` và kiểm tra cục bộ cookies từ file hoặc trình duyệt (Chrome/Edge/Firefox).
- `app/ytdlp_service.py` — Lõi tương tác `yt_dlp.YoutubeDL`: xử lý scope YouTube, lọc ngày/limit/video ghim, tải tuần tự/chọn lọc, phân loại lỗi.
- `app/runner.py` — Điều phối background thread đơn lẻ cho mỗi batch/selective job, hỗ trợ hủy an toàn và broadcast SSE event.
- `app/api.py` — FastAPI REST + SSE endpoints, bảo vệ path traversal và phục vụ static SPA `frontend/dist`.
- `app/server.py` — Dò port trống từ `8765` trên `127.0.0.1`, chạy `uvicorn` và mở trình duyệt mặc định.
- `app/cli.py` — Giao diện dòng lệnh `python -m app.cli` dùng chung `YtDlpService`.
- `frontend/*` — Ứng dụng React + TypeScript + Ant Design (`NewJobTab`, `ChannelsTab`, `App`, `api`, `types`) build vào `frontend/dist`.
- `tests/*` — Unit và integration tests cho từng module backend (`pytest`) và frontend (`vitest`).

---

### Task 1: Project Setup, Data Models & Windows Naming Utilities

**Files:**
- Create: `.gitignore`, `requirements.txt`, `app/__init__.py`, `app/models.py`, `app/naming.py`
- Test: `tests/test_naming.py`

**Interfaces:**
- Consumes: Không (task nền tảng).
- Produces:
  - `app/models.py`: `DownloadStatus`, `QualityPreset`, `JobMode`, `YoutubeScope`, `CookieSource`, `BrowserName`, `AppSettings`, `VideoRecord`, `ChannelMetadata`, `BatchJobRequest`, `SelectiveDownloadRequest`, `CookieCheckResult`, `JobStatus`, `ChannelSummary`.
  - `app/naming.py`: `normalize_platform(extractor_key: str | None, url: str = "") -> str`, `sanitize_slug(text: str, max_len: int = 80, fallback: str = "item") -> str`, `build_channel_slug(info: dict[str, Any], url: str) -> str`, `build_video_filename(upload_date_raw: str | None, video_id: str, title: str, ext: str = "mp4") -> str`, `extract_hashtags(title: str, description: str) -> str`, `is_path_within_root(target: Path, root: Path) -> bool`.

- [ ] **Step 1: Khởi tạo `.gitignore`, `requirements.txt`, package `app/__init__.py` và tạo `.venv` cài dependencies**

Tạo `.gitignore` (chứa `.venv/`, `.secrets/`, `output/`, `frontend/node_modules/`, `frontend/dist/`, `__pycache__/`, `.pytest_cache/`, `*.pyc`) và `requirements.txt` (`yt-dlp`, `fastapi`, `uvicorn[standard]`, `openpyxl`, `python-multipart`, `pydantic`, `pytest`, `httpx`). Tạo `.venv` và cài gói:
Run: `python -m venv .venv; .\.venv\Scripts\python.exe -m pip install -r requirements.txt`
Expected: Exit code 0, cài đặt xong không lỗi.

- [ ] **Step 2: Viết test thất bại trong `tests/test_naming.py`**

```python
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
```

- [ ] **Step 3: Chạy test để xác nhận thất bại**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_naming.py -v`
Expected: FAIL với `ModuleNotFoundError: No module named 'app.naming'`.

- [ ] **Step 4: Triển khai `app/models.py` và `app/naming.py`**

- Trong `app/models.py`: định nghĩa đầy đủ các type aliases và Pydantic `BaseModel` đã liệt kê ở mục `Interfaces` (dùng `Field(default_factory=...)` cho dict/list, giá trị mặc định khớp Global Constraints: `quality="1080p"`, `youtube_scope="shorts"`, `sleep_min=2.0`, `sleep_max=5.0`, `cookie_source="none"`).
- Trong `app/naming.py`:
  - `normalize_platform`: map `youtube`/`youtu.be`, `tiktok`, `instagram`, `facebook`/`fb.watch` về tên chuẩn lowercase.
  - `sanitize_slug`: loại ký tự điều khiển/newline và Windows reserved chars `<>:"/\|?*`, gộp khoảng trắng thành `-` hoặc `_`, cắt `max_len`, trả `fallback` nếu kết quả rỗng.
  - `build_channel_slug`: ưu tiên `uploader_id`, rồi `channel_id`, rồi `uploader`, rồi segment cuối hợp lệ từ `url`, bỏ `@` ở đầu rồi sanitize (`max_len=60`, `fallback="channel"`).
  - `build_video_filename`: format `<YYYYMMDD>_<video_id>_<short_title_slug>.<ext>` (`upload_date_raw` nếu thiếu dùng `"unknown"`, `short_title_slug` giới hạn `max_len=50`, `fallback="video"`).
  - `extract_hashtags`: regex `#[\w\u00C0-\u1EF9]+` không phân biệt hoa thường khi chống trùng, giữ nguyên thứ tự xuất hiện đầu tiên.
  - `is_path_within_root`: dùng `resolve()` và `relative_to()`, bắt `ValueError`/`OSError` trả `False`.

- [ ] **Step 5: Chạy test xác nhận PASS và commit**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_naming.py -v`
Expected: PASS (5 passed).

```bash
git add .gitignore requirements.txt app/__init__.py app/models.py app/naming.py tests/test_naming.py
git commit -m "feat: add core models and Windows-safe naming utilities"
```

---

### Task 2: Channel Storage, Settings & Archive Synchronization

**Files:**
- Create: `app/storage.py`
- Test: `tests/test_storage.py`

**Interfaces:**
- Consumes: `app/models.py` (`AppSettings`, `ChannelMetadata`, `ChannelSummary`, `VideoRecord`), `app/naming.py` (`sanitize_slug`).
- Produces:
  - `load_settings(output_dir: Path) -> AppSettings`
  - `save_settings(output_dir: Path, settings: AppSettings) -> Path`
  - `get_channel_dir(output_dir: Path, platform: str, channel_slug: str) -> Path`
  - `read_archive_ids(archive_path: Path) -> set[str]`
  - `append_archive_id(archive_path: Path, extractor: str, video_id: str) -> None`
  - `load_channel_metadata(channel_dir: Path) -> ChannelMetadata | None`
  - `save_channel_metadata(channel_dir: Path, metadata: ChannelMetadata) -> Path`
  - `merge_video_records(existing: dict[str, VideoRecord], incoming: list[VideoRecord], videos_dir: Path, archive_ids: set[str]) -> dict[str, VideoRecord]`
  - `list_channels(output_dir: Path) -> list[ChannelSummary]`

- [ ] **Step 1: Viết test thất bại trong `tests/test_storage.py`**

```python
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
    custom = AppSettings(output_dir=str(tmp_path), quality="720p", youtube_scope="all", sleep_min=1.0, sleep_max=3.0)
    save_settings(tmp_path, custom)
    loaded = load_settings(tmp_path)
    assert loaded.quality == "720p" and loaded.youtube_scope == "all"


def test_archive_read_and_append_dedup(tmp_path: Path):
    arch = tmp_path / "archive.txt"
    append_archive_id(arch, "TikTok", "111")
    append_archive_id(arch, "TikTok", "111")
    assert read_archive_ids(arch) == {"111"}
    assert len(arch.read_text(encoding="utf-8").splitlines()) == 1


def test_merge_preserves_downloaded_file_and_marks_deleted_archived_video(tmp_path: Path):
    videos_dir = tmp_path / "videos"
    videos_dir.mkdir()
    kept_file = videos_dir / "20260315_v1_kept.mp4"
    kept_file.write_bytes(b"mp4")

    existing = {
        "v1": VideoRecord(video_id="v1", local_file="20260315_v1_kept.mp4", platform="tiktok", view_count=100, status="downloaded"),
        "v2": VideoRecord(video_id="v2", local_file="20260314_v2_deleted.mp4", platform="tiktok", view_count=200, status="downloaded"),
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
    assert merged["v2"].status == "skipped_archive"
    assert merged["v2"].local_file is None
    assert merged["v2"].view_count == 900
    assert merged["v3"].status == "metadata_only"


def test_metadata_roundtrip_and_list_channels(tmp_path: Path):
    cdir = get_channel_dir(tmp_path, "tiktok", "shop_a")
    meta = ChannelMetadata(
        channel_key="tiktok_shop_a",
        platform="tiktok",
        channel_slug="shop_a",
        channel_name="Shop A",
        channel_url="https://tiktok.com/@shop_a",
        updated_at="2026-12-15 20:00:00",
        videos={"v1": VideoRecord(video_id="v1", platform="tiktok", view_count=120, like_count=10, status="downloaded", local_file="a.mp4")},
    )
    save_channel_metadata(cdir, meta)
    assert load_channel_metadata(cdir).channel_name == "Shop A"
    channels = list_channels(tmp_path)
    assert len(channels) == 1
    assert channels[0].total_videos == 1 and channels[0].downloaded_videos == 1 and channels[0].total_views == 120
```

- [ ] **Step 3: Chạy test xác nhận thất bại**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_storage.py -v`
Expected: FAIL với `ModuleNotFoundError: No module named 'app.storage'`.

- [ ] **Step 4: Triển khai `app/storage.py`**

- `read_archive_ids`: đọc mỗi dòng `<extractor> <video_id>` (chuẩn `yt-dlp`), trả tập `video_id`.
- `append_archive_id`: chỉ ghi thêm dòng `<extractor> <video_id>` nếu `video_id` chưa có trong `archive_path`.
- `save_channel_metadata` / `save_settings`: ghi file `.tmp` rồi `os.replace` để tránh hỏng JSON khi ngắt đột ngột.
- `merge_video_records`: với mỗi `VideoRecord` mới hoặc có sẵn, cập nhật chỉ số mới (`view_count`, `like_count`, `comment_count`, `repost_count`, `title`, `description`, `hashtags`, `scraped_at`, ...); nếu bản ghi mới mang `local_file` vừa tải xong và tồn tại trong `videos_dir` thì giữ `downloaded`; nếu không, kiểm tra `existing[vid].local_file` trên đĩa: tồn tại -> giữ `downloaded` + `local_file`; mất trên đĩa nhưng `vid in archive_ids` -> gán `status="skipped_archive"`, `local_file=None`.
- `list_channels`: quét các thư mục con có `metadata.json` trong `output_dir`, tính `total_videos`, `downloaded_videos`, `total_views`, `total_likes`, `excel_exists`, sắp xếp theo `updated_at` giảm dần.

- [ ] **Step 5: Chạy test xác nhận PASS và commit**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_storage.py -v`
Expected: PASS (4 passed).

```bash
git add app/storage.py tests/test_storage.py
git commit -m "feat: add channel storage, settings, and archive sync logic"
```

---

### Task 3: Excel Workbook Exporter (`openpyxl`)

**Files:**
- Create: `app/excel_exporter.py`
- Test: `tests/test_excel_exporter.py`

**Interfaces:**
- Consumes: `app/models.py` (`ChannelMetadata`, `VideoRecord`).
- Produces:
  - `EXCEL_COLUMNS: list[str]` (đúng 18 cột trong Global Constraints)
  - `class ExcelLockedError(PermissionError): pass`
  - `export_channel_excel(channel_dir: Path, metadata: ChannelMetadata) -> Path`

- [ ] **Step 1: Viết test thất bại trong `tests/test_excel_exporter.py`**

```python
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
                video_id="v1", local_file="20260301_v1_old.mp4", title="Old",
                upload_date="2026-03-01", duration=15, view_count=1000, like_count=50,
                platform="tiktok", channel_name="Shop A", webpage_url="https://tiktok.com/@shop/video/v1",
                status="downloaded", scraped_at="2026-12-15 21:00:00",
            ),
            "v2": VideoRecord(
                video_id="v2", local_file=None, title="New",
                upload_date="2026-03-10", duration=20, view_count=2500, like_count=120,
                platform="tiktok", channel_name="Shop A", webpage_url="https://tiktok.com/@shop/video/v2",
                status="metadata_only", error_note="", scraped_at="2026-12-15 21:00:00",
            ),
        },
    )
    xlsx_path = export_channel_excel(cdir, meta)
    assert xlsx_path == cdir / "tiktok_shop.xlsx"
    wb = openpyxl.load_workbook(xlsx_path)
    assert wb.sheetnames == ["Videos", "Summary"]
    ws = wb["Videos"]
    assert [cell.value for cell in ws[1]] == EXCEL_COLUMNS
    assert ws.freeze_panes == "A2"
    assert ws.auto_filter.ref == "A1:R3"
    # Mới nhất lên đầu (v2 trước v1)
    assert ws.cell(2, 1).value == "v2"
    assert ws.cell(2, 3).value is None
    assert ws.cell(3, 1).value == "v1"
    assert ws.cell(3, 3).hyperlink.target == "videos/20260301_v1_old.mp4"
    assert ws.cell(3, 9).number_format == "#,##0"
    assert ws.cell(3, 15).hyperlink.target == "https://tiktok.com/@shop/video/v1"
    summary_values = {wb["Summary"].cell(r, 1).value: wb["Summary"].cell(r, 2).value for r in range(1, 10)}
    assert summary_values["Tổng số video đã quét"] == 2
    assert summary_values["Số video đã tải"] == 1
    assert summary_values["Tổng lượt xem"] == 3500


def test_export_excel_raises_locked_error_and_cleans_tmp(tmp_path: Path, monkeypatch):
    cdir = tmp_path / "tiktok_shop"
    cdir.mkdir()
    meta = ChannelMetadata(
        channel_key="tiktok_shop", platform="tiktok", channel_slug="shop",
        channel_name="Shop", channel_url="https://tiktok.com/@shop", updated_at="2026-12-15 21:00:00",
    )
    def fail_replace(src, dst):
        raise PermissionError("File is open in Excel")
    monkeypatch.setattr("app.excel_exporter.os.replace", fail_replace)
    with pytest.raises(ExcelLockedError):
        export_channel_excel(cdir, meta)
    assert not (cdir / "tiktok_shop.xlsx.tmp").exists()
```

- [ ] **Step 2: Chạy test xác nhận thất bại**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_excel_exporter.py -v`
Expected: FAIL với `ModuleNotFoundError: No module named 'app.excel_exporter'`.

- [ ] **Step 3: Triển khai `app/excel_exporter.py`**

- Định nghĩa `EXCEL_COLUMNS` đúng 18 tên cột tiếng Việt theo Global Constraints.
- Sắp xếp video theo `(upload_date or "")` giảm dần rồi `video_id`.
- Ghi Sheet `Videos`: header đậm, `freeze_panes = "A2"`, `auto_filter.ref`, định dạng `#,##0` cho cột 8–12 (thời lượng, view, like, comment, share), `wrap_text=True` cho cột mô tả, hyperlink tương đối `videos/<local_file>` ở cột `Link mở file` khi có `local_file`, hyperlink URL ở cột `Link gốc`, căn độ rộng cột có giới hạn max (ví dụ min 12, max 55).
- Ghi Sheet `Summary`: bảng 2 cột thống kê kênh khớp Global Constraints.
- Lưu vào `<channel_key>.xlsx.tmp` rồi `os.replace`; nếu gặp `PermissionError`, xóa `.tmp` trong `finally` và ném `ExcelLockedError`.

- [ ] **Step 4: Chạy test xác nhận PASS và commit**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_excel_exporter.py -v`
Expected: PASS (2 passed).

```bash
git add app/excel_exporter.py tests/test_excel_exporter.py
git commit -m "feat: add openpyxl Excel exporter with Summary sheet and atomic write"
```

---

### Task 4: Local Cookie Inspector & Upload Storage

**Files:**
- Create: `app/cookies.py`
- Test: `tests/test_cookies.py`

**Interfaces:**
- Consumes: `app/models.py` (`BrowserName`, `CookieCheckResult`), `app/naming.py` (`sanitize_slug`).
- Produces:
  - `TARGET_COOKIE_DOMAINS = ("tiktok.com", "instagram.com", "facebook.com", "youtube.com")`
  - `save_uploaded_cookies(content: bytes, secrets_dir: Path, filename: str = "cookies.txt") -> Path`
  - `check_cookies_file(path: Path) -> CookieCheckResult`
  - `check_browser_cookies(browser: BrowserName) -> CookieCheckResult`

- [ ] **Step 1: Viết test thất bại trong `tests/test_cookies.py`**

```python
import time
from pathlib import Path
from app.cookies import check_browser_cookies, check_cookies_file, save_uploaded_cookies


def test_save_and_check_cookies_file_counts_non_expired_domains(tmp_path: Path):
    future = int(time.time()) + 3600
    past = int(time.time()) - 3600
    raw = (
        "# Netscape HTTP Cookie File\n"
        f".tiktok.com\tTRUE\t/\tTRUE\t{future}\tsessionid\tabc\n"
        f".instagram.com\tTRUE\t/\tTRUE\t{future}\tsessionid\txyz\n"
        f".facebook.com\tTRUE\t/\tTRUE\t{past}\tc_user\told\n"
    ).encode("utf-8")
    saved = save_uploaded_cookies(raw, tmp_path / ".secrets", "../evil.txt")
    assert saved.parent == (tmp_path / ".secrets").resolve()
    res = check_cookies_file(saved)
    assert res.ok is True
    assert res.domain_counts["tiktok.com"] == 1
    assert res.domain_counts["instagram.com"] == 1
    assert res.domain_counts["facebook.com"] == 0
    assert res.domain_counts["youtube.com"] == 0


def test_check_cookies_file_missing_returns_clear_error(tmp_path: Path):
    res = check_cookies_file(tmp_path / "missing.txt")
    assert res.ok is False and "Không tìm thấy" in res.message


def test_check_browser_cookies_handles_windows_encryption_error(monkeypatch):
    def fake_extract(*args, **kwargs):
        raise RuntimeError("Failed to decrypt cookie with DPAPI / App-Bound Encryption")
    monkeypatch.setattr("app.cookies._load_browser_cookie_jar", fake_extract)
    res = check_browser_cookies("chrome")
    assert res.ok is False
    assert "cookies.txt" in res.message
```

- [ ] **Step 2: Chạy test xác nhận thất bại**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_cookies.py -v`
Expected: FAIL với `ModuleNotFoundError: No module named 'app.cookies'`.

- [ ] **Step 3: Triển khai `app/cookies.py`**

- `save_uploaded_cookies`: làm sạch tên file (chỉ giữ basename đã sanitize, tránh path traversal), tạo `secrets_dir` nếu chưa có và ghi bytes.
- `check_cookies_file`: dùng `http.cookiejar.MozillaCookieJar` (fallback đọc từng dòng Netscape nếu header khác chuẩn nhẹ), đếm cookie chưa hết hạn (`expires == 0` hoặc `expires > time.time()`) theo 4 domain trong `TARGET_COOKIE_DOMAINS`.
- `check_browser_cookies`: gọi `_load_browser_cookie_jar(browser)` dùng `yt_dlp.cookies.extract_cookies_from_browser(browser)` hoàn toàn cục bộ (không gửi HTTP request nào), bắt mọi exception (bao gồm lỗi DPAPI / App-Bound Encryption / file SQLite đang bị Chrome/Edge khóa) để trả `CookieCheckResult(ok=False, message=...)` bằng tiếng Việt hướng dẫn đóng trình duyệt hoặc xuất file `cookies.txt`.

- [ ] **Step 4: Chạy test xác nhận PASS và commit**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_cookies.py -v`
Expected: PASS (3 passed).

```bash
git add app/cookies.py tests/test_cookies.py
git commit -m "feat: add local cookie validator and Windows DPAPI fallback guidance"
```

---

### Task 5: `yt-dlp` Extraction, Filtering & Download Engine

**Files:**
- Create: `app/ytdlp_service.py`
- Test: `tests/test_ytdlp_service.py`

**Interfaces:**
- Consumes: `app/models.py`, `app/naming.py`, `app/storage.py`, `app/excel_exporter.py` (`ExcelLockedError`, `export_channel_excel`).
- Produces:
  - `resolve_youtube_url(url: str, scope: YoutubeScope) -> str`
  - `build_format_selector(quality: QualityPreset) -> str`
  - `classify_ytdlp_error(exc: Exception) -> str`
  - `ChannelProcessResult(BaseModel)`: `channel_key: str`, `channel_dir: str`, `processed: int`, `succeeded: int`, `skipped: int`, `failed: int`, `cancelled: bool`, `excel_error: str | None = None`
  - `YtDlpService`:
    - `__init__(self, ydl_factory: Callable[[dict[str, Any]], Any] | None = None)`
    - `process_channel(self, url: str, output_dir: Path, mode: JobMode = "metadata", limit: int | None = None, date_from: str | None = None, date_to: str | None = None, youtube_scope: YoutubeScope = "shorts", quality: QualityPreset = "1080p", sleep_min: float = 2.0, sleep_max: float = 5.0, cookie_source: CookieSource = "none", cookies_file: str | None = None, cookies_browser: BrowserName | None = None, cancel_event: threading.Event | None = None, on_event: Callable[[dict[str, Any]], None] | None = None) -> ChannelProcessResult`
    - `download_selected(self, channel_dir: Path, video_ids: list[str], quality: QualityPreset = "1080p", sleep_min: float = 2.0, sleep_max: float = 5.0, cookie_source: CookieSource = "none", cookies_file: str | None = None, cookies_browser: BrowserName | None = None, cancel_event: threading.Event | None = None, on_event: Callable[[dict[str, Any]], None] | None = None) -> ChannelProcessResult`

- [ ] **Step 1: Viết test thất bại trong `tests/test_ytdlp_service.py`**

Kiểm tra các nhánh cốt lõi bằng cách mock factory tạo `YoutubeDL` (truyền `ydl_factory` hoặc monkeypatch `yt_dlp.YoutubeDL`):
- `test_resolve_youtube_url_honors_scope_and_explicit_tabs`:
  - `youtube.com/@shop` + `shorts` -> `youtube.com/@shop/shorts`
  - `youtube.com/@shop` + `all` -> `youtube.com/@shop`
  - `youtube.com/@shop/videos` + `shorts` -> giữ nguyên `youtube.com/@shop/videos`
- `test_limit_counts_archived_videos_and_updates_metrics_without_backfill` (Rule 1.A): Kênh có 4 video `v4, v3, v2, v1` (`v4, v3` đã trong `archive.txt`), chạy `mode="download", limit=2` -> chỉ duyệt 2 video mới nhất (`v4, v3`), cập nhật view mới vào `metadata.json`/Excel, không tải `v2, v1`.
- `test_pinned_old_videos_do_not_abort_before_five_consecutive`: Kênh có 2 video ghim cũ hơn `date_from` ở đầu, tiếp theo 2 video trong khoảng ngày, rồi 5 video cũ hơn `date_from` liên tiếp -> thu thập đúng 2 video trong khoảng ngày rồi dừng sớm.
- `test_youtube_all_tabs_cutoff_is_independent_per_tab`: Kênh YouTube `scope="all"` trả 2 tab lồng nhau (`Shorts`, `Videos`), tab `Shorts` kết thúc bằng 5 video cũ liên tiếp, tab `Videos` vẫn được duyệt và lấy video mới trong khoảng ngày.
- `test_download_selected_bypasses_archive_for_missing_file`: Video `v1` từng nằm trong `archive.txt` nhưng file `.mp4` không còn trên đĩa; gọi `download_selected(channel_dir, ["v1"])` tải lại thành công (không truyền `download_archive` cho `yt-dlp` khi tải chọn lọc), cập nhật `local_file` và `status="downloaded"`.
- `test_per_video_error_does_not_abort_channel`: 1 video ném exception private/login -> ghi `status="failed"` và `classify_ytdlp_error`, các video còn lại vẫn xử lý bình thường.

- [ ] **Step 2: Chạy test xác nhận thất bại**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_ytdlp_service.py -v`
Expected: FAIL với `ModuleNotFoundError: No module named 'app.ytdlp_service'`.

- [ ] **Step 3: Triển khai `app/ytdlp_service.py`**

- `resolve_youtube_url`: chỉ thêm `/shorts` cho URL gốc kênh YouTube (`/@handle`, `/channel/...`, `/c/...`, `/user/...`) khi chưa có path tab (`/shorts`, `/videos`, `/streams`, `/playlists`, `/watch`) và `scope == "shorts"`.
- `build_format_selector`:
  - `"1080p"`: `"bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/best[height<=1080][ext=mp4]/best[height<=1080]/best"`
  - `"720p"`: tương tự `height<=720`
  - `"480p"`: tương tự `height<=480`
  - `"best"`: `"bestvideo+bestaudio/best"` (kèm `merge_output_format="mp4"`).
- `classify_ytdlp_error`: nhận diện các thông điệp phổ biến (cần cookies/login, DPAPI/App-Bound Encryption, private/deleted, HTTP 429 rate-limit) sang thông báo tiếng Việt súc tích.
- `YtDlpService.process_channel`:
  - Pha 1 (duyệt danh sách): gọi `extract_info(target_url, download=False)` (hỗ trợ đệ quy tab lồng nhau cho YouTube `all`, reset biến đếm `consecutive_older = 0` khi sang tab mới). Nếu entry flat thiếu `upload_date` hoặc `description`/`view_count`, bổ sung `extract_info(entry_url, download=False)` (kiểm tra `cancel_event` trước mỗi bước).
  - Áp dụng lọc ngày (`date_from` / `date_to`, đếm 5 video cũ hơn `date_from` liên tiếp để dừng sớm) và cắt tối đa `limit` video hợp lệ đầu tiên (tính cả video đã có trong `archive.txt`).
  - Pha 2 (tải nếu `mode == "download"`): bỏ qua video đã có trong `archive.txt`, chạy `ydl.download([video_url])` từng video với `outtmpl` theo `build_video_filename`, `sleep_interval=sleep_min`, `max_sleep_interval=sleep_max`, `progress_hooks` phát event qua `on_event`, ghi `archive.txt` khi thành công.
  - Hợp nhất vào `metadata.json` (`merge_video_records` + `save_channel_metadata`) và gọi `export_channel_excel` (nếu gặp `ExcelLockedError`, trả về trong `ChannelProcessResult.excel_error` mà không làm mất `metadata.json`).
- `YtDlpService.download_selected`: đọc `metadata.json`, tải từng `video_id` được yêu cầu mà không gắn `download_archive` (bắt buộc tải lại kể cả đã từng nằm trong `archive.txt`), ghi bổ sung `archive.txt`, cập nhật `metadata.json` và xuất lại Excel.

- [ ] **Step 4: Chạy test xác nhận PASS và commit**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_ytdlp_service.py -v`
Expected: PASS (6 passed).

```bash
git add app/ytdlp_service.py tests/test_ytdlp_service.py
git commit -m "feat: add yt-dlp extraction, filtering, and download engine"
```

---

### Task 6: Sequential Background Job Runner & SSE Event Stream

**Files:**
- Create: `app/runner.py`
- Test: `tests/test_runner.py`

**Interfaces:**
- Consumes: `app/models.py`, `app/storage.py`, `app/ytdlp_service.py` (`YtDlpService`, `ChannelProcessResult`).
- Produces:
  - `class JobAlreadyRunningError(RuntimeError): pass`
  - `class JobRunner`:
    - `__init__(self, output_dir: Path, service: YtDlpService | None = None)`
    - `start_batch_job(self, req: BatchJobRequest) -> str`
    - `start_selective_download(self, channel_key: str, req: SelectiveDownloadRequest) -> str`
    - `cancel_current_job(self) -> bool`
    - `get_status(self) -> JobStatus`
    - `subscribe_events(self) -> queue.Queue[dict[str, Any]]`
    - `unsubscribe_events(self, q: queue.Queue[dict[str, Any]]) -> None`

- [ ] **Step 1: Viết test thất bại trong `tests/test_runner.py`**

```python
import time
from pathlib import Path
from app.models import BatchJobRequest, SelectiveDownloadRequest
from app.runner import JobAlreadyRunningError, JobRunner
from app.ytdlp_service import ChannelProcessResult


def test_runner_executes_urls_sequentially_and_isolates_channel_error(tmp_path: Path):
    calls = []
    class FakeService:
        def process_channel(self, url, **kwargs):
            calls.append(url)
            if "fail" in url:
                raise RuntimeError("Channel private")
            return ChannelProcessResult(channel_key="k1", channel_dir=str(tmp_path / "k1"), processed=2, succeeded=2, skipped=0, failed=0, cancelled=False)

    runner = JobRunner(tmp_path, service=FakeService())
    q = runner.subscribe_events()
    runner.start_batch_job(BatchJobRequest(urls=["https://tiktok.com/@fail", "https://tiktok.com/@ok"]))
    deadline = time.time() + 3
    while runner.get_status().running and time.time() < deadline:
        time.sleep(0.02)
    assert calls == ["https://tiktok.com/@fail", "https://tiktok.com/@ok"]
    status = runner.get_status()
    assert status.running is False
    assert status.succeeded == 2 and status.failed >= 1
    events = []
    while not q.empty():
        events.append(q.get_nowait())
    assert any(e["type"] == "job_done" for e in events)


def test_runner_rejects_concurrent_job_and_supports_cancel(tmp_path: Path):
    import threading, pytest
    entered = threading.Event()
    class SlowService:
        def process_channel(self, url, cancel_event=None, **kwargs):
            entered.set()
            while not cancel_event.is_set():
                time.sleep(0.01)
            return ChannelProcessResult(channel_key="k1", channel_dir=str(tmp_path / "k1"), processed=1, succeeded=1, skipped=0, failed=0, cancelled=True)

    runner = JobRunner(tmp_path, service=SlowService())
    runner.start_batch_job(BatchJobRequest(urls=["https://tiktok.com/@a"]))
    assert entered.wait(timeout=2)
    with pytest.raises(JobAlreadyRunningError):
        runner.start_batch_job(BatchJobRequest(urls=["https://tiktok.com/@b"]))
    assert runner.cancel_current_job() is True
    deadline = time.time() + 3
    while runner.get_status().running and time.time() < deadline:
        time.sleep(0.02)
    assert runner.get_status().running is False
```

- [ ] **Step 2: Chạy test xác nhận thất bại**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_runner.py -v`
Expected: FAIL với `ModuleNotFoundError: No module named 'app.runner'`.

- [ ] **Step 3: Triển khai `app/runner.py`**

- Dùng `threading.Lock` bảo vệ trạng thái `running` để từ chối job mới bằng `JobAlreadyRunningError` nếu đang có job chạy.
- Chạy `daemon=True` thread thực thi tuần tự từng URL trong `req.urls`, bắt exception từng kênh để ghi log lỗi (`level="error"`) và tiếp tục URL kế tiếp; kiểm tra `cancel_event.is_set()` giữa các URL.
- Broadcast các sự kiện JSON (`status`, `log`, `excel_locked`, `job_done`) tới mọi subscriber `queue.Queue` đang lắng nghe SSE.

- [ ] **Step 4: Chạy test xác nhận PASS và commit**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_runner.py -v`
Expected: PASS (2 passed).

```bash
git add app/runner.py tests/test_runner.py
git commit -m "feat: add sequential background JobRunner with cancel and SSE broadcast"
```

---

### Task 7: FastAPI REST/SSE Server & Local Windows Launcher Module

**Files:**
- Create: `app/api.py`, `app/server.py`
- Test: `tests/test_api.py`

**Interfaces:**
- Consumes: `app/models.py`, `app/storage.py`, `app/excel_exporter.py`, `app/cookies.py`, `app/runner.py`, `app/naming.py` (`is_path_within_root`).
- Produces:
  - `app/api.py`: `create_app(output_dir: Path, secrets_dir: Path, frontend_dist_dir: Path, runner: JobRunner | None = None) -> FastAPI`
  - `app/server.py`: `find_available_port(host: str = "127.0.0.1", start_port: int = 8765) -> int`, `main() -> None`

- [ ] **Step 1: Viết test thất bại trong `tests/test_api.py`**

```python
from pathlib import Path
from fastapi.testclient import TestClient
from app.api import create_app
from app.models import ChannelMetadata, VideoRecord
from app.storage import save_channel_metadata


def test_open_path_rejects_outside_output_dir(tmp_path: Path):
    out = tmp_path / "output"
    out.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    app = create_app(out, tmp_path / ".secrets", tmp_path / "dist")
    client = TestClient(app)
    resp = client.post("/api/open-path", json={"path": str(outside)})
    assert resp.status_code == 403


def test_channels_settings_cookies_and_export_excel_endpoints(tmp_path: Path):
    out = tmp_path / "output"
    cdir = out / "tiktok_shop"
    cdir.mkdir(parents=True)
    save_channel_metadata(
        cdir,
        ChannelMetadata(
            channel_key="tiktok_shop", platform="tiktok", channel_slug="shop",
            channel_name="Shop", channel_url="https://tiktok.com/@shop", updated_at="2026-12-15 21:00:00",
            videos={"v1": VideoRecord(video_id="v1", platform="tiktok", view_count=10, status="metadata_only")},
        ),
    )
    app = create_app(out, tmp_path / ".secrets", tmp_path / "dist")
    client = TestClient(app)

    assert client.get("/api/health").status_code == 200
    assert client.get("/api/channels").json()[0]["channel_key"] == "tiktok_shop"
    assert len(client.get("/api/channels/tiktok_shop").json()["videos"]) == 1
    assert client.post("/api/channels/tiktok_shop/export-excel").status_code == 200
    assert (cdir / "tiktok_shop.xlsx").exists()

    put_resp = client.put("/api/settings", json={"output_dir": str(out), "quality": "720p", "youtube_scope": "all"})
    assert put_resp.status_code == 200
    assert client.get("/api/settings").json()["quality"] == "720p"

    up = client.post("/api/cookies/upload", files={"file": ("cookies.txt", b"# Netscape HTTP Cookie File\n", "text/plain")})
    assert up.status_code == 200 and "path" in up.json()
```

- [ ] **Step 2: Chạy test xác nhận thất bại**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_api.py -v`
Expected: FAIL với `ModuleNotFoundError: No module named 'app.api'`.

- [ ] **Step 3: Triển khai `app/api.py` và `app/server.py`**

- `app/api.py`: cài đầy đủ các route:
  - `GET /api/health`
  - `GET /api/settings`, `PUT /api/settings`
  - `POST /api/cookies/upload`, `POST /api/cookies/check`
  - `POST /api/jobs` (409 nếu `JobAlreadyRunningError`), `POST /api/jobs/cancel`, `GET /api/jobs/status`, `GET /api/jobs/events` (`StreamingResponse` `text/event-stream`)
  - `GET /api/channels`, `GET /api/channels/{channel_key}`, `POST /api/channels/{channel_key}/download-selected`, `POST /api/channels/{channel_key}/export-excel` (trả `423 Locked` nếu `ExcelLockedError`)
  - `POST /api/open-path`: xác minh `is_path_within_root(target, active_output_dir)` -> 403 nếu sai, 404 nếu không tồn tại, gọi `os.startfile(str(target))` trên Windows.
  - Nếu `frontend_dist_dir` tồn tại, mount static files và trả `index.html` ở `/`.
- `app/server.py`: `find_available_port` thử bind `socket` từ `8765` trở lên trên `127.0.0.1`; `main()` khởi chạy `uvicorn.run(app, host="127.0.0.1", port=port)` và hẹn mở `webbrowser.open(f"http://127.0.0.1:{port}")`.

- [ ] **Step 4: Chạy test xác nhận PASS và commit**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_api.py -v`
Expected: PASS (2 passed).

```bash
git add app/api.py app/server.py tests/test_api.py
git commit -m "feat: add FastAPI REST/SSE endpoints and localhost launcher"
```

---

### Task 8: CLI Interface Sharing Core Engine

**Files:**
- Create: `app/cli.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `app/models.py`, `app/ytdlp_service.py` (`YtDlpService`, `ChannelProcessResult`).
- Produces:
  - `build_parser() -> argparse.ArgumentParser`
  - `run_cli(argv: list[str] | None = None, service: YtDlpService | None = None) -> int`

- [ ] **Step 1: Viết test thất bại trong `tests/test_cli.py`**

```python
from pathlib import Path
from app.cli import build_parser, run_cli
from app.ytdlp_service import ChannelProcessResult


def test_cli_parses_all_spec_flags_and_calls_service(tmp_path: Path):
    urls_file = tmp_path / "urls.txt"
    urls_file.write_text("https://youtube.com/@chan2\n# comment\n", encoding="utf-8")
    recorded = []
    class FakeService:
        def process_channel(self, url, **kwargs):
            recorded.append((url, kwargs))
            return ChannelProcessResult(channel_key="k", channel_dir=str(tmp_path), processed=1, succeeded=1, skipped=0, failed=0, cancelled=False)

    code = run_cli(
        [
            "--url", "https://tiktok.com/@chan1",
            "--urls-file", str(urls_file),
            "--mode", "download",
            "--limit", "10",
            "--date-from", "2026-01-01",
            "--date-to", "2026-12-31",
            "--youtube-scope", "all",
            "--quality", "720p",
            "--sleep-min", "1",
            "--sleep-max", "2",
            "--output-dir", str(tmp_path / "out"),
        ],
        service=FakeService(),
    )
    assert code == 0
    assert [u for u, _ in recorded] == ["https://tiktok.com/@chan1", "https://youtube.com/@chan2"]
    assert recorded[0][1]["youtube_scope"] == "all"
    assert recorded[0][1]["quality"] == "720p"
    assert recorded[0][1]["limit"] == 10
```

- [ ] **Step 2: Chạy test xác nhận thất bại**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_cli.py -v`
Expected: FAIL với `ModuleNotFoundError: No module named 'app.cli'`.

- [ ] **Step 3: Triển khai `app/cli.py`**

- `build_parser()`: khai báo đúng tất cả flags trong spec mục 5.5 (`--url` action `append`, `--urls-file`, `--mode`, `--limit`, `--date-from`, `--date-to`, `--youtube-scope shorts|all` default `shorts`, `--quality`, `--cookies-file`, `--cookies-browser`, `--sleep-min`, `--sleep-max`, `--output-dir`).
- `run_cli`: gộp danh sách URL (bỏ dòng trống và dòng bắt đầu `#`), xác định `cookie_source` từ `--cookies-file`/`--cookies-browser`, gọi tuần tự `service.process_channel(...)` cho từng URL, in tiến độ/lỗi rõ ràng và trả `0` nếu không có lỗi toàn phần, `1` nếu có kênh lỗi hoặc thiếu URL.

- [ ] **Step 4: Chạy test xác nhận PASS và commit**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_cli.py -v`
Expected: PASS (1 passed).

```bash
git add app/cli.py tests/test_cli.py
git commit -m "feat: add CLI interface sharing YtDlpService"
```

---

### Task 9: Vite + React + TypeScript + Ant Design Frontend & `start.bat`

**Files:**
- Create: `frontend/package.json`, `frontend/tsconfig.json`, `frontend/vite.config.ts`, `frontend/index.html`, `frontend/src/main.tsx`, `frontend/src/types.ts`, `frontend/src/api.ts`, `frontend/src/components/NewJobTab.tsx`, `frontend/src/components/ChannelsTab.tsx`, `frontend/src/App.tsx`, `frontend/src/components/__tests__/App.test.tsx`, `start.bat`, `README.md`

**Interfaces:**
- Consumes: REST & SSE endpoints từ `app/api.py` (`/api/settings`, `/api/cookies/upload`, `/api/cookies/check`, `/api/jobs`, `/api/jobs/cancel`, `/api/jobs/status`, `/api/jobs/events`, `/api/channels`, `/api/channels/{key}`, `/api/channels/{key}/download-selected`, `/api/channels/{key}/export-excel`, `/api/open-path`).
- Produces: Build tĩnh tại `frontend/dist/` được FastAPI phục vụ ở `/`, cùng `start.bat` ở thư mục gốc.

- [ ] **Step 1: Khởi tạo project Vite React TypeScript & cài Ant Design + Vitest**

Cài dependencies trong `frontend/`: `react`, `react-dom`, `antd`, `@ant-design/icons`, `dayjs`, devDependencies `typescript`, `vite`, `@vitejs/plugin-react`, `vitest`, `@testing-library/react`, `@testing-library/jest-dom`, `jsdom`. Cấu hình `vite.config.ts` (proxy `/api` sang `http://127.0.0.1:8765` lúc dev, môi trường test `jsdom`).

- [ ] **Step 2: Viết test thất bại trong `frontend/src/components/__tests__/App.test.tsx`**

Kiểm tra 2 luồng chính (mock `fetch` và `EventSource`):
- Render `App` với `ConfigProvider` tiếng Việt (`viVN`), hiển thị 2 tab `Tác vụ mới` và `Kênh đã quét`.
- Ở tab `Tác vụ mới`, nhập 2 link, giữ mặc định YouTube `Chỉ Shorts` và chất lượng `1080p`, bấm `Bắt đầu` -> gọi `POST /api/jobs` đúng payload và hiển thị dòng log nhận từ SSE.
- Chuyển sang tab `Kênh đã quét`, chọn kênh, tích chọn 1 video `metadata_only` qua `Table` `rowSelection`, bấm `Tải các video đã tích chọn` -> gọi `POST /api/channels/<key>/download-selected` đúng danh sách `video_ids`.

- [ ] **Step 3: Chạy Vitest xác nhận thất bại**

Run: `npm --prefix frontend test -- --run`
Expected: FAIL vì chưa có component triển khai.

- [ ] **Step 4: Triển khai các file Frontend (`types.ts`, `api.ts`, `NewJobTab.tsx`, `ChannelsTab.tsx`, `App.tsx`, `main.tsx`), `start.bat`, `README.md`**

- `App.tsx`: `ConfigProvider locale={viVN}`, layout gọn gàng 2 tab `Tác vụ mới` và `Kênh đã quét`.
- `NewJobTab.tsx`: Form nhập nhiều link, chế độ (`Chỉ quét metadata (ra Excel)` / `Tải video + cập nhật Excel`), `InputNumber` cho `limit`, `DatePicker.RangePicker` cho `date_from`/`date_to`, `Radio/Select` cho phạm vi YouTube (`Chỉ Shorts` mặc định / `Toàn bộ kênh`), chất lượng (`1080p` mặc định), độ trễ `min–max`, thư mục đầu ra, nguồn cookies (`Không dùng` / `Upload file cookies.txt` dùng Antd `Upload` / `Đọc từ trình duyệt`) + nút **Kiểm tra nhanh trạng thái cookies** hiển thị kết quả đếm theo 4 domain, nút **Bắt đầu** / **Dừng**, `Progress` bar và khung log màu theo loại sự kiện từ SSE `/api/jobs/events`.
- `ChannelsTab.tsx`: Danh sách kênh bên trái/trên + chi tiết bên phải gồm Antd `Table` (tìm kiếm tiêu đề/hashtag, sort ngày đăng/lượt xem/lượt thích, filter trạng thái, `rowSelection` cho phép chọn video tải lại kể cả `metadata_only`, `failed`, `skipped_archive`), và các nút **Tải các video đã tích chọn**, **Xuất lại Excel**, **Mở file Excel**, **Mở thư mục kênh**.
- `start.bat`: kiểm tra `.venv` (tự tạo & cài `requirements.txt` nếu chưa có), chạy `.\.venv\Scripts\python.exe -m app.server`.
- `README.md`: ghi rõ hướng dẫn chạy `start.bat`, lệnh CLI, và lưu ý xuất `cookies.txt` trên Windows cho Facebook/Instagram.

- [ ] **Step 5: Chạy toàn bộ test (Vitest + Pytest), build `frontend/dist`, xác minh FastAPI phục vụ SPA và commit**

Run:
1. `npm --prefix frontend test -- --run` -> Expected: PASS
2. `npm --prefix frontend run build` -> Expected: tạo `frontend/dist/index.html`
3. `.\.venv\Scripts\python.exe -m pytest -v` -> Expected: toàn bộ backend tests PASS (và bổ sung assert trong `tests/test_api.py` hoặc kiểm tra trực tiếp `GET /` trả `200` khi có `frontend/dist/index.html`).

```bash
git add frontend start.bat README.md
git commit -m "feat: add React Ant Design frontend, start.bat launcher, and README"
```
