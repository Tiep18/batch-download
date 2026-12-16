# Social Batch Downloader

Công cụ chạy cục bộ trên Windows để **quét metadata video ra Excel** và **tải video hàng loạt / chọn lọc** cho **TikTok, Instagram, Facebook, YouTube** dựa trên `yt-dlp`, FastAPI và giao diện Web React + Ant Design.

## Tính năng chính

- **Quét metadata hàng loạt ra Excel (`.xlsx`) tương thích Handle TT**: Xuất workbook gồm 3 sheet (`Videos`, `Skipped`, `Summary`), tách sẵn 5 cột chuẩn (`video_filename`, `title`, `description`, `tag`, `comment`) cùng thông tin thống kê chi tiết và danh sách video bị bỏ qua.
- **Mẫu xuất Excel (`ExportTemplate`) & Lọc thời lượng**: Cấu hình `Comment mặc định`, `Hậu tố mô tả`, `Tag bổ sung` và `Thời lượng tối đa (giây)` dùng chung cho mọi kênh hoặc ghi đè riêng từng kênh trên Web UI.
- **Lọc linh hoạt**: Giới hạn số video mới nhất mỗi kênh (`limit`), khoảng ngày đăng (`date_from`–`date_to`), và phạm vi YouTube (`shorts` mặc định hoặc `all`).
- **Tải video thông minh & an toàn**:
  - Hỗ trợ preset chất lượng `best`, `1080p` (mặc định), `720p`, `480p`.
  - Chống trùng lặp qua `archive.txt` và đồng bộ trạng thái thực tế trên ổ đĩa.
  - Xử lý tuần tự với độ trễ ngẫu nhiên (`sleep_min`–`sleep_max`, mặc định `2–5` giây) để giảm nguy cơ bị giới hạn tốc độ.
- **Tải chọn lọc trên Web UI**: Xem danh sách kênh đã quét, tìm kiếm theo tiêu đề/hashtag, sắp xếp theo lượt xem/lượt thích/ngày đăng, tích chọn các video chưa tải (`Chỉ metadata`, `Lỗi`, `Bỏ qua (Archive)`) để tải về sau.
- **Kiểm tra & tải lên Cookies cục bộ**: Kiểm tra nhanh số lượng cookie còn hạn theo 4 domain (`tiktok.com`, `instagram.com`, `facebook.com`, `youtube.com`) mà không gửi request mạng.

## Yêu cầu hệ thống

- **Windows 10 / 11**
- **Python 3.10+** (có `python` trong `PATH`)
- **ffmpeg** trong `PATH` (cần thiết để ghép video + âm thanh độ phân giải `1080p+` trên YouTube)
- **Node.js 20+** (chỉ cần nếu bạn muốn chỉnh sửa hoặc build lại mã nguồn `frontend/`)

## Khởi chạy nhanh 1-click (`start.bat`)

1. Nháy đúp chuột vào tệp `start.bat` ở thư mục gốc dự án (hoặc chạy `start.bat` từ Terminal).
2. Lần đầu chạy, `start.bat` sẽ tự tạo môi trường `.venv`, cài thư viện trong `requirements.txt`, kiểm tra `frontend\dist\index.html` (tự build nếu thiếu và có `npm`), rồi mở trình duyệt tại `http://127.0.0.1:8765` (tự tăng port nếu `8765` đang bận).

## Sử dụng qua CLI (`python -m app.cli`)

Kích hoạt `.venv` hoặc gọi trực tiếp Python trong `.venv`:

```powershell
# Chỉ quét metadata ra Excel cho kênh TikTok & YouTube Shorts (mỗi kênh tối đa 30 video)
.\.venv\Scripts\python.exe -m app.cli `
  --url "https://www.tiktok.com/@tenkenh" `
  --url "https://www.youtube.com/@tenkenh" `
  --mode metadata `
  --limit 30

# Tải video từ file danh sách URL với cookies.txt và lọc theo ngày đăng
.\.venv\Scripts\python.exe -m app.cli `
  --urls-file urls.txt `
  --mode download `
  --date-from 2026-01-01 `
  --date-to 2026-12-31 `
  --youtube-scope shorts `
  --quality 1080p `
  --cookies-file .secrets\cookies.txt `
  --sleep-min 2 `
  --sleep-max 5 `
  --output-dir output
```

Các tùy chọn chính của `python -m app.cli`:
- `--url`: Link kênh/trang cá nhân (có thể truyền nhiều lần).
- `--urls-file`: Đường dẫn file `.txt` chứa danh sách URL (mỗi dòng 1 link, dòng bắt đầu bằng `#` được bỏ qua).
- `--mode`: `metadata` (mặc định) hoặc `download`.
- `--limit`: Số lượng video khớp điều kiện tối đa mỗi kênh.
- `--date-from`, `--date-to`: Lọc ngày đăng định dạng `YYYY-MM-DD`.
- `--youtube-scope`: `shorts` (mặc định) hoặc `all`.
- `--quality`: `best`, `1080p` (mặc định), `720p`, `480p`.
- `--cookies-file` hoặc `--cookies-browser` (`chrome`, `edge`, `firefox`).
- `--sleep-min`, `--sleep-max`: Độ trễ giữa mỗi lượt tải (mặc định `2.0` và `5.0`).
- `--output-dir`: Thư mục lưu kết quả (mặc định `output`).

## Cấu trúc thư mục dữ liệu

```text
output/
  settings.json
  <platform>_<channel_slug>/
    videos/
      YYYYMMDD_<video_id>_<title_slug>.mp4
    metadata.json
    archive.txt
    <channel_key>.xlsx
```

