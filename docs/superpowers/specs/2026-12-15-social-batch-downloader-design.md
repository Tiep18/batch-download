# Thiết kế: Social Batch Downloader (Công cụ tải & quét dữ liệu video mạng xã hội)

**Ngày tạo:** 2026-12-15  
**Quy mô dự án:** Dự án hoàn chỉnh từ đầu (Full project)  
**Trạng thái:** Đã phê duyệt

---

## 1. Mục đích & Lý do (Intent & Why)

Xây dựng một công cụ chạy local trên Windows sử dụng nền tảng `yt-dlp` để quét metadata và tải hàng loạt video từ link của một page, user hoặc kênh trên các mạng xã hội phổ biến (TikTok, Instagram, Facebook, YouTube Shorts và các nguồn khác mà `yt-dlp` hỗ trợ).

**Lý do thực tế:** Công cụ phục vụ **nghiên cứu đối thủ** và các công việc liên quan. Một kênh đối thủ thường có từ vài trăm đến hàng nghìn video và cần được theo dõi định kỳ. Việc tải mù toàn bộ sẽ rất tốn dung lượng và thời gian, đồng thời dễ tải trùng ở các lần kiểm tra sau. Vì vậy công cụ cần hỗ trợ:
- Quét danh sách và chỉ số tương tác (view, like, comment, share, ngày đăng, caption...) ra Excel để phân tích trước.
- Lọc theo số lượng mới nhất hoặc khoảng ngày đăng.
- Ghi nhớ video đã tải để lần sau chạy lại chỉ kéo video mới và cập nhật số liệu.

---

## 2. Mục tiêu, Ngoài phạm vi & Phản mục tiêu

### Mục tiêu (Goals)
- **Đầu vào linh hoạt:** Cho phép nhập 1 hoặc nhiều đường link page/user/kênh trong cùng một tác vụ.
- **Ba luồng thao tác chính:**
  1. **Chỉ quét metadata ra Excel:** Lấy thông tin và chỉ số video để soi đối thủ trước, chưa tải file video.
  2. **Tải video + xuất/cập nhật Excel:** Tải video về thư mục riêng của kênh và tạo/cập nhật file Excel đi kèm.
  3. **Tải chọn lọc:** Sau khi quét metadata và xem bảng trên giao diện, tích chọn riêng các video mong muốn để tải về và cập nhật vào Excel.
- **Bộ lọc & phạm vi:** Lọc theo số lượng video mới nhất (`limit`, tính trên N video mới nhất khớp bộ lọc ngày ở đầu kênh — cập nhật chỉ số cho cả N video và chỉ tải những video chưa có trong `archive.txt`) và/hoặc khoảng ngày đăng (`date_from` – `date_to`). Với link gốc kênh YouTube (dạng `youtube.com/@handle`), có tùy chọn phạm vi `Chỉ Shorts` (mặc định) hoặc `Toàn bộ kênh`; các link trỏ sẵn vào tab cụ thể (`/shorts`, `/videos`, `/streams`) luôn giữ nguyên. Cho phép chọn chất lượng tối đa (mặc định: MP4 tối đa 1080p; tùy chọn: Best / 1080p / 720p / 480p).
- **Chống tải trùng & cập nhật liên tục:** Ghi nhớ các video đã tải qua `archive.txt` theo từng kênh; chạy lại cùng kênh sẽ không tải lại video đã có, chỉ kéo video mới và cập nhật lại file Excel mà không làm mất dữ liệu cũ hoặc link mở file đã tải.
- **Hỗ trợ đăng nhập cho nền tảng khắt khe (Instagram, Facebook, TikTok):** Hỗ trợ nạp file `cookies.txt` (ưu tiên hàng đầu trên Windows) hoặc đọc cookies từ trình duyệt (Chrome/Edge/Firefox), kèm độ trễ ngẫu nhiên giữa các request (mặc định 2–5 giây) để giảm nguy cơ bị chặn.
- **Hai giao diện dùng chung một lõi (Dual interface):** Web App chạy local trên trình duyệt (khởi động nhanh bằng `start.bat`) và giao diện dòng lệnh CLI (`python -m app.cli`) dùng chung phần lõi Python.