> **Lưu ý khi mở Excel trên Windows:** Nếu bạn đang mở `<channel_key>.xlsx` trong Microsoft Excel khi tool cập nhật dữ liệu, Windows sẽ khóa file và tool sẽ báo cảnh báo `Excel đang bị khóa`. Cấu hình `metadata.json` (bao gồm `export_template`) vẫn được lưu an toàn; bạn chỉ cần đóng file Excel rồi bấm **Xuất lại Excel** trên giao diện Web.

## Cấu trúc file Excel (`.xlsx`) & Mẫu xuất Excel (`ExportTemplate`)

Mỗi kênh xuất ra tệp `<channel_key>.xlsx` gồm 3 sheet:

### 1. Sheet `Videos` (16 cột — sẵn sàng nhập vào Handle TT)
Chỉ chứa các video đã tải dạng `.mp4` (`status = downloaded`) và nằm trong giới hạn thời lượng (nếu có cấu hình `max_duration_seconds`), sắp xếp theo thứ tự từ cũ đến mới:
- **5 cột đầu tương thích trực tiếp với Handle TT:**
  1. `video_filename`: Tên file `.mp4` trong thư mục `videos/`.
  2. `title`: Tiêu đề rút gọn sạch hashtag (tối đa 100 ký tự).
  3. `description`: Nội dung mô tả đã loại bỏ hashtag, tự động nối thêm `description_suffix` (cách bởi dòng trống) nếu có.
  4. `tag`: Hashtag trích từ video gộp với `extra_tags`, bỏ ký tự `#`, khử trùng lặp không phân biệt hoa thường và giới hạn tối đa 500 ký tự chuẩn YouTube.
  5. `comment`: Giá trị `default_comment` từ mẫu xuất Excel (ví dụ link affiliate bình luận ghim).
- **11 cột tham khảo bổ sung:** `Link mở file`, `Ngày đăng`, `Thời lượng (giây)`, `Lượt xem`, `Lượt thích`, `Lượt bình luận`, `Chia sẻ`, `Video ID`, `Nền tảng`, `Tên kênh / User`, `Link gốc`.

### 2. Sheet `Skipped` (8 cột)
Ghi nhận các video chưa sẵn sàng để đăng (`Video ID`, `Tên file`, `Tiêu đề`, `Ngày đăng`, `Trạng thái tải`, `Lý do bỏ qua`, `Ghi chú lỗi`, `Link gốc`), bao gồm:
- Video chưa tải (`metadata_only`), bị bỏ qua theo archive (`skipped_archive`), tải lỗi (`failed`) hoặc không phải file `.mp4`.
- Video đã tải nhưng vượt thời lượng tối đa (`Vượt thời lượng tối đa (<duration>s > <max_duration_seconds>s)`).

### 3. Sheet `Summary`
Tổng hợp thông tin kênh, số lượng video sẵn sàng trên sheet `Videos`, số mục trên sheet `Skipped`, tổng lượt xem/lượt thích và thời điểm cập nhật gần nhất.

### 4. Cấu hình `ExportTemplate` (Mặc định chung & Riêng theo kênh)
- **Mẫu mặc định chung (`settings.json`):** Thiết lập tại tab **Tác vụ mới** → mục **Mẫu xuất Excel mặc định** (`Comment mặc định`, `Hậu tố mô tả`, `Tag bổ sung`, `Thời lượng tối đa (giây)` từ `1` đến `86400`), lưu bằng nút **Lưu mặc định**.
- **Mẫu riêng theo kênh (`metadata.json`):** Tại tab **Kênh đã quét**, chọn kênh rồi bấm **Mẫu xuất Excel** để cấu hình ghi đè riêng và bấm **Lưu & Xuất lại Excel**. Kênh có thể quay về kế thừa cấu hình chung bất kỳ lúc nào qua nút **Dùng lại mẫu mặc định chung** (`export_template: null`). Mẫu riêng của kênh luôn được giữ nguyên qua các lần quét/tải lại sau đó.

## Hướng dẫn lấy file `cookies.txt` trên Windows (Facebook / Instagram / TikTok)

Trên Windows, Chrome và Edge thường áp dụng mã hóa **App-Bound Encryption / DPAPI** hoặc khóa file cơ sở dữ liệu SQLite khi trình duyệt đang mở, khiến chế độ đọc cookie trực tiếp từ trình duyệt có thể thất bại. Cách ổn định nhất cho Facebook và Instagram là xuất file `cookies.txt`:

1. Mở **Google Chrome** hoặc **Microsoft Edge** và cài tiện ích mở rộng **Get cookies.txt LOCALLY**.
2. Đăng nhập vào tài khoản Facebook / Instagram / TikTok trên trình duyệt đó (khuyên dùng tài khoản phụ).
3. Truy cập trang chủ nền tảng cần tải, mở biểu tượng tiện ích **Get cookies.txt LOCALLY** và chọn **Export** để lưu thành file `cookies.txt` (định dạng Netscape).
4. Trên giao diện Web tab **Tác vụ mới**:
   - Chọn **Từ file cookies.txt**.
   - Kéo thả file `cookies.txt` vừa lưu vào khung tải lên (file được lưu cục bộ vào thư mục `.secrets/`, đã được gitignore).
   - Bấm **Kiểm tra nhanh trạng thái cookies** để xác nhận số cookie còn hạn cho từng domain trước khi bấm **Bắt đầu**.

## Chạy kiểm thử (Development)

```powershell
# Backend tests (truyền --basetemp=.pytest_cache/tmp nếu %TEMP% trên Windows gặp lỗi ACL/PermissionError)
.\.venv\Scripts\python.exe -m pytest -v --basetemp=.pytest_cache/tmp

# Frontend tests & build
Push-Location frontend; npm test -- --run; npm run build; Pop-Location
```