### Ngoài phạm vi (Non-Goals)
- Không phải ứng dụng web deploy lên cloud hay phục vụ đa người dùng từ xa (chỉ chạy local và bind `127.0.0.1`).
- Không dùng trình duyệt tự động (Playwright/Selenium) để giả lập thao tác cuộn trang, đăng nhập tự động hay vượt CAPTCHA/login wall; thuần dùng `yt-dlp` và cookies do người dùng cung cấp.
- Không chỉnh sửa video, re-up hay xóa watermark ngoài khả năng mặc định của `yt-dlp`.
- Không sử dụng database bên ngoài; hệ thống file trong thư mục `output/` là nguồn dữ liệu chính.

### Phản mục tiêu (Anti-Goals)
- **Không sập cả lô vì lỗi đơn lẻ:** Một video bị ẩn/xóa hoặc một kênh lỗi (chết link, chặn login) không được làm dừng toàn bộ danh sách — phải ghi nhận lỗi cho mục đó và tiếp tục chạy các mục tiếp theo.
- **Không làm hỏng hoặc mất dữ liệu cũ:** Không ghi đè làm mất các dòng/link file video đã tải trước đó khi chạy lại, và không làm hỏng file `.xlsx` nếu người dùng đang mở file trên Windows.
- **Không tạo tên file lỗi trên Windows:** Tên file/thư mục phải xử lý sạch ký tự cấm, xuống dòng/emoji thừa và giới hạn độ dài để tránh lỗi đường dẫn Windows và lỗi mở hyperlink trong Excel.
- **Không treo giao diện khi chạy lâu:** Phải hiển thị tiến độ/log theo thời gian thực và hỗ trợ nút **Dừng (Cancel)** an toàn, vẫn lưu kết quả của những video đã xử lý trước khi dừng.

---

## 3. Ràng buộc & Môi trường (Constraints)

- **Môi trường máy đích:** Windows; máy đã có sẵn **Python 3.12**, **Node.js + npm** (dùng để build giao diện frontend), **`yt-dlp`**, **`ffmpeg`** và **`git`**.
- **Ràng buộc theo nền tảng:**
  - YouTube Shorts và TikTok công khai hoạt động ổn định với `yt-dlp`.
  - Instagram và Facebook thường yêu cầu đăng nhập (cookies) để lấy danh sách video của page/user và có thể thiếu một số trường metadata (ví dụ lượt chia sẻ). Mọi trường dữ liệu thiếu phải được xử lý an toàn (để trống), tuyệt đối không gây lỗi chương trình.
- **Ràng buộc cookies trên Windows:** Các phiên bản Chrome/Edge mới trên Windows áp dụng App-Bound Encryption và khóa file SQLite cookies khi trình duyệt đang mở, khiến tùy chọn đọc cookies trực tiếp từ trình duyệt (`--cookies-from-browser`) dễ thất bại. Do đó:
  - Dùng file `cookies.txt` (chuẩn Netscape) phải là phương án chính ổn định và được ưu tiên hướng dẫn.
  - Vẫn giữ tùy chọn đọc từ trình duyệt (Chrome/Edge/Firefox) cho trường hợp dùng được, kèm thông báo hướng dẫn cụ thể khi gặp lỗi khóa/mã hóa cookies.
- **An toàn chạy local:** Server web chỉ bind `127.0.0.1`. Các thao tác mở thư mục/file từ Web UI chỉ được phép mở đường dẫn nằm bên trong thư mục `output` đã cấu hình. File cookies tải lên qua Web UI lưu trong `.secrets/` (được đưa vào `.gitignore`).

---

## 4. Các hướng tiếp cận đã cân nhắc (Approaches)

1. **Hướng 1 — Web App chạy local (Python) + lõi CLI dùng chung *(Người dùng đã chọn)***
   - *Mô tả:* Một lớp web server Python nhẹ chạy local (`localhost`), mở bằng 1 cú click vào `start.bat`. Giao diện web cho phép dán nhiều link, cấu hình bộ lọc/cookies, xem log & tiến độ realtime, xem bảng chỉ số video đã quét và tích chọn tải về, kèm nút mở thư mục/file Excel. Phần lõi quét/tải/xuất Excel tách riêng nên có thể gọi trực tiếp qua CLI.
   - *Đánh đổi:* Có thêm lớp HTTP server nhẹ và UI web so với chạy dòng lệnh thuần, nhưng phù hợp nhất với bài toán soi chỉ số đối thủ trước khi quyết định tải.
2. **Hướng 2 — App Desktop Windows (CustomTkinter)**
   - *Mô tả:* Cửa sổ phần mềm Windows truyền thống, dễ đóng gói `.exe`.
   - *Lý do không chọn:* Kém linh hoạt cho bảng dữ liệu tương tác (tìm kiếm, sắp xếp theo view/like, tích chọn từng video) và tốn công bảo trì UI.
3. **Hướng 3 — CLI thuần Python**
   - *Mô tả:* Chạy hoàn toàn trên terminal với tham số hoặc file danh sách link.
   - *Lý do không chọn:* Bất tiện khi phải đổi bộ lọc, cookies thường xuyên và không có giao diện trực quan để xem nhanh chỉ số đối thủ trước khi tải.
*(Loại từ đầu: Electron/Node thuần vì cồng kềnh mà vẫn phải phụ thuộc `yt-dlp` bên ngoài và xử lý Excel kém thuận tiện hơn Python đã có sẵn trên máy.)*

---

## 5. Thiết kế chi tiết

> **Quy ước ghi chú:** Các phần không gắn nhãn là quyết định đã chốt từ trao đổi với người dùng; các phần gắn nhãn **(Đề xuất của mình)** là lựa chọn kỹ thuật chi tiết được đề xuất để cụ thể hóa thiết kế.

### 5.1. Công nghệ & Kiến trúc tổng quan *(Đề xuất của mình)*
- **Ngôn ngữ & môi trường:** Python 3.12 sử dụng virtual environment (`.venv`).
- **Lõi xử lý `yt-dlp`:** Gọi thư viện `yt-dlp` trực tiếp trong tiến trình Python (`yt_dlp.YoutubeDL`) để nhận `info_dict` đầy đủ, gắn `progress_hooks` cập nhật tiến độ từng video và hỗ trợ ngắt/hủy giữa chừng. Dùng `ffmpeg` sẵn có trên `PATH` để ghép video/audio thành chuẩn MP4.
- **Web Backend:** `FastAPI` + `uvicorn`, mặc định bind `127.0.0.1:8765` (tự động dò port trống kế tiếp nếu 8765 đang bận) và dùng **Server-Sent Events (SSE)** để đẩy log và tiến độ realtime lên trình duyệt.
- **Web Frontend *(Người dùng đã chốt)*:** Single-page app viết bằng **Vite + React + TypeScript + Ant Design (`antd`)** (ngôn ngữ tiếng Việt `viVN`), hỗ trợ bảng dữ liệu tương tác (`Table` sắp xếp, tìm kiếm, lọc trạng thái, `rowSelection` tích chọn tải chọn lọc), `DatePicker.RangePicker`, `Upload` kéo thả `cookies.txt`, `Progress` và `Alert/Notification`. Khi chạy thực tế, bản build tĩnh (`frontend/dist`) được FastAPI phục vụ trực tiếp nên `start.bat` vẫn chỉ chạy duy nhất 1 server Python.
- **Xuất Excel:** Thư viện `openpyxl`.
- **Khởi chạy nhanh:** File `start.bat` ở thư mục gốc để kích hoạt `.venv`, khởi chạy local server và tự mở trình duyệt tới đúng địa chỉ.

### 5.2. Cấu trúc thư mục đầu ra & Quy tắc đặt tên
Cấu trúc lưu trữ cho mỗi kênh/page trong thư mục `output/` (có thể thay đổi thư mục gốc trong cài đặt):

```text
output/
├── settings.json                       # (Đề xuất của mình) Cấu hình mặc định người dùng
└── <platform>_<channel_slug>/
    ├── videos/
    │   └── <YYYYMMDD>_<video_id>_<short_title_slug>.mp4
    ├── archive.txt                     # Ghi nhớ video đã tải cho yt-dlp (chống trùng)
    ├── metadata.json                   # (Đề xuất của mình) Kho dữ liệu hợp nhất theo video_id
    └── <platform>_<channel_slug>.xlsx  # File Excel báo cáo của kênh
```

**Quy tắc chuẩn hóa tên *(Đề xuất của mình)*:**
- Chuẩn hóa tên nền tảng về dạng ngắn gọn thống nhất: `tiktok`, `instagram`, `facebook`, `youtube` (quy các extractor phụ như `youtube:tab`, `tiktok:user` về tên gốc).
- **Quy tắc đặt `channel_slug` *(Đề xuất của mình)*:** Ưu tiên lấy từ ID/handle chuẩn do `yt-dlp` trả về (`uploader_id` hoặc `channel_id`, bỏ dấu `@` đầu nếu có), chỉ fallback sang đoạn slug từ URL nếu metadata không có ID. Nhờ vậy các biến thể URL của cùng một kênh (ví dụ có/không có query string hoặc `/shorts`) vẫn trỏ về cùng một thư mục `<platform>_<channel_slug>`, dùng chung `archive.txt` và `metadata.json`.
- Làm sạch tên kênh (`channel_slug`) và tiêu đề ngắn (`short_title_slug`): loại bỏ ký tự cấm của Windows (`< > : " / \ | ? *`), bỏ ký tự xuống dòng/control, gộp khoảng trắng, giới hạn `short_title_slug` tối đa 50 ký tự để tránh lỗi đường dẫn dài trên Windows.

### 5.3. Cấu trúc file Excel & Cơ chế gộp dữ liệu
Mỗi kênh có 1 file `<platform>_<channel_slug>.xlsx` gồm 2 sheet:

1. **Sheet `Videos`** *(Các cột nội dung đã chốt với người dùng; cột `Video ID`, `Ghi chú lỗi` và quy cách format là Đề xuất của mình)*:
   - Đóng băng hàng tiêu đề (row 1), bật bộ lọc `AutoFilter`, định dạng số `#,##0` cho các cột chỉ số, bật `wrap_text` cho cột mô tả và tự căn độ rộng cột hợp lý.
   - Danh sách 18 cột theo thứ tự:
     1. `Video ID`
     2. `Tên file video`
     3. `Link mở file` (hyperlink tương đối dạng `videos/<filename>` để di chuyển cả thư mục kênh vẫn mở được)
     4. `Tiêu đề`
     5. `Mô tả / Caption`
     6. `Hashtags` (tự động tách các `#tag` từ tiêu đề và mô tả, phân tách bằng dấu phẩy)
     7. `Ngày đăng` (`YYYY-MM-DD`)
     8. `Thời lượng (giây)`
     9. `Lượt xem`
     10. `Lượt thích`
     11. `Bình luận`
     12. `Chia sẻ`
     13. `Nền tảng`
     14. `Tên kênh / User`
     15. `Link gốc` (hyperlink URL video gốc)
     16. `Trạng thái tải` (`downloaded` / `metadata_only` / `skipped_archive` / `failed`)
     17. `Ghi chú lỗi`
     18. `Thời điểm quét` (`YYYY-MM-DD HH:MM:SS`)

2. **Sheet `Summary`** *(Đề xuất của mình)*:
   - Tóm tắt thông tin kênh: Tên kênh/User, Nền tảng, URL kênh gốc, Tổng số video đã quét, Số video đã tải, Tổng lượt xem, Tổng lượt thích, Thời điểm cập nhật gần nhất.

**Cơ chế gộp dữ liệu & chống hỏng file *(Đề xuất của mình)*:**
- File `metadata.json` đóng vai trò kho trạng thái của kênh, lưu map theo khóa `video_id`.
- Khi chạy lại cùng kênh:
  - Các chỉ số mới nhất (lượt xem, thích, bình luận, chia sẻ, mô tả, thời điểm quét) được cập nhật vào bản ghi.
  - Nếu video trước đó đã có trạng thái `downloaded` và file `.mp4` tương ứng vẫn tồn tại trong `videos/`, giữ nguyên `Tên file video`, `Link mở file` và trạng thái `downloaded` (kể cả khi lần này chỉ chạy quét metadata hoặc `yt-dlp` bỏ qua do nằm trong `archive.txt`).
  - **Trường hợp file `.mp4` đã bị người dùng xóa/di chuyển nhưng ID vẫn còn trong `archive.txt` *(Đề xuất của mình)*:** Trong các lần chạy tự động/theo lô thông thường, giữ nguyên `archive.txt` (không tự tải lại để tránh tải lại video bạn đã xem và xóa cho nhẹ ổ cứng), đặt `Trạng thái tải` là `skipped_archive` và để trống `Link mở file`. Nếu muốn tải lại, người dùng có thể tích chọn trực tiếp video đó ở Tab `Kênh đã quét` và bấm **Tải các video đã tích chọn** (cho phép tải lại mọi trạng thái `metadata_only`, `failed`, hoặc `skipped_archive` thiếu file).
- File `.xlsx` được dựng lại hoàn chỉnh từ `metadata.json` (sắp xếp theo `Ngày đăng` mới nhất lên đầu), ghi ra file tạm `.xlsx.tmp` rồi đổi tên thay thế (atomic replace) để tránh file hỏng giữa chừng.
- Nếu file `.xlsx` đang được người dùng mở trong Excel trên Windows (`PermissionError`), hệ thống ghi nhận lỗi rõ ràng trong log/UI mà vẫn giữ nguyên `metadata.json` và các video đã tải; người dùng chỉ cần đóng Excel và bấm nút **Xuất lại Excel** trên giao diện mà không phải quét/tải lại.

### 5.4. Cơ chế quét, lọc ngày & thực thi tác vụ
- **Hành vi `limit` khi chạy lặp lại với `archive.txt`:** `limit` giới hạn tối đa N video mới nhất (khớp khoảng ngày `date_from` – `date_to`) được duyệt từ đầu kênh/tab. Toàn bộ N video này đều được cập nhật metadata mới nhất vào `metadata.json` và Excel; ở chế độ tải video, chỉ những video trong nhóm N này chưa có trong `archive.txt` mới được tải về (không quét sâu ngược về lịch sử cũ hơn để tìm bù đủ N video tải mới).
- **Xử lý link kênh YouTube:**
  - Nếu người dùng dán link tab cụ thể (`/shorts`, `/videos`, `/streams`, `/playlists`), giữ nguyên đúng link đó.
  - Nếu người dùng dán link gốc của kênh (ví dụ `youtube.com/@handle`, `youtube.com/channel/UC...`), áp dụng tùy chọn phạm vi YouTube: **`Chỉ Shorts`** (mặc định, tự trỏ vào `/shorts`) hoặc **`Toàn bộ kênh`** (duyệt qua các tab lồng nhau của kênh).
  - *(Đề xuất của mình)* Khi chạy chế độ `Toàn bộ kênh`, duyệt độc lập từng tab với ngưỡng dừng `5 video cũ liên tiếp` riêng cho mỗi tab (để video cũ ở một tab không làm ngắt các tab khác) và áp dụng `limit` cho tổng số video hợp lệ của kênh trong lượt chạy đó.
- **Hai pha xử lý khi chạy *(Đề xuất của mình)*:**
  - *Chế độ Chỉ quét metadata:* Trích xuất danh sách video từ URL kênh (`extract_flat` kết hợp lấy chi tiết video khi cần đủ caption/chỉ số như view, like, comment, share) để thu thập metadata và xuất Excel.
  - *Chế độ Tải video + Excel:* Thu thập metadata theo bộ lọc, bỏ qua video đã có trong `archive.txt`, tải tuần tự các video hợp lệ với chất lượng đã chọn (kèm độ trễ ngẫu nhiên giữa các video, mặc định 2–5 giây), sau đó cập nhật `metadata.json` và `.xlsx`.
- **Xử lý video ghim (Pinned videos) khi lọc theo ngày *(Đề xuất của mình)*:** Trên TikTok hoặc YouTube Shorts, các video được ghim ở đầu kênh có thể cũ hơn mốc `date_from`. Vì vậy bộ lọc không dừng quét ngay khi gặp 1 video cũ hơn `date_from`, mà chỉ bỏ qua video ngoài khoảng ngày và dừng sớm nếu gặp **5 video liên tiếp** có ngày đăng cũ hơn `date_from` (hoặc khi đã đạt đủ `limit` video hợp lệ).
- **Thực thi tuần tự & Hủy an toàn *(Đề xuất của mình)*:** Tại một thời điểm chỉ chạy 1 tác vụ lô (lần lượt từng URL trong danh sách) trong background thread để tránh bị mạng xã hội khóa IP do tải song song quá mức. Nút **Dừng (Cancel)** gửi tín hiệu ngắt sau video/bước hiện tại và vẫn lưu toàn bộ dữ liệu đã xử lý vào `metadata.json` và `.xlsx`.

### 5.5. Phác thảo giao diện Web UI & CLI *(Đề xuất của mình)*

**Giao diện Web UI gồm 2 tab chính:**
1. **Tab `Tác vụ mới`:**
   - Ô nhập danh sách link (mỗi dòng 1 link page/user).
   - Chọn chế độ: `Chỉ quét metadata (ra Excel)` hoặc `Tải video + cập nhật Excel`.
   - Bộ lọc: Số video mới nhất (`limit`), Từ ngày (`date_from`), Đến ngày (`date_to`), Phạm vi link gốc YouTube (`Chỉ Shorts` mặc định / `Toàn bộ kênh`).
   - Cấu hình tải: Chất lượng (`Tối đa 1080p MP4` mặc định / `Best` / `720p` / `480p`), Độ trễ giữa các video (`min–max` giây), Thư mục đầu ra.
   - Nguồn Cookies: `Không dùng` / `Upload hoặc chọn file cookies.txt` / `Đọc từ trình duyệt (Chrome / Edge / Firefox)` + nút **Kiểm tra nhanh trạng thái cookies** *(Đề xuất của mình: kiểm tra cục bộ — xác nhận đọc/giải mã được file `cookies.txt` hoặc cookies trình duyệt mà không bị lỗi App-Bound Encryption trên Windows, đồng thời liệt kê số cookie còn hạn theo từng domain `tiktok.com`, `instagram.com`, `facebook.com`, `youtube.com`; không tự gửi request dò lên mạng xã hội để tránh nguy cơ bị checkpoint/khóa tài khoản)*.
   - Khu vực theo dõi trực tiếp: Thanh tiến độ tổng (kênh X/Y, video A/B), nút **Bắt đầu** / **Dừng**, khung log màu sắc theo từng sự kiện (thành công, bỏ qua do trùng, lỗi).
2. **Tab `Kênh đã quét`:**
   - Danh sách các thư mục kênh hiện có trong `output/` kèm tóm tắt số video đã quét / đã tải.
   - Khi chọn 1 kênh: hiển thị bảng danh sách video (có ô tìm kiếm theo tiêu đề/hashtag, sắp xếp theo ngày đăng / lượt xem / lượt thích, trạng thái tải).
   - Các nút thao tác nhanh: **Tải các video đã tích chọn** (tải bổ sung các video đang ở trạng thái `metadata_only`, `failed`, hoặc `skipped_archive` chưa có file trên máy), **Xuất lại Excel**, **Mở file Excel**, **Mở thư mục kênh**.

**Giao diện CLI (`python -m app.cli`):**
- Hỗ trợ truyền danh sách link qua `--url` (lặp lại nhiều lần) hoặc `--urls-file <path>`, `--mode metadata|download`, `--limit`, `--date-from`, `--date-to`, `--youtube-scope shorts|all` (mặc định `shorts`), `--quality`, `--cookies-file`, `--cookies-browser`, `--sleep-min`, `--sleep-max`, `--output-dir`.

---

## 6. Phần để ngỏ cho giai đoạn lập kế hoạch & triển khai (What's Left to the Builder)

- Cấu trúc chi tiết các module trong `app/` (core downloader, metadata/Excel exporter, task runner, web API) và bộ unit/integration tests trong `tests/` (mock `yt-dlp` cho luồng lọc, merge `metadata.json`, xuất Excel, sanitize tên file).
- Thiết kế bố cục chi tiết các component React + Ant Design tiếng Việt cho 2 tab Web UI.
- Đặc tả chi tiết các REST API endpoints và định dạng payload cho luồng SSE.
- Cấu hình số lần thử lại (retry) cho lỗi mạng tạm thời và bộ quy tắc nhận diện, phân loại thông báo lỗi dễ hiểu từ `yt-dlp` (lỗi cookies/login, lỗi private/xóa video, lỗi rate-limit).
