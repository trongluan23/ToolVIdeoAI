# Tiến độ AI Video Studio

## Tích hợp trình duyệt đăng nhập Douyin / Bilibili ngay trong app — 2026-12-09

- Thêm cửa sổ trình duyệt tích hợp [app/browser_login.py](app/browser_login.py) dùng `PySide6.QtWebEngineWidgets` / `QWebEngineProfile` sẵn trong `.venv` (lazy-import chỉ khi mở cửa sổ đăng nhập, không làm nặng khởi động app):
  - Hồ sơ riêng biệt trong `.studio/browser-profile/`, loại bỏ token `QtWebEngine/...` khỏi User-Agent, chuyển nhanh giữa **Douyin / Bilibili / YouTube**, hiển thị trực tiếp số cookie/trạng thái đăng nhập thu được theo thời gian thực.
  - Khi bấm **Lưu phiên & dùng để tải**, chỉ lọc và ghi nguyên tử cookie thuộc các tên miền cho phép (`douyin.com`, `iesdouyin.com`, `bilibili.com`, `youtube.com`, `google.com`) sang `.studio/session-cookies.txt` (định dạng Netscape tương thích `YoutubeDLCookieJar`), tự chọn nguồn cookie **Trình duyệt trong app** và không lưu nội dung cookie vào SQLite/log.
  - Thêm nút **Đăng nhập…** trực tiếp trên thanh **Nguồn video** (`Nhập URL`) và cặp nút **Đăng nhập trong app… / Xóa phiên** cùng trạng thái phiên trong **Cài đặt → Nâng cao**.
  - Giải phóng đúng thứ tự `QWebEngineView → QWebEnginePage → QWebEngineProfile` kèm `DeferredDelete` khi đóng để mở lại nhiều lần trong cùng phiên không khóa profile.
- Cập nhật [storage/download_settings.py](storage/download_settings.py), [workers/download.py](workers/download.py), [core/pipeline.py](core/pipeline.py), [app/cli.py](app/cli.py) hỗ trợ nguồn cookie `"app"` (sao chép sang file tạm rồi xóa ở `finally` khi tải).
- Kiểm thử xác minh:
  - `.venv\Scripts\python.exe -m compileall -q app core providers storage utils workers tests`: exit 0.
  - `.venv\Scripts\python.exe -m pytest tests/test_validation.py tests/test_downloader.py tests/test_network_guard.py tests/test_gui.py tests/test_timeline_ui.py -q --tb=short --basetemp=.studio/test-inapp-login-full`: **95 passed in 14.44s**, exit 0 (gồm test lọc tên miền cookie, tải thật vào `yt_dlp.cookies.YoutubeDLCookieJar`, kiểm tra `app_cookies_missing`, GUI mở đăng nhập & xóa phiên).
  - Smoke test `BrowserLoginDialog` mở/đóng 2 lần liên tiếp với `QWebEngineView` thật (`about:blank`): exit 0 (`BrowserLoginDialog double-open smoke OK`). Chưa kiểm thử đăng nhập tài khoản live của người dùng trên Douyin/Bilibili.

## Hỗ trợ tải URL Douyin và Bilibili (chuẩn hóa link, link rút gọn và cookie) — 2026-12-09

- **Xử lý mọi định dạng link Douyin & Bilibili** ([utils/validation.py](utils/validation.py), [workers/download.py](workers/download.py)):
  - Thêm `extract_url()` tách link `https://...` khi người dùng dán nguyên chuỗi chia sẻ từ ứng dụng Douyin/Bilibili (ví dụ `4.89 复制打开抖音... https://v.douyin.com/...`).
  - Thêm `normalize_source_url()` chuẩn hóa các link mà `yt-dlp` mặc định không khớp: Douyin `?modal_id=<id>`, `iesdouyin.com/share/video/<id>`, `m.douyin.com/share/video/<id>`, `/note/<id>` → `https://www.douyin.com/video/<id>`; Bilibili mobile `m.bilibili.com/video/BV...` → `https://www.bilibili.com/video/BV...` (giữ `?p=`).
  - Bổ sung tên miền hợp lệ (`m.douyin.com`, `iesdouyin.com`, `bili2233.cn`, `bili22.cn`, `bili23.cn`, `bili33.cn`, `t.bilibili.com`, `music.youtube.com`).
  - Thêm `resolve_target_url()` giải chuyển hướng link rút gọn (`v.douyin.com`, `b23.tv`, `bili2233.cn`...) thông qua `Urllib` đã bọc network guard, chuẩn hóa rồi kiểm tra lại allowlist trước khi gọi `yt-dlp`.
  - Ưu tiên luồng HTTPS (`format_sort: ["proto:https"]`) và tự nhận diện Node.js/Deno local cho `js_runtimes` (giữ nguyên `remote_components=set()`).
- **Hỗ trợ Cookie tùy chọn an toàn** ([storage/download_settings.py](storage/download_settings.py), [core/downloader.py](core/downloader.py), [core/pipeline.py](core/pipeline.py), [app/cli.py](app/cli.py), [app/views.py](app/views.py), [app/desktop.py](app/desktop.py)):
  - Lưu tùy chọn `cookie_source` (`none`/`file`/`firefox`/`edge`/`chrome`/`brave`) và đường dẫn `cookie_file` trong `.studio/download-settings.json` (không lưu nội dung cookie vào DB/log).
  - Khi dùng file `cookies.txt`, sao chép sang file tạm trong workspace của job và xóa ở `finally` để `yt-dlp` không ghi đè file gốc của người dùng.
  - Thêm thẻ **Tải video (Douyin / Bilibili / YouTube)** trong **Cài đặt → Nâng cao**, cờ CLI `--cookies` / `--cookies-from-browser`, và mở rộng `safe_error()` phân biệt rõ lỗi thiếu cookie, trình duyệt khóa cookie trên Windows (`cookie_browser_locked`), HTTP 403/412 và video không khả dụng.
- **Kiểm thử xác minh**:
  - `.venv\Scripts\python.exe -m compileall -q app core providers storage utils workers tests`: exit 0; 0 unused imports.
  - `.venv\Scripts\python.exe -m pytest tests/test_validation.py tests/test_downloader.py tests/test_network_guard.py tests/test_gui.py tests/test_timeline_ui.py -q --tb=short --basetemp=.studio/test-url-full`: **93 passed in 11.67s**, exit 0 (bao gồm test trích link chia sẻ Douyin/Bilibili, chuẩn hóa `modal_id`/`iesdouyin`/`m.bilibili`, giải redirect link rút gọn + chặn redirect ra domain ngoài allowlist, cấu hình cookie không lưu bí mật, phân loại lỗi `412`/`cookie_browser_locked`, và GUI enqueue từ chuỗi chia sẻ Douyin).
  - Đã kiểm tra ảnh chụp giao diện `Cài đặt → Nâng cao` (`09_settings_cookie.png`). Chưa chạy tải live trên Douyin/Bilibili vì cần cookie phiên thực tế của người dùng.

## Dọn và rút gọn mã nguồn không đổi logic/chức năng — 2026-12-08

- Xóa mã chết và import thừa trên toàn repo (0 unused imports): bỏ `ModelSelector`, `StudioWindow.translate_selected`, 9 import thừa ở `app/desktop.py`, import thừa ở `app/workbench.py`, `core/pipeline.py`, `core/region_subtitles.py`, `core/srt_narration.py`.
- Rút gọn cấu trúc lặp mà giữ nguyên toàn bộ logic, tín hiệu, mã lỗi và giao diện:
  - `app/desktop.py`: `2611 → 1536` dòng (gộp helper `_busy`, `_proc_running`, `_repolish`, `_confirm`, tái dùng `app.timeline.timecode`, nén `STYLE` CSS về dạng gọn một quy tắc/dòng).
  - `app/views.py`: `725 → 414` dòng (thêm factory gọn `combo`, `spin`, `form_box`, `hbox`).
  - `app/workbench.py`: `555 → 343` dòng (tái dùng các helper từ `app/views.py`).
  - `app/timeline.py`: `342 → 237` dòng; `app/cli.py`: `187 → 167` dòng; `storage/repository.py`: `242 → 224` dòng (tách `_revoke_downstream`, `_relink_source`).
  - Tổng mã nguồn `app/core/providers/storage/utils/workers`: **9,259 → 7,516 dòng** (giảm **1,743 dòng**, ~18.8%).
- Kiểm thử sau dọn code:
  - `.venv\Scripts\python.exe -m compileall -q app core providers storage utils workers tests`: exit 0.
  - `.venv\Scripts\python.exe -m pytest tests/test_cli.py tests/test_storage.py tests/test_validation.py tests/test_timeline_ui.py tests/test_translation_settings.py tests/test_segments_translation.py tests/test_translation_quality.py tests/test_translation_retry.py tests/test_incremental_translation.py tests/test_approximate_translation.py -q --basetemp=.studio/test-cleanup-fast`: **94 passed in 10.27s**, exit 0.
  - `.venv\Scripts\python.exe -m pytest tests/test_gui.py tests/test_timeline_ui.py -q --tb=short --basetemp=.studio/test-cleanup-gui`: **50 passed in 11.05s**, exit 0.
  - `.venv\Scripts\python.exe scripts/gui_smoke.py`: exit 0 (`GUI smoke passed: .studio/gui-smoke/result.json`).

## Tối ưu hóa giao diện desktop (mượt mà, dễ nhìn, rõ chức năng) — 2026-12-08

- **Độ mượt và hiệu năng UI (`app/desktop.py`, `app/workbench.py`, `app/timeline.py`, `app/views.py`)**:
  - Giảm truy vấn/cập nhật thừa trong vòng lặp `refresh_jobs` (chỉ đọc JSON và artifact một lần trong `workspace_selection_changed`, tránh ghi đè `details` và repaint timeline khi dữ liệu không đổi, điều chỉnh chu kỳ timer 1s khi có job chạy / 2.5s khi rảnh).
  - Bọc cập nhật bảng `jobs` và `editor` trong `setUpdatesEnabled(False/True)` và bật cuộn mượt từng pixel (`ScrollPerPixel`) cho thư viện video và bảng lời thoại.
  - Tối ưu `VideoPoster.resizeEvent` (scale nhanh khi kéo splitter rồi tinh chỉnh mượt bằng debounce 70 ms) và bỏ qua repaint `TimelinePanel` khi tab Timeline đang ẩn.
  - Thêm kéo chuột để tua trực tiếp (drag-to-scrub), trạng thái hover/tooltip chi tiết từng đoạn và nhãn tỷ lệ thu phóng (`1×`–`32×`) trên `TimelineCanvas`/`TimelinePanel`.
- **Trực quan, dễ nhìn và hiển thị rõ chức năng**:
  - Làm mới theme tối đồng bộ với phân cấp nền–khung–thẻ rõ ràng (`topBar`, `libraryPane`, `previewPane`, `toolPane`, `editDock`), slider phát video và zoom hiện đại, đồng hồ `Consolas` chống giật chữ, và badge trạng thái phân màu.
  - Sửa lỗi cắt chữ trên nút `+ Thêm video`, bỏ mũi tên thừa ở nút `...` trên từng dòng thư viện, bỏ viền lồng 3 lớp ở tab Cài đặt và căn chỉnh lại lề để không cắt nút/ô nhập liệu (kể cả ở kích thước tối thiểu `880×650`).
  - Thêm nút `Nhập URL` ngay cạnh `+ Thêm video`, nhãn trạng thái tổng trên thanh đầu, bộ đếm số video và `TaskRowDelegate` (chấm màu theo trạng thái: Bản sửa/Hoàn tất, Đang chạy, Chờ duyệt, Lỗi), nhóm rõ khối `XỬ LÝ TỰ ĐỘNG` và thẻ `QUY TRÌNH THỦ CÔNG`, cùng ô `Tìm lời thoại…` lọc nhanh theo dòng mà vẫn giữ nguyên chỉ mục chỉnh sửa.
- **Kiểm thử và xác minh**:
  - `.venv\Scripts\python.exe -m compileall -q app core providers storage utils workers tests`: exit 0.
  - `.venv\Scripts\python.exe -m pytest tests/test_gui.py tests/test_timeline_ui.py -q --tb=short --basetemp=.studio/test-ui-opt-gui`: **50 passed in 10.26s**, exit 0 (gồm test mới cho tìm kiếm lời thoại không làm lệch chỉ mục/lưu, nút `Nhập URL`, trạng thái thư viện rỗng, kéo tua timeline và nhãn zoom).
  - `.venv\Scripts\python.exe scripts/gui_smoke.py`: exit 0 (`GUI smoke passed: .studio/gui-smoke/result.json`); đã kiểm tra trực tiếp ảnh chụp native ở `1440×900` và `880×650` (`workbench-revised.png`, `editor-timeline.png`, `caption-options.png`, `project-compact.png`, cài đặt dịch & AI33). Không gọi cloud, không thay đổi DB thật.
  - Lưu ý môi trường: chạy `tests/test_gui.py` (Qt media) và `scripts/gui_smoke.py` (Windows Job Object) trong sandbox gặp lỗi handle/Job Object của Windows như đã ghi ở các lượt trước; chạy ngoài sandbox vượt qua toàn bộ.

## Dịch liên tục đến hết sau một lần bấm — 2026-12-08

- Luồng cũ đã duyệt toàn bộ nhóm nhưng dừng ngay mọi HTTP 429; một cue dài chạm token đầu ra cũng có thể dừng sau retry. Thêm phân loại giới hạn tần suất tạm thời với quota ngày/tín dụng/hạn mức 0. Throttle chờ theo Retry-After (số giây/ngày HTTP) hoặc Gemini retryDelay; thiếu chỉ dẫn tăng từ 30 đến 300 giây, tối đa 8 lượt/tổng 30 phút mỗi nhóm. Không tự bật billing, không vượt quota.
- Trong lúc chờ phát heartbeat/đếm ngược mỗi tối đa 5 giây, có thể hủy; giữ tiến độ/checkpoint và chuyển lại trạng thái dịch khi tiếp tục. Ngăn worker bị timeout vì im lặng khi chờ. Không gửi lại các ID đã thành công. Quota thật/key/quyền sai vẫn dừng có thông báo để người dùng xử lý; throttle kéo dài quá ngân sách dừng provider_rate_limit và cho tiếp tục sau.
- Gemini MAX_TOKENS được nhận diện trước parse JSON. Nhóm quá dài chia nhỏ; một cue quá dài cũng chia mảnh có ID/cache/kế hoạch lưu nguyên tử, ghép về ID/timestamp gốc. Retry không hợp lệ vẫn giới hạn; không dùng việc chia nhỏ để bỏ qua chế độ dịch nghiêm ngặt. Áp dụng chung cho dịch thủ công và pha dịch trong xử lý tự động.
- Kiểm thử mock: 40 nhóm đi qua throttle rồi hoàn tất trong cùng lượt; không dịch lại phần xong; hủy lúc chờ rồi tiếp tục; cắt đầu ra của một cue; checkpoint mảnh sau gián đoạn; quota cứng không retry; chờ có giới hạn; Gemini enum thực trong SDK đã cài; thông báo UI. Không gọi API cloud thật/không dùng credits/không sửa task thật.
- Nhóm dịch ban đầu **45 passed in 2.82s**. Toàn dự án `.venv/Scripts/python.exe -m pytest -q --basetemp=.studio/test-continuous-full`: **292 passed, 1 failed in 137.64s**; lỗi duy nhất Windows Job Object khi tạo preview SRT. Chạy lại toàn nhóm SRT cùng GUI/dịch sau chỉnh UI cuối: **101 passed in 24.21s**, exit 0 (`--basetemp=.studio/test-continuous-final`). Compileall app/core/providers/tests exit 0. README và thông báo xác nhận đã cập nhật; chưa xác nhận live với quota tài khoản người dùng.

## Hiển thị nút xử lý tự động — 2026-12-07

- Ảnh người dùng ở màn hình video mới chỉ đang xem trước; nút tự động trước đây bị giấu theo toàn bộ task tools. Chuyển lựa chọn phụ đề/nút tự động/tiếp tục/hướng dẫn vào khối ghim đầu bảng Xử lý, ngoài vùng cuộn. Video mới vẫn thấy nút mờ kèm bước tải/nhập trước; nhập xong bật trên cùng task. Trong lúc task bận không cho khởi chạy trùng.
- Khi mở app, mặc định Tải / nhập video, không khôi phục mode nhận diện/dịch cũ khiến người dùng bỏ qua bước nhập. Không tự chạy AI, không thay đổi task cũ. README cập nhật vị trí/thứ tự thao tác.
- `.venv/Scripts/python.exe -m pytest tests/test_gui.py -q --basetemp=.studio/test-pinned-auto-final`: **43 passed in 17.83s**, exit 0. Test mới kiểm tra draft/nguồn đã nhập và cuộn hết bảng ở 1280×850, 880×650 vẫn thấy nút dùng được. Chụp/xem ảnh native `.studio/manual-boundaries-ui/subtitle-style-880.png` xác minh khối ghim. Chỉ dùng DB/video tự tạo, không sửa task thật, không gọi Gemini/AI33.

## Kiểu/cỡ chữ tự động theo phụ đề gốc — 2026-12-07

- OCR v6 lưu riêng khung một dòng chữ và timestamp từ các mẫu đã đối chiếu lời thoại, không dùng chiều cao cả khối hai dòng để suy ra cỡ chữ. Chuyển tọa độ proxy về hình nguồn, giới hạn tối đa 12 mẫu.
- Thêm `core/source_subtitle_style.py`: so hình chữ với các phông Trung đã cài trên Windows, đo chiều cao và quy đổi sang cỡ ASS 1080p. Chỉ áp dụng khi ít nhất 3 mẫu rõ đồng thuận; phông thiếu ký tự Việt dùng phông Việt cùng kiểu. Không tải model, không gọi cloud. Thiếu bằng chứng/dependency/phông hoặc cỡ ngoài 24–96 dùng định dạng người dùng làm dự phòng. Font từ ảnh chỉ là ước lượng, `exact_font=false`, không tuyên bố nhận đúng phông thiết kế.
- Luồng tự động ưu tiên kiểu/cỡ đo được, giữ màu người dùng. Transcript cũ thiếu bằng chứng kiểu chữ được quét mẫu local ở bước phụ đề. Lưu kết quả/lý do trong `automatic-subtitles.json`; hộp xác nhận và README nêu rõ cách xử lý/dự phòng. Chèn thủ công vẫn dùng lựa chọn của người dùng, bản dịch dài vẫn fit vùng.
- Kiểm thử phép đo trên video tự tạo dùng Microsoft YaHei/SimSun: nhận đúng họ phông, cỡ sai lệch không quá 3 đơn vị ASS trong fixture. Kiểm thử thiếu mẫu, nền không có chữ, thiếu cv2, OCR hai dòng, tích hợp kế hoạch phụ đề; không suy rộng thành KPI trên video thực tế. Nhóm đo chữ cuối **5 passed in 0.60s**; compileall exit 0. Không sửa task thật hoặc gọi Gemini/AI33 live.
- Toàn dự án: `.venv/Scripts/python.exe -m pytest -q --basetemp=.studio/test-source-style-full` — **279 passed in 147.87s**, exit 0. Bài kiểm tra thiếu cv2 bổ sung trong lượt chạy được xác minh riêng ở nhóm 5 bài cuối nêu trên.

## Phạm vi xử lý tự động và định dạng phụ đề — 2026-12-07

- Nhập/tải và xuất MP4 do người dùng thao tác thủ công. Bỏ chế độ tự động khỏi biểu mẫu video mới; mặc định chỉ tải/nhập. Task đã nhập có nút Xử lý tự động: nhận diện + OCR → dịch → AI33 từ SRT → ghép âm → chèn phụ đề, dừng ở Bản sửa. Tái sử dụng kết quả hợp lệ/checkpoint trên cùng task; lỗi/câu hoàn toàn chưa rõ vẫn dừng để kiểm tra. Checkpoint cũ ở export được kết thúc ở preview, không tự xuất.
- Core yêu cầu source artifact có hash hợp lệ trong workspace sở hữu trước khi xử lý. Bước speech đọc trực tiếp nguồn đã nhập, không nhập/tải lại. Có kiểm thử ngăn gọi download/copy/export trong luồng tự động; xuất thủ công sau hoàn tất vẫn tạo H.264/AAC MP4 qua nút riêng.
- Thêm chọn phông Windows, cỡ 24–96 theo khung 1080p và màu qua hộp chọn native. Lưu định dạng trong kế hoạch phụ đề/task, dùng chung cho thủ công/tự động; ASS đo theo file font thực tế, tự xuống dòng/fit và giữ viền đen. Kiểm tra font/màu trước luồng tự động để tránh lỗi sau khi đã dùng credits. Qt offscreen nạp font được chọn từ Windows để không âm thầm thay font trong kiểm thử.
- Kiểm thử toàn dự án: `.venv/Scripts/python.exe -m pytest -q --basetemp=.studio/test-manual-boundaries-full` — **273 passed in 138.17s**, exit 0. FFmpeg thực tế kiểm tra chữ vàng/phông tùy chỉnh, giữ audio, timestamp, không tự xuất và vẫn xuất thủ công được. `compileall -q app core providers storage utils workers tests` exit 0. Lượt sandbox đầu gặp Windows invalid handle khi Qt mở media; lượt ngoài sandbox hoàn tất toàn bộ.
- Sau chỉnh nạp font/khôi phục lựa chọn mỗi task: GUI **42 passed in 14.27s**, exit 0 (`tests/test_gui.py --basetemp=.studio/test-manual-style-gui-final`). Chụp/xem UI native 1280×850 và 880×650 trong `.studio/manual-boundaries-ui`, dùng video tự tạo và DB riêng; kiểm tra font chỉnh được trước khi dịch, không cho áp dụng phụ đề khi chưa có bản dịch. README đã cập nhật thao tác mới. Không sửa task/video thật, không gọi Gemini/AI33 live; kiểm thử provider bằng mock, chưa xác nhận end-to-end cloud có tính phí.

## Hoàn thiện Google Docs hướng dẫn sử dụng — 2026-12-05

- Đọc và cập nhật trực tiếp tài liệu 1xU8RW5R7hDJtDdKskuom88nul3MvxemUv8obVQfF6Ik qua Google Drive/Docs connector. Sao lưu trước sửa thành bản 1smvz1f8zsritis7LH4OL7W_8D5QzA2raJvlT_dJs8tI. Giữ tiêu đề, cấu trúc giới thiệu và font Times New Roman; sửa mô tả nhập phụ đề ngoài/Full HD cho đúng khả năng thực tế.
- Bổ sung 11 mục thao tác: khởi động/bố cục, dịch/STT, nhập video, duyệt nguồn/dịch, AI33, nhập giọng sẵn, giảm âm gốc, dải đen, vùng che/cắt thật, xuất/thư mục, lỗi và checklist bàn giao. Ghi đúng giới hạn A–Z/OCR/SRT ngoài, file bắt đầu 00:00, không tự nâng độ phân giải, tạo lại AI33 cần áp dụng lại phụ đề và có rủi ro mất liên kết preview cũ.
- Chụp 11 ảnh native app bằng capture_manual.py từ bản sao dữ liệu riêng, không chạy STT/dịch/TTS hoặc sửa DB thật, API key trống. Chèn ảnh inline và chú thích thật vào Google Doc, không chỉ đính link; heading native và đánh số 1–3/3.1–3.11. Mã soạn thảo/nội dung có cấu trúc và ảnh ở .studio/documentation.
- Xuất PDF Google Docs, raster và xem đủ 12 trang; sửa lỗi số mục do list kế thừa, font/style, ngắt trang mục hướng dẫn; kiểm tra lại bản cuối 12 trang, 11 ảnh, 11 mục mới, 0 trang trống/placeholder. guide-final.pdf và verification.json lưu nội bộ. Không sửa chức năng ứng dụng hoặc gọi API tạo giọng.

## Dải đen trên/dưới giữ nguyên khung theo ảnh mẫu — 2026-12-05

- Hoàn tất: full suite **219 passed in 96.27s**, exit 0. Sau ghim nút áp dụng ở cuối bảng Xử lý để luôn nhìn thấy khi mở phụ đề: GUI **35 passed in 11.46s**, smoke exit 0; kiểm tra lại hai luồng dải đen/chọn vùng sau chỉnh enable guard **2 passed in 2.40s**. Compileall exit 0. Đã xem caption-options.png và frame bands-1.png (hình nguồn nguyên kích thước, hai dải đen, chữ trắng nằm trong dải dưới). Không gọi cloud, không đổi dữ liệu dự án thật.

- Người dùng làm rõ “crop” là phủ đen mép trên/dưới rồi đặt phụ đề trong dải đen dưới, không cắt bỏ khung. Sao lưu mã tại `.studio/recovery/before-caption-bands-20261205-093940/source.zip`. Thêm mask_mode=bands ngay trong Che chữ gốc; dải trên 0–40%, dưới 8–40%, mặc định 6%/10%. Không yêu cầu kéo vùng, tự tính vùng chữ trong dải dưới có lề ngang; tự wrap/fit theo engine ASS hiện có.
- Render hai drawbox đen kín toàn chiều ngang trên hình gốc, rồi ASS trong dải dưới. Bỏ qua/reset crop thật về 0 khi dùng bands, giữ nguyên W/H/FPS/duration/audio và nội dung phần giữa. Kiểu blur/black tự chọn vùng vẫn giữ; cắt bỏ pixel chuyển nhãn Cắt hình thật · nâng cao và ẩn trong mode bands để tránh nhầm. UI ẩn nút kéo vùng và mức mờ, hiện hai độ cao dải; nút áp dụng dùng được không cần region.
- Tham số band_top/band_bottom lưu theo task, truyền đầy đủ khi tiếp tục, trộn lại, nhập giọng. Dự án cũ chưa có fields vẫn đọc được; không sửa/render lại video thật. Chưa thêm header/logo/chữ thương hiệu như ảnh mẫu vì yêu cầu chỉ là che đen và phụ đề.
- Kiểm thử tập trung **12 passed in 12.50s**: pixel đen ở mép, chữ chỉ trong dải dưới, phần giữa gần nguồn, 640×360 giữ nguyên sau export MP4, PCM không đổi, source hash giữ nguyên; top=0 hoặc10, không cần ROI, bỏ crop30% còn lưu0 khi bands; GUI bấm áp dụng không kéo, import giữ band8/20. Kiểm thử cũ trước đó 9 passed. Đang chạy full regression và kiểm tra ảnh UI.

## Phủ đen vùng phụ đề và crop mép trên/dưới — 2026-12-05

- Xác nhận cuối: **216 passed in 95.84s**, exit 0; compileall và GUI smoke Qt/QProcess exit 0. Đã xem ảnh caption-options.png cùng ba khung hình FFmpeg thật (đen không crop, đen+crop, blur+crop) ở `.studio/caption-modes-qa`. Không gọi API hoặc sửa/render lại các video thật hiện có.

- Sao lưu mã tại `.studio/recovery/before-caption-modes-20261205-092206/source.zip`. Thêm Che chữ gốc: Làm mờ/Phủ đen và nhóm Crop mép trên/dưới 0–40% mỗi mép. Chế độ mặc định cũ vẫn blur, crop=0; không sửa các task hoặc render lại video thật. Hướng dẫn nét đứt và vùng tối trên ảnh nguồn khi chọn vùng thể hiện phần bị cắt; nút Khôi phục hình gốc bỏ cả che/phụ đề/crop và giữ âm trộn.
- Core render crop trước, đổi tọa độ vùng phụ đề sang khung còn lại, che bằng Gaussian blur hoặc drawbox đen kín rồi ASS tiếng Việt. Vùng cắt một phần được lấy giao với hình còn lại; nếu mất hết vùng hoặc câu không vừa thì báo lỗi, không cắt chữ. Cắt theo hàng pixel chẵn, giữ chiều rộng/FPS/thời gian/audio, giảm chiều cao thật, không kéo giãn/upscale. Kiểm tra FFprobe theo kích thước mới; export MP4 dùng preview nên giữ đúng crop. Khôi phục dựng lại từ source bất biến.
- Lưu mask_mode/crop_top/crop_bottom trong plan; tiếp tục công việc, remix và import local voice truyền lại đầy đủ. UI vô hiệu hóa mức mờ khi Phủ đen và reset crop về 0 khi khôi phục. Bản cũ giữ nguyên do tạo preview mới và publish sau thành công.
- Kiểm thử tập trung **11 passed in 19.72s**: đo pixel vùng đen trước cue/white text trong cue, crop 640×360→640×252, PCM không đổi, FPS/thời lượng và H264/AAC export, restore khớp frame gốc, validate và mất vùng chọn, GUI chọn kiểu/giá trị, giữ cấu hình khi remix/import. Lượt đầu 3 test mới so sánh avg_frame_rate chuỗi 24/1 quá chặt; MP4 stream-copy có avg 8000/333 do timebase đã biết, đổi sang sai số <=.05 FPS và vẫn kiểm tra r_frame_rate=24/1. Không đổi thuật toán FPS. Đang chạy hồi quy toàn bộ.

## Ghép hai file giọng cũ theo yêu cầu người dùng — 2026-12-05

- Hoàn tất cả hai, exit 0. TestVideo_2: H264 1920×1080, 209.653 giây, true peak -1.5 dBTP, clipped_samples=0. Kiểm tra SHA256 preview/dubbed_audio/external_voice/source/translation của cả hai đúng DB, preview input_hash đúng reference, bản dịch byte-identical với backup, file WAV đặt tên đúng hash voice gốc. Báo cáo `.studio/attached-existing-voices.json` lưu kết quả và đường dẫn backup; hai job completed, không tạo task mới, không gọi cloud. Các preview cuối có phụ đề tại output/previews; người dùng chọn Bản sửa để phát hoặc xuất MP4.

- Xác định hai dự án thiếu preview: Test_Video (bb5009b87d0641fdabf9da1beac03fcf) và TestVideo_2 (d2c6d239d344455491f44f0c8c3c4c59). TestVideo_3 đã có giọng/preview/render nên giữ nguyên. Hai voice cache cũ dài khoảng 20.967 giây và 209.653 giây; đối chiếu SRT cũ thấy nội dung không trùng bản dịch vừa sửa. Người dùng được thông báo rõ và chọn “Ghép hai file cũ đang có”; không tái tạo giọng hoặc gọi API.
- Tạo bản âm thanh có tên phù hợp tại output/audio/Test_Video_thuyet_minh.wav và TestVideo_2_thuyet_minh.wav, hash trùng timeline.wav của đúng job. Giữ cache và file gốc, không đổi đường dẫn canonical cũ. Script thao tác local `.studio/attach_existing_voices.py` giữ workspace lock, sao lưu DB/JSON/snapshot trước thay đổi, preflight font/vùng phụ đề mới, ghép bằng prepare_import/run_job trên cùng hai ID với nền original/medium/gain 1 hiện có. Dựng lại vùng phụ đề đã lưu, giữ bản dịch hiện tại dù khác giọng cũ theo lựa chọn đã xác nhận.
- Test_Video đã hoàn tất: H264 1080×1080, 20.967 giây, PCM stereo; audio QA clipped_samples=0, true peak -1.76 dBTP, nền constant. TestVideo_2 đang dựng phụ đề; sẽ xác minh artifact/hash và thời lượng sau khi xong. Không tự xuất/ghi đè MP4 cũ.

## Nhập file thuyết minh vào video — 2026-12-05

- Compileall và GUI smoke Qt/QProcess exit 0; đã xem ảnh workbench-revised.png, nút nhập file hiện trực tiếp trong bảng Xử lý và bố cục vẫn gọn ở 1440×900/880×650.

- Sao lưu mã tại `.studio/recovery/before-import-narration-20261205-085808/source.zip`. Thêm core/import_narration.py và nút “Thêm file thuyết minh…” trong bảng Xử lý cho task có source. File WAV/MP3/M4A… đọc bằng FFmpeg, worker chạy nền; không STT/dịch/credentials/AI33, không tạo task mới và không sửa file âm thanh gốc. Hỗ trợ video chỉ tải/nhập, chưa có transcript/translation.
- Snapshot size/mtime lúc queue, copy/hash kiểm tra trong worker, xác minh source/reference trước/sau ghép. WAV mono 48 kHz bắt đầu từ 00:00; giữ nhịp sẵn có, không suy diễn căn từng câu. Dùng padding/kiểm tra phần dư có sẵn: đệm im lặng cuối file ngắn, chỉ bỏ đuôi đã xác minh gần im lặng; file dài còn tiếng báo import_voice_overflow. Trộn/chuẩn hóa/kiểm clipping bằng pipeline hiện có, âm gốc nhỏ cố định theo cài đặt, UI nhập file không chạy Demucs.
- Xuất WAV/âm trộn/report vào audio, preview vào previews với tên duy nhất; chỉ công bố artifact sau thành công, lỗi/hủy trước đó giữ preview cũ. external_voice giữ riêng, không giả transcript/translation hoặc TTS provider. Export/GUI dùng preview_reference để hỗ trợ video không bản dịch; trộn lại file local và chèn lại vùng phụ đề hiện có không gọi AI33. Chuyển sang tạo giọng AI33 bỏ cờ nguồn giọng external. Timeline vẽ file trên track A1, status/resume phân biệt ghép local với dịch/TTS.
- Lượt đầu probe âm thanh bằng probe video bị từ chối; sửa sang audio_duration chuyên dụng và thông báo file local. Kiểm thử mới WAV/MP3, padding, mix constant/no clipping, MP4 H264/AAC, cùng task/no transcript/no API, trộn lại, giữ phụ đề, file dài/có thay đổi/hủy giữ preview cũ. GUI test bấm nút chọn MP3, worker thật và xem trước/xuất bật, không đọc API key.
- Kết quả **212 passed in 87.76s**, exit 0, full pytest `.studio/ivfull-<unique>`; 4 test tích hợp core riêng qua trước đó. Không chạy xử lý hoặc API trên video thật của người dùng. Giới hạn: bắt đầu 00:00, không có chỉnh offset/co giãn tự động từng câu; file quá dài còn lời cần chỉnh bên ngoài trước khi ghép.

## Chia đầu ra lời thoại và âm thanh — 2026-12-04

- Xác nhận cuối: **207 passed in 60.93s**, exit 0, full pytest với basetemp ngắn `.studio/of-<unique>`; compileall exit 0. Có kiểm thử FFmpeg thật cho audio/preview/phụ đề/xuất, provider mock chỉ trong test. Đã tạo các thư mục mặc định transcripts/audio/previews cạnh videos; không chạy xử lý/call API trên task thật.

- Tập trung định tuyến output_directory trong storage/output_paths.py: transcripts chứa transcript/translation/partial JSON, narration.srt và dubbed_segments.json; audio chứa narration.wav/timeline.wav/dubbed_audio.wav cùng report; previews chứa preview và preview có phụ đề. Video xuất giữ videos. Thư mục được tạo khi dùng, tôn trọng output_dir từng task.
- Cập nhật đường xuất mới trong nhận diện/dịch, lưu duyệt, tiếp tục/khôi phục dịch, TTS liên tục/theo đoạn/SRT, trộn lại và phụ đề. File canonical/cache vẫn trong workspace; đọc kết quả cũ qua artifact path nên không cần sửa DB hoặc di chuyển file cũ. Không gọi API hoặc xóa dữ liệu người dùng.
- Bổ sung kiểm tra trong các test pipeline speech/SRT/narration: thư mục đích đúng, WAV/SRT thực được xuất, preview trỏ thư mục riêng; vẫn kiểm tra cache không gửi lại AI33 và cùng task. Đang chạy full regression.

## Tách thư mục video xuất — 2026-12-04

- Kết quả: **6 passed in 3.88s**, exit 0: `pytest tests/test_video_export.py tests/test_gui.py::test_revised_preview_auto_attaches_and_edit_invalidates_it -q --tb=short -p no:cacheprovider --basetemp .studio/export-folder-01`. Đã tạo thư mục mặc định `output/videos`; không xuất hoặc di chuyển video thật của người dùng.

- Hộp Xuất video mặc định lưu vào `<output_dir>/videos` và tạo thư mục trước khi mở hộp lưu. Với cấu hình mặc định là `output/videos`. Người dùng vẫn đổi tên/nơi lưu được; giữ nguyên lựa chọn có xác nhận ghi đè và bảo vệ nguồn/workspace. Không di chuyển file đã xuất, không sửa task/provider hoặc tạo giọng mới.
- Điều chỉnh kiểm thử GUI xuất thật: dùng thư mục kết quả Unicode trong tmp, kiểm tra đường dẫn mặc định và thư mục đã tạo, xuất MP4 thật vào thư mục videos, giữ kiểm tra cùng task và vô hiệu hóa preview/render sau sửa dịch. Đang chạy kiểm thử tập trung export/GUI.

## Tinh gọn giao diện trình biên tập — 2026-12-04

- Kết quả cuối: **207 passed in 80.79s**, exit 0; compileall exit 0. GUI smoke chạy lại sau chỉnh tỷ lệ video/lời thoại và nhãn cuối thành công. Kiểm thử không gọi cloud, không thay đổi DB/task/cài đặt đang dùng. Cần mở lại app để nạp bố cục mới.

- Sao lưu UI/controllers, tests, smoke và tài liệu tại `.studio/recovery/before-ui-cleanup-20261204-153900/source.zip`. Thay đổi chỉ ở bố cục/style/nhãn và kiểm thử giao diện; không xóa task, video, file xuất, cấu hình hoặc gọi provider.
- Thanh trên thu còn Thêm video (menu con chọn file/URL), Bố cục (ẩn/hiện hai cột, cài đặt), Xuất video. Bỏ các nút URL/Thư viện/Công cụ riêng lẻ; bỏ nút phát Bản sửa trùng ở cột xử lý, dùng bộ phát và chọn Bản gốc/Bản sửa trên video. Control legacy bị ẩn vẫn được giữ để tương thích controller, không còn lối thao tác trùng trên màn hình.
- Gom nhận diện lại/trộn lại/QA âm thanh/mở thư mục vào Thao tác khác mặc định thu gọn. Bước nhận diện lần đầu vẫn hiện cho video vừa nhập; bước dịch/tạo thuyết minh/tiếp tục/dừng hiện theo trạng thái. Thêm stretch cuối bảng thay cho việc Qt dàn giãn label/nút gây khoảng trắng khổng lồ. Phụ đề gom riêng, chỉ hiện Bỏ phụ đề khi có cấu hình bật, Hủy chọn vùng khi đang chọn.
- Bảng Lời thoại mở mặc định; gộp hướng dẫn và menu cột vào một hàng, xen kẽ màu các dòng, nhãn duyệt phân biệt nguồn/bản dịch; tăng phần diện tích mặc định cho bảng dưới. Theme nền tối đồng bộ, viền và khoảng cách rõ, nút bo nhẹ. Chi tiết task đổi thành Thông tin video; các tính năng tải/STT/dịch/TTS/phụ đề/xuất/hủy/tiếp tục/cài đặt vẫn có lối truy cập.
- GUI tests **33 passed in 10.12s**. Smoke native Qt/QProcess nhập video mẫu exit 0, đã xem ảnh timeline/compact. Smoke ban đầu còn kiểm tra nhãn QA phải hiển thị ngoài cùng; cập nhật để kiểm tra nội dung trong nhóm nâng cao đã thu gọn. Xem ảnh giao diện 1440×900 và 880×650 với bản sao task TestVideo_3 trong workspace kiểm thử riêng `.studio/ui-layout-review` (không sửa DB thật). Hồi quy toàn bộ đang chạy.

## Cảnh báo tạo giọng chỉ rõ câu chưa rõ — 2026-12-04

- Xác nhận cuối: **207 passed in 57.62s**, exit 0, full pytest với basetemp `.studio/unclear-all-<unique>` và không gọi cloud. Compileall exit 0. Task thật có 125 đoạn, không còn marker chưa rõ; hash transcript/translation và source_hash đúng, trạng thái awaiting_review. Chưa kiểm tra giọng AI33 live vì lượt này không có chấp thuận gọi API tạo giọng.

- Kiểm tra TestVideo_3.mp4 task 36667a311cbd4eb1a959ed56852d07d1: 125 cue, chỉ s000040 (01:06.880–01:08.820) có `[không rõ lời gốc]`. STT nhầm `然后直接被疾病露出了嘴`; đối chiếu khung hình gốc 67.7 giây đọc được `然后直接被几滴玉露漱了嘴`. Sửa lời gốc và bản dịch tương ứng thành “Rồi vài giọt thứ nước ấy bắn thẳng vào miệng cậu ta.”, giữ timestamp/ID và task. Sao lưu JSON, SQLite và snapshot tại translation-history/caption-fix-fa85033be1194e82ae621d853e3bfebf. Hash artifact transcript/translation và liên kết nguồn cập nhật, kết quả phụ thuộc vô hiệu hóa; trạng thái chờ duyệt giữ nguyên. translation_input kiểm tra thật đã qua. Không gọi Gemini/AI33 hoặc tự tạo giọng.
- Cảnh báo translation_uncertain nêu số câu, ID và timestamp đầu tiên, giải thích nhận diện lại vẫn có thể sai. GUI tự mở Lời thoại, hiện cột Bản dịch, chọn/cuộn đến ô có marker và đưa video đến timestamp đó. Preflight chạy sau lưu chỉnh sửa, trước kiểm tra key/giọng và xác nhận credits; marker còn tồn tại thì không queue AI33. Core vẫn chặn marker, không âm thầm xóa câu hoặc đọc marker. Cùng cơ chế dẫn tới câu áp dụng cho lỗi chèn phụ đề.
- Kiểm thử tập trung chất lượng/GUI **40 passed in 8.33s**; sau đơn giản hóa điều hướng theo job_id, test chất lượng+GUI cảnh báo **8 passed in 1.80s**. Test kiểm tra đúng s2/01:06.880, đúng ô Bản dịch, không cần credentials và không tạo job/cloud request. Đang chạy hồi quy toàn bộ.

## Sửa chất lượng lời gốc và bản dịch theo ngữ cảnh — 2026-12-04

- Kết quả xác nhận cuối: **206 passed in 70.58s**, exit 0; toàn bộ suite chạy tuần tự qua sau khi cập nhật fixture checkpoint cũ/mới. Lệnh `.venv\Scripts\python.exe -m pytest -q --tb=short -p no:cacheprovider --basetemp .studio\qualityall-<unique>`. Compileall và `main.py --help` exit 0; GUI smoke native/offscreen thành công. Lỗi Job Object tạm thời ở lượt trước không tái hiện ở lượt cuối; không nới lỏng cơ chế quản lý subprocess.

- Sao lưu source.zip, SQLite và cài đặt tại `.studio/recovery/before-translation-quality-20261204-140330`. Tải model faster-whisper large-v3-turbo 1.617.884.929 byte dựa trên chấp thuận tải model trước đó. Chạy STT thật CPU int8, zh trên hai audio hiện có. PyAV path decode không tương thích metadata_errors; worker đã dùng WAV NumPy nên không bị ảnh hưởng. VAD thử nghiệm làm mất lời nhỏ cuối clip ngắn; mặc định tắt VAD, giữ tùy chọn bật trong cấu hình.
- Decoder context-v6 dùng ngữ cảnh trước, word timestamp, chia cue theo thời lượng/ký tự/khoảng nghỉ, sửa lỗi ghép Unicode ở word alignment theo segment.text, gộp cue dưới 200 ms sát cue kế/trước. Đánh dấu độ tin cậy thấp và ký tự thay thế. Không khẳng định phát hiện được mọi lỗi STT. Cache phiên bản mới và kiểm tra checkpoint trước khi dùng.
- Translation faithful-context-v2 dùng tối đa bốn cue trước/sau và bản dịch trước đã xong trong giới hạn request. Bảo toàn nội dung, phủ định, quan hệ, số liệu; transcript/glossary/context là dữ liệu không tin cậy. Phần không rõ được đánh dấu, chặn tạo giọng khi còn marker. Cache phụ thuộc toàn bộ lời gốc, không nhập lại bản dịch legacy vào policy mới. GUI dùng cùng fingerprint với checkpoint để vẫn hiển thị dịch từng nhóm.
- Cho phép sửa lời gốc trong bước nhận diện, nhận diện lại trên cùng task và sao lưu kết quả phụ thuộc trước khi chạy. Chỉ vô hiệu hóa bản dịch/giọng/preview cũ sau khi nhận diện mới thành công. Sửa nguồn vô hiệu hóa cache phụ thuộc. Không tạo task khác. atomic_json retry giới hạn khi Windows tạm khóa checkpoint (WinError 5/32/33), không retry vô hạn.
- Người dùng đã chấp thuận Gemini hiện cấu hình cho hai video, không AI33. Live Gemini hoàn tất 11/11 và 67/67 cue nguồn mới. Kiểm tra lại thấy provider vẫn dịch sai các lỗi đồng âm của ASR: 犊子→đứa con một, 巴豆→đậu khấu/bát bảo, 乔迁→tên người; đối chiếu phụ đề gốc và biên tập thủ công trong file reviewed riêng, giữ raw candidate. Không coi prompt mới là bảo đảm đúng nghĩa. Gộp một cue 100 ms ở video dài; bản cuối 11 và 66 đoạn.
- Áp dụng hai bản đã kiểm tra vào chính task bb5009b87d0641fdabf9da1beac03fcf và d2c6d239d344455491f44f0c8c3c4c59, trạng thái awaiting_review. Sao lưu transcript/translation/tts/dubbed_audio/preview/narration_srt cùng snapshot từng task trong translation-history; giữ file xuất/video gốc/API key. Xóa tham chiếu artifact phụ thuộc cũ để không phát giọng cũ với lời mới. Settings mặc định chuyển model local turbo, zh. Báo cáo `.studio/translation-repair/applied-report.json`; chưa gọi AI33 hoặc tạo lại video.
- Kiểm thử ban đầu 202 passed; sau thêm cảnh báo Unicode, gộp cue ngắn và retry khóa file: 204 passed in 58.57s. Kiểm thử bổ sung hiển thị partial theo policy và sửa lời gốc đang được chạy. Một lần chạy GUI song song với full suite bị Windows invalid handle; kiểm thử lại tuần tự. Chưa đo CER tiếng Trung hoặc đạt KPI dịch >=4/5 trên tập có nhãn; cần người dùng duyệt bản dịch mới.
- Bổ sung test GUI cache legacy và quality-policy riêng, sửa nguồn trước dịch. Lượt đầy đủ sau đó 205 passed/1 failed in 78.21s do Windows Job Object từ chối gán một FFmpeg; chạy lại riêng test remix+phụ đề đã qua (1 passed in 2.18s). GUI smoke offscreen/QProcess nhập video mẫu thật thành công, đã xem ảnh editor-timeline.png. Compileall thành công, SQLite integrity_check=ok, hash tất cả artifact còn hiệu lực của hai task đúng; không còn tham chiếu giọng/preview cũ. Đang xác nhận lại full suite tuần tự.

## Âm gốc nhỏ cố định trên toàn video — 2026-12-04

- Theo yêu cầu mới nhất, bỏ hồi nền ở khoảng không có thoại cho chế độ source=original. Không dùng sidechain, dò tiếng hoặc hold/fade ở nhánh này. Áp dụng một volume cố định cho âm gốc suốt file: Nhẹ giữ 8%, Vừa 2.5%, Mạnh 0.6%, nhân với gain người dùng đã chọn. Giữ nguyên voice/timeline. Nhạc tách Demucs là nhánh riêng, vẫn hỗ trợ ducking như trước.
- Để tránh loudnorm dynamic tự nâng nền lúc nghỉ dài, nhánh âm gốc dùng một gain chuẩn hóa chung cho toàn bản: min(gain tới -16 LUFS, gain giữ true peak -1.5 dBTP). Nếu bị giới hạn peak, LUFS có thể thấp hơn mục tiêu. Vẫn đo lại loudness/true peak, số sample và clipping trước publish; không dùng limiter làm đổi timing. Report có background_level_mode=constant, background_effective_gain, normalization_mode=constant_gain; ducking=false và envelope=null. Cache mix version 7 để không lấy lại mix giảm theo thoại version 6.
- GUI đổi tên “Âm thanh gốc · nhỏ cố định”, mức giảm hiển thị phần trăm, “Âm lượng nền trước giảm”; ẩn checkbox ducking chỉ áp dụng cho Demucs. Nhãn QA phân biệt mix cố định mới và bản trộn cũ cần trộn lại. README hướng dẫn Trộn lại âm thanh để áp dụng và xuất lại; giữ cơ chế bảo toàn vùng mờ/phụ đề khi remix, không submit AI33.
- Kiểm thử âm thanh/SRT tập trung **20 passed in 17.46s**. Đổi các ca hồi nền cũ sang đo band nền 100 Hz cố định trước/trong/sau thoại và cả khoảng nghỉ dài: sai lệch <=2%; mức Nhẹ/Vừa/Mạnh vẫn theo thứ tự, giữ giọng 880 Hz, clipping=0, số sample không đổi. Nhánh original được test chặn gọi build_control, tránh vô tình quay lại dò giọng. Full regression `.venv\Scripts\python.exe -m pytest -q --tb=short -p no:cacheprovider --basetemp .studio\fixedall-<unique>`: **197 passed in 57.20s**, exit 0.
- File nghe thử local `.studio/fixed-bed-qa/da5d68f8/after.wav`, report.json, từ voice/background của task d2c6d239d344455491f44f0c8c3c4c59 đã kiểm hash. 10,063,343 frames (~209.65 giây), effective_gain=.025, normalization constant_gain, true peak -1.5 dBTP, không clipping, voice/background không đổi. Không sửa task/file xuất đang dùng, không gọi provider; người dùng bấm Trộn lại để áp dụng. Chưa có đánh giá nghe thủ công của người dùng; mức giảm cố định không xóa sự thay đổi tự nhiên vốn có trong nguồn.

## Giữ âm gốc ổn định qua khoảng nghỉ ngắn giữa các câu — 2026-12-04

- Người dùng phản ánh nền tăng rồi giảm liên tục ở video nhiều thoại. Nguyên nhân trong mã: sidechain lấy trực tiếp waveform TTS, release 300–400 ms nên hồi nền giữa âm tiết/câu. Thêm `core/ducking.py`: đọc PCM 16-bit theo cửa sổ 20 ms, RMS lấy mẫu thưa cả hai kênh, ngưỡng tương đối với giọng; gom vùng có tiếng qua khoảng nghỉ <=1500 ms. Điều khiển giữ mức cố định trong cụm, pre-duck 80 ms, hold 150 ms, fade 500 ms; compressor vẫn có attack/release riêng. Không dựa vào timestamp suy đoán hoặc gọi VAD/cloud.
- Tạo WAV điều khiển mono 1 kHz nhỏ, resample riêng cho sidechain; tín hiệu điều khiển không được đưa vào bản nghe. Giọng gốc không đổi sample hoặc tốc độ. Giữ các profile Nhẹ/Vừa/Mạnh và gain hiện có; vẫn loudnorm đo hai lượt, true peak và clipping QA. Cache mix tăng version 5→6 để không tái sử dụng mix cũ; lưu ducking_envelope trong mix-qa.json, dọn control file khi hoàn tất/hủy. Memory dùng array theo cửa sổ, không nạp toàn bộ WAV vào RAM; có cancellation check.
- Trộn lại local giữ vùng mờ/phụ đề đã chọn: sau audio mix, render lại vùng bằng `region_subtitles` với audio mới, không tạo giọng hoặc task khác. Caption report và narration preview_path cập nhật đồng nhất. Trường hợp chưa có phụ đề giữ luồng cũ. GUI help/README giải thích nối khoảng nghỉ và bước Trộn lại để áp dụng; không thay file xuất trước đó hoặc tự submit AI33.
- Kiểm thử tập trung audio/SRT: **19 passed in 19.04s** trước bổ sung ca giữ phụ đề. Thêm đo band nền 100 Hz với giọng 880 Hz qua các khoảng nghỉ 0.2/0.4/1.2 giây: mức nền trong các khoảng nghỉ chênh dưới 10% so với lúc thoại, không tăng vọt; khoảng nghỉ dài hồi về mức trước giọng trong sai số 10%. Kiểm silent input, giọng stereo chỉ kênh phải, cancel, cache, clipping/sample count, thứ tự strength. Test remix có phụ đề xác nhận không submit TTS lần nữa, voice hash không đổi và audio_hash caption report khớp bản trộn mới.
- Full regression `.venv\Scripts\python.exe -m pytest -q --tb=short -p no:cacheprovider --basetemp .studio\duckall-<unique>`: **197 passed in 79.47s**, exit 0. Không gọi provider thực hoặc tải model.
- Tạo A/B local từ giọng/âm gốc đã có của task d2c6d239d344455491f44f0c8c3c4c59, chỉ đọc input đã xác minh hash, không sửa task. Mã version 5 lấy từ source.zip backup trước phụ đề thủ công; version 6 từ mã mới, giữ cùng mix settings. Kết quả `.studio/ducking-qa/d49f50af/before.wav`, `after.wav`, report.json: 10,063,343 frames (~209.65 giây), 2 cụm thoại, không clipping, true peak -1.5 dBTP, voice/background nguyên hash, provider_called=false. Đây là file nghe thử; chưa có đánh giá nghe thủ công của người dùng và chưa benchmark mọi dạng giọng/độ ồn.

## Phụ đề Việt trong vùng kéo chọn, Gaussian blur — 2026-12-04

- Theo yêu cầu mới, thêm riêng quy trình kéo vùng trên hình → làm mờ → chèn chữ dịch. Không đưa lại bước tự nhận diện/che đen của bản Sprint 4 đã bị yêu cầu khôi phục. Sao lưu mã và SQLite trước khi sửa tại `.studio/recovery/before-manual-subtitles-20261204-102735/`. Không sửa task thực, nguồn, giọng, API key hoặc file xuất đang dùng.
- VideoPoster có chế độ kéo chọn trên frame tạm dừng, ánh xạ theo vùng hình thật với letterbox, kéo ngược/clamp biên, vẽ khung chọn, resize và Esc. Người dùng chọn lại vùng trên bản gốc, cỡ chữ 24–96 theo khung 1080p và Gaussian sigma 2–40. Panel thu gọn trong cột Xử lý; cột có cuộn và chiều cao tối thiểu cho spinbox để không bị nén mất chữ khi nhiều tác vụ cùng hiện.
- Core `region_subtitles.py` độc lập Qt/cloud: kiểm translation/source/mix hash, timestamp, ROI, font; libass UTF-8 trắng đậm/viền đen, đo font thật bằng Pillow, tối đa ba dòng, không vừa thì báo ID thay vì cắt. Crop vùng → gblur → overlay → ASS, H.264 CRF18/PCM, giữ kích thước/FPS/thời lượng và kiểm FFprobe. Xuất MP4 dùng nút hiện có trên preview đã render, không chèn thêm lớp chữ. “Bỏ phụ đề và vùng mờ đã chèn” stream-copy hình từ nguồn + audio hiện có. File mới có tên riêng, copy nguyên tử, cancel giữ preview cũ.
- Worker cùng job, next_action=region_subtitles; bỏ qua khởi tạo provider dịch và đồng bộ provider khi retry local. GUI thông báo đúng xử lý phụ đề, không nhầm thành dịch hoặc yêu cầu cloud consent khi tiếp tục. Cho sửa câu của tác vụ phụ đề đã dừng; cơ chế sửa translation vẫn vô hiệu hóa voice/preview phụ thuộc. `run_process` thêm cwd tùy chọn để libass đọc tên ASS ASCII trong folder Unicode mà không cần shell hay escape filter đường dẫn người dùng. Desktop/render thêm pysubs2/Pillow; không tải model hoặc gọi API.
- Kiểm thử mới: ROI sai/NaN, Unicode/ASS injection/câu dài, blur thật giảm cạnh và giữ màu nền, ngoài vùng gần nguyên vẹn theo dung sai encode, chữ trong cue, PCM giữ nguyên, MP4 xuất được, xóa phụ đề khôi phục frame nguồn, cùng task, hủy giữ preview cũ, chặn mixed audio sai hash. Qt kéo ngược trên video vuông có letterbox, không chọn từ dải đen, resize, Esc; GUI kéo thật và áp dụng/bỏ qua worker trên cùng task. Tập trung **34 passed in 13.54s**. Full suite `.venv\Scripts\python.exe -m pytest -q --tb=short -p no:cacheprovider --basetemp .studio\manualall-<unique>`: **194 passed in 64.70s**, exit 0.
- Smoke GUI/QProcess thật: `python scripts/region_subtitles_smoke.py --from-job bb5009b87d0641fdabf9da1beac03fcf` tạo một QA workspace riêng và sao chép input, không thay task gốc; exit 0. Report `.studio/region-subtitles-qa/0f0652fd/report.json`: nguồn không đổi, PCM preview giống hệt mixed audio, chỉ một task trong DB QA, không gọi provider. Đã xem ảnh selection/preview/rendered-frame của video 1080×1080 khoảng 20.97 giây: khung kéo xấp xỉ 8%/79%/84%/21%, sigma30, chữ48; chữ gốc mờ và bản dịch rõ trong vùng, không có khối đen. Ảnh chụp UI sau chỉnh chiều cao spinbox đã được kiểm tra.
- Giới hạn: vùng cố định, chưa tracking nhiều vùng theo cảnh; blur có thể còn bóng chữ gốc nên cho chỉnh mức. Chưa có hiệu ứng xem blur trực tiếp trong lúc kéo: kết quả hiển thị sau khi render Bản sửa, trước xuất. Khi tạo/trộn lại giọng cần áp dụng lại phụ đề. Chưa đo chất lượng mọi DPI/codec/video dài, chưa triển khai đầy đủ Sprint 4/NVENC hay bộ cài.

## Khôi phục phiên bản ngay trước Sprint 4 theo yêu cầu — 2026-12-02

- Tìm được snapshot Git tree `136def9dd48346284695efffc09b402b2eb09411`, có nhật ký kết thúc ở Nút Xuất video MP4 và kiểm thử 189 ca, chưa chứa Sprint 4. Đã khôi phục đúng 83 file mã/cấu hình/tài liệu/kiểm thử; giữ AGENTS.md hiện tại. Đối chiếu Git blob từng file: không có sai khác trước khi ghi thêm nhật ký khôi phục này. Tám file chỉ có từ Sprint 4/phụ đề được chuyển vào backup, không xóa vĩnh viễn.
- Sao lưu mã hiện tại, SQLite bằng backup API và cấu hình tại `.studio/recovery/before-rollback-20261202-165940/`; report `.studio/rollback-latest.json`. Không thay video nguồn, translation, TTS, mixed audio, keyring, file xuất trước đó hoặc tải model/gọi API. Đã yêu cầu đóng nhẹ đúng cửa sổ AI Video Studio để nạp lại mã cũ.
- Khôi phục task bb5009b87d0641fdabf9da1beac03fcf sang next_action=tts và preview mới `output/bb5009b87d0641fdabf9da1beac03fcf.restored-before-sprint4.preview.mkv`, dựng bằng make_preview của snapshot từ nguồn nguyên vẹn + dubbed_audio đã xác minh. Hash từng packet video giống nguồn; PCM âm thanh giống bản trộn. Không encode lại hình, không lớp che đen hoặc phụ đề thêm. Thu hồi mapping phụ đề/render mới trong DB sau khi backup, vẫn giữ mọi file đầu ra cũ; số task giữ nguyên.
- Kiểm thử `.venv\Scripts\python.exe -m pytest -q --tb=short -p no:cacheprovider --basetemp .studio\rollbackqa-<unique>`: **189 passed in 48.02s**, exit 0. `python scripts/gui_smoke.py`: exit 0, nhập media thực qua QProcess và xem ảnh giao diện trước Sprint 4. Đã xem restored-frame.png ở giây 6 của video người dùng, không còn khối che. Không tuyên bố kiểm thử lại chất lượng provider live. Mã Sprint 4 và các thay đổi phụ đề sau đó không còn trong app đang khôi phục; giữ nút Xuất video cơ bản đã có trước Sprint 4.

## Sprint 1 — 2026-12-01

Trạng thái: đã triển khai phạm vi mã Sprint 1 và kiểm thử offline; **live test Douyin đã chạy nhưng bị yêu cầu cookie; chưa nghiệm thu tải thành công**. Chưa bắt đầu Sprint 2.

### Môi trường đã kiểm tra

- Repository ban đầu chỉ có AGENTS.md; đã `git init`, chưa tạo commit.
- Windows 11, build 10.0.26300; PowerShell.
- Python 3.14.3, chỉ có interpreter này qua `py -0p`; Python 3.11/3.10 chưa cài, chưa xác minh.
- FFmpeg/FFprobe 8.1.2 full build (GPL) đã có trong PATH.
- NVIDIA GeForce RTX 4050 Laptop GPU, driver 573.22, VRAM 6141 MiB qua nvidia-smi. Không sử dụng GPU trong Sprint 1.
- Venv riêng của dự án; yt-dlp 2026.11.23, pytest 9.2.0.

### Checklist

- [x] Khung app/core/providers/workers/storage/utils/tests/scripts; core độc lập Qt.
- [x] CLI doctor/analyze/download/import/jobs/resume; thông báo tiếng Việt, UTF-8.
- [x] HTTPS và allowlist nguồn, chặn DNS private tại request/connection và redirect, cô lập bộ tải mạng.
- [x] yt-dlp adapter thật, chọn bv*+ba/b, stream-copy merger, metadata format không chứa URL CDN/header.
- [x] Import local giữ nguyên nguồn/hash; metadata FFprobe codec/duration/resolution/FPS.
- [x] Cancellation token, subprocess timeout, Windows Job Object quản lý cây tiến trình.
- [x] SQLite schema v1, transaction, workspace UUID và khóa OS, phục hồi interrupted.
- [x] Checkpoint/hash, ghi JSON/file nguyên tử, retry nguồn khi checkpoint hỏng.
- [x] Giới hạn bytes/duration/free disk; quyền sử dụng bắt buộc qua CLI.
- [x] Unit/integration tests với FFmpeg thực và fixture tự tạo; tài liệu thiết lập.
- [ ] Live download mẫu được cấp quyền trên 3 nền tảng và xác minh chất lượng truy cập.
- [ ] Xác minh Python 3.11 trên máy có interpreter phù hợp.

### Lệnh và kết quả

1. `Get-ChildItem -Force`, `py -0p`, `python --version`, `ffmpeg -version`, `ffprobe -version`, `nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader`: kết quả môi trường phía trên.
2. `python -m venv .venv`: thành công. Cài pip lần đầu trong sandbox lỗi DNS; chạy lại lệnh cài dependency với quyền mạng được review, thành công. Không gọi API phí.
3. `.venv\Scripts\python.exe -m pip install yt-dlp pytest`: thành công, phiên bản phía trên.
4. `.venv\Scripts\python.exe main.py doctor`: thành công sau sửa UTF-8 console.
5. Lượt pytest đầu: 30 passed/14 failed. Lỗi số placeholder SQLite và dừng cây subprocess bằng taskkill trong sandbox; đã sửa SQL và dùng Windows Job Object.
6. Lượt pytest sau sửa: **44 passed in 4.87s**. Bổ sung merger/network tìm thấy guard cần allowlist giao thức, đã sửa và kiểm thử lại: 49 passed in 6.16s.
7. Lượt cuối `.venv\Scripts\python.exe -m pytest -q`: **52 passed in 9.49s**, không skip. Bao gồm subprocess con bị dừng cùng cây tiến trình, thay đổi cấu hình vô hiệu hóa checkpoint, giới hạn thời lượng, chặn redirect HTTP/private và DNS private tại kết nối. Mock chỉ trong kiểm thử.
8. `.venv\Scripts\python.exe scripts\smoke.py`: thành công. Fixture 2 giây tự tạo, H.264/AAC, 320×180, 25 FPS; hash đầu vào/đầu ra giống nhau. Báo cáo `.studio/smoke/result.json`, media xuất `.studio/smoke/output/2312cae8751b4632939ab1f554f5f648.mp4`. Không tải video bên thứ ba.
9. Test merger dùng FFmpegMergerPP thật của yt-dlp: ghép video/audio vào MKV, giữ kích thước/FPS và SHA-256 từng packet video, không encode lại. Test chọn định dạng dùng format selector thật trên metadata fixture: chọn video 1080p + audio thay vì bản 90p.
10. `.venv\Scripts\python.exe -m pip check`: No broken requirements found. `pip install -e . --no-deps`: build editable và cài entry point thành công.
11. `python -m compileall -q app core providers workers storage utils scripts main.py`, `git diff --check`: không phát hiện lỗi trong lượt kiểm tra trước khi kết thúc. Không commit hoặc gọi API phát sinh phí.

### Trở ngại và giới hạn

- Đã có mẫu Douyin được người dùng xác nhận quyền sử dụng; live test bị HTTP 403/yêu cầu cookie phiên mới. Chưa công bố đạt nghiệm thu live download/chất lượng trên 3 nền tảng.
- Máy thiếu Python 3.11; Sprint 1 chạy trên 3.14.3. Chưa xác minh faster-whisper/PySide6/Demucs hoặc CUDA; chưa cài các dependency Sprint sau.
- Không dùng JS runtime/cookies/proxy/external downloader; lỗi truy cập có thể cần người dùng nhập file local. Livestream/playlist không nằm trong CLI này.
- Resume chỉ từ checkpoint nguồn đã xác minh, tải lại nếu chưa có nguồn hợp lệ; chưa resume byte. Không kiểm tra phiên bản nguồn URL từ xa.
- Chưa có GUI, STT/dịch/TTS/phụ đề/render MP4/installer; đúng phạm vi Sprint 1. Không tuyên bố KPI chưa đo.

## Kiểm thử URL Douyin do người dùng cung cấp — 2026-12-01

- URL chuẩn hóa từ đoạn chia sẻ: `https://v.douyin.com/cq8iPR1q3PE/`. Người dùng đã xác nhận có quyền tải/chuyển thể bằng trả lời “CÓ” trước khi thực hiện.
- Lệnh: `.venv\Scripts\python.exe main.py --workspace .studio\douyin-live download https://v.douyin.com/cq8iPR1q3PE/ --confirm-rights --output output\douyin-live --timeout 180`.
- Lần trong sandbox: `dns_failed`; chạy lại với quyền mạng được review để phân biệt giới hạn sandbox với nền tảng.
- Job `a9a0ed04191a49d6bf27808f8b6b60b6`: thất bại tại công đoạn download, `output_path=null`; không tạo file media, không có thông số độ phân giải/FPS/codec để xác minh.
- Chẩn đoán metadata với cùng network guard và timeout ngắn, không cookies: nền tảng trả HTTP 403; yt-dlp nhận diện video ID `7692401737549876530` và báo `Fresh cookies (not necessarily logged in) are needed`. Đây là yêu cầu phiên truy cập, chưa chứng minh video bị xóa hoặc cần đăng nhập tài khoản.
- Sửa `workers/download.py`: ánh xạ lỗi cookie, HTTP 403/429 và timeout sang thông báo tiếng Việt cố định; không lưu exception gốc chứa URL ký/cookie/header. Không thêm hỗ trợ cookies hoặc thay đổi kiểm tra HTTPS/private IP.
- Kiểm thử hồi quy sau sửa: `.venv\Scripts\python.exe -m pytest -q` → **58 passed in 11.16s**. Có kiểm thử lỗi thực tế Douyin và bảo đảm không lộ token/URL từ exception.
- Đã chạy lại job qua `resume` sau khi sửa: CLI exit code 1, `error_code=cookies_required`, thông báo đúng yêu cầu cookie phiên mới. Không tạo file media. `git diff --check` và compileall workers/tests không phát hiện lỗi. Không gọi API phí hoặc tự đọc cookies trình duyệt. Phương án dự phòng: nhập file local mà người dùng tải bằng phương thức có quyền sử dụng.

## Kiểm thử lại link trang cá nhân Douyin — 2026-12-01

### Link được gửi nguyên bản

- Người dùng yêu cầu thử URL `/user/MS4wLjABAAAAeo-nKutd-zKc3DWIKMwKMqzaNSFV4hMHx6Kht3vHCNc6zzVnSOk9c5QSQwkSC_W4?from_tab_name=main&modal_id=7692401737549876530&relation=0&vid=7510899905100041498` trên `https://www.douyin.com`. Quyền sử dụng video đã được xác nhận ở lần thử trước.
- Chạy CLI `analyze` với nguyên URL, workspace `.studio/douyin-profile-test`, timeout 90 giây và quyền truy cập mạng được duyệt. Kết quả exit code 1, `download_failed`; không lấy được metadata video. Không thực hiện tải hàng loạt trang cá nhân.

### Video trực tiếp từ modal_id

- `modal_id=7692401737549876530` trùng ID nhận diện ở link ngắn lần trước; thử URL trực tiếp `https://www.douyin.com/video/7692401737549876530`. Tham số `vid=7510899905100041498` không được sử dụng thay cho modal_id của video đang mở.
- Lệnh: `.venv\Scripts\python.exe main.py --workspace .studio\douyin-direct-test download https://www.douyin.com/video/7692401737549876530 --confirm-rights --output output\douyin-direct-test --timeout 90`.
- Job `bdfb27f9fbe74b1480230f5dcf967b40`: exit code 1, `cookies_required`, nền tảng vẫn yêu cầu cookie phiên mới. Không có file media xuất hoặc chất lượng/FPS để xác minh.
- Kết luận: thay link ngắn bằng link trang cá nhân/video trực tiếp chưa giải quyết được yêu cầu cookie. Không thay đổi mã ứng dụng, không đọc cookie trình duyệt, không gọi API phí. Chưa công bố live download thành công.

## Sprint 2 và giao diện desktop — 2026-12-01

Người dùng yêu cầu triển khai đồng thời Sprint 2 và giao diện, ưu tiên yêu cầu này thay cho lịch GUI ở Sprint 5. Giữ nguyên luồng CLI Sprint 1. Trở ngại nghiệm thu Douyin vẫn được ghi rõ phía trên.

### Checklist Sprint 2

- [x] Trích xuất PCM gốc, WAV mono16k cho STT; kiểm tra dung lượng dự kiến và thiếu audio.
- [x] faster-whisper thật trong subprocess, model/device cấu hình, local-only mặc định, CUDA lỗi chuyển CPU int8.
- [x] Chunk dài chồng lấn, chọn từ theo midpoint của vùng sở hữu; timestamp mili giây và ID ổn định theo thứ tự.
- [x] Transcript/translation JSON schema, kiểm tra ID/thứ tự/timestamp; model, audio và batch checkpoint kèm hash.
- [x] Adapter OpenAI Responses structured output và Gemini generate_content JSON schema; retry tối đa 3 lần/group và backoff có hủy.
- [x] Nhóm có ngữ cảnh, glossary, transcript đặt trong dữ liệu không tin cậy; kiểm tra JSON/ID thiếu/trùng.
- [x] Đồng ý cloud/chi phí trên từng job, key lưu Windows Credential Manager; không lưu key vào config/SQLite/log.
- [x] Trình duyệt/sửa bản dịch, trạng thái awaiting_review, vô hiệu hóa TTS/phụ đề/render khi thay bản dịch.
- [x] Demucs adapter tùy chọn, yêu cầu package/model consent riêng; giữ PCM gốc, cảnh báo cần nghe kiểm tra sót giọng.
- [ ] STT thật trên mẫu tiếng Trung có nhãn, CER và đánh giá dịch thủ công; không công bố đạt KPI.
- [ ] Live translation có key và chấp thuận chi phí; không tự gọi API trả phí.
- [ ] Demucs/CUDA thực tế: chưa chạy inference hoặc benchmark.

### Checklist giao diện

- [x] Native PySide6: dự án URL/local, phân tích metadata, mode, thư mục xuất, ngôn ngữ, glossary và quyền sử dụng.
- [x] Hàng đợi/lịch sử SQLite, một QProcess job hoạt động, hủy bằng cancellation file, retry từ checkpoint, thông báo lỗi.
- [x] Trình sửa timestamp/lời gốc readonly, bản dịch chỉnh được; lưu và duyệt.
- [x] Video preview local bằng QtMultimedia; mở thư mục, settings model/device/provider/key.
- [x] Cài đặt không lưu đồng ý cloud/model giữa các lần mở; launcher launch.bat và main.py không đối số mở GUI.
- [x] Qt offscreen/QProcess smoke, render ảnh giao diện và kiểm tra font tiếng Việt.
- [ ] Kiểm thử thao tác Windows thủ công và playback thực tế.

### Môi trường và kiểm thử trong lượt triển khai

- Python 3.14.3: đã cài PySide6 6.12.0, faster-whisper 1.2.1, CTranslate2 4.9.1, NumPy 2.5.5, OpenAI 3.61.0, google-genai 3.6.1, keyring 25.7.0. Chưa chứng nhận Python 3.11.
- Đã đối chiếu tài liệu chính thức OpenAI structured outputs, Gemini structured outputs và faster-whisper; kiểm tra signature SDK/model config trong interpreter thực. Khởi tạo SDK với key giả để kiểm tra constructor, không gửi request.
- Kiểm thử hồi quy Sprint 1 sau nối pipeline: 58 passed (10.90s), một cảnh báo pytest cache; chạy các lượt sau với `-p no:cacheprovider`.
- Lượt kiểm thử tích hợp ban đầu: **83 passed in 26.20s**. GUI import media thật qua QProcess; pipeline Sprint 2 test dùng mock STT/cloud trong test, FFmpeg thật. Model STT chưa được tải trong lượt đó.
- Đã hỏi xin đồng ý tải model tiny theo AGENTS.md; người dùng đã xác nhận ở lượt tiếp theo. Kết quả STT thực tế được ghi trong mục tải model phía dưới.
- `scripts/gui_smoke.py`: thành công nhiều lượt, nhập video tự tạo qua QProcess, trạng thái completed và file xuất thật. Ảnh Dự án/Hàng đợi/Cài đặt tại `.studio/gui-smoke/{project,queue,settings}.png`; đã mở ảnh kiểm tra. Backend Qt offscreen ban đầu không tìm được font hệ thống, đã sửa bằng nạp Segoe UI từ Windows Fonts; nhãn tiếng Việt hiển thị đúng.
- Sau bổ sung kiểm tra keyring, font và phục hồi checkpoint audio: **87 passed in 18.82s**. Không có test skip trong lượt này; tests inference STT và cloud dùng mock, không coi đây là chất lượng AI thực tế.
- `pip check`: No broken requirements found; compileall app/core/providers/workers/storage/utils/scripts/tests/main.py thành công. `pip install -e . --no-deps` tạo entry point `video-studio-gui` thành công.
- `git diff --check` không chạy được trong môi trường VSCode mới vì Git không có trên PATH; không tuyên bố đã kiểm tra Git trong lượt Sprint 2.
- Lượt cuối sau cập nhật launcher/doctor/nhãn GUI: **87 passed in 12.83s**, `scripts/gui_smoke.py` thành công. Đã phát lệnh mở ứng dụng native bằng pythonw.exe, PID launcher 21192; không tự chạy job, tải model hoặc gọi API khi mở.

### Giới hạn còn lại của Sprint 2

- Đã tải model tiny và gọi inference CPU thực trên mẫu tiếng Anh tổng hợp local (xem mục tiếp theo). Chưa có mẫu tiếng Trung có nhãn nên chưa đo CER, chưa đánh giá dịch thủ công.
- Không gọi API dịch thật: cần key và chấp thuận chi phí riêng. Chưa kiểm chứng model dịch mặc định còn khả dụng trên tài khoản người dùng; model ID có thể sửa.
- Demucs adapter đã có, dependency tùy chọn chưa cài/chưa kiểm thử; CUDA chưa benchmark, fallback CPU được kiểm thử qua mock lỗi CUDA.
- GUI hỗ trợ các công đoạn Sprint 1–2; chưa có chọn giọng TTS, phụ đề hoặc xuất video lồng tiếng. Không công bố hoàn tất toàn bộ Sprint 5/QA/installer.

## Tải model STT và kiểm thử suy luận thực — 2026-12-01

- Người dùng đã cho phép tải model STT, tiếp nối đề nghị tải faster-whisper tiny. Tải repository `Systran/faster-whisper-tiny` bằng API `faster_whisper.utils.download_model`, không dùng token Hugging Face hoặc remote code.
- Thư mục local: `.studio/models/faster-whisper-tiny`; tổng 78,205,119 byte kể cả metadata cache; `model.bin` 75,538,270 byte. Model load bằng `WhisperModel(..., device='cpu', compute_type='int8', local_files_only=True)` thành công.
- Mẫu kiểm thử do Windows Speech (voice có sẵn trên máy, tiếng Anh en-US) tạo local: “Hello. This is a speech recognition test. The video studio is running on this computer.” Không gọi TTS cloud hay sử dụng video bên thứ ba.
- Đọc danh sách voice trong sandbox ban đầu lỗi; chạy lại với quyền Windows được duyệt đã tạo được mẫu audio. FFmpeg ghép với video màu tự tạo thành `.studio/stt-live/sample.mp4`.
- Chạy CLI `process --mode transcribe` với đường dẫn model local, CPU, không `--allow-model-download`. Job `15edc6f8f7374900979240c6aefbdd67` thành công đến `awaiting_review`.
- Transcript thực có 2 đoạn, tự nhận diện `en`; text ghép khớp chính xác câu mẫu. Timestamps lần lượt 0–3340 ms và 4260–6580 ms. Đã kiểm tra schema, ID và số nguyên timestamp.
- Đầu ra `.studio/stt-live/output/15edc6f8f7374900979240c6aefbdd67.transcript.json`; báo cáo kèm SHA-256 model ở `.studio/stt-live/report.json`.
- Đặt đường dẫn model đã tải trong `.studio/settings.json`, CPU mặc định, `allow_model_download=false` vì model đã ở local. GUI đang mở cần mở lại để nạp cài đặt mới. Không ghi key hoặc bật đồng ý chi phí cloud.
- Không thay đổi mã ứng dụng trong lượt này, chỉ tải model, chạy smoke thực, cập nhật cài đặt local và tài liệu. Bộ test hồi quy gần nhất vẫn 87 passed; smoke STT này là kiểm tra bổ sung bằng model thật.
- Phạm vi kết luận: xác nhận model tiny nạp/suy luận CPU và pipeline thật tạo transcript. Chưa đo CER tiếng Trung, độ chính xác tập đại diện, benchmark CUDA hoặc chất lượng dịch cloud.

## Sửa giao diện bật/tắt và hiển thị bản dịch — 2026-12-01

- Phản hồi: người dùng không thấy bản dịch/nút tắt. Đã kiểm tra SQLite: job mới nhất `ad75a48cf9d4427aa0cee12b7b4915d1` có mode `transcribe`, completed, không lỗi. Dù `cloud_consent=true`, mode này chỉ tạo transcript nên không gọi dịch. Không diễn giải consent cũ thành quyền tự gọi API trong lượt sửa.
- Thêm công tắc Bật dịch đồng bộ với mode; tắt dịch tự bỏ tick cloud và khóa ngôn ngữ đích/cloud. Lưu/nạp lại mode vẫn yêu cầu đồng ý chi phí mới.
- Bảng review giải thích khi chưa có bản dịch, thêm Hiện cột bản dịch và Đóng bản dịch. Hàng đợi chọn dòng đầu khi chưa có lựa chọn để dễ mở kết quả.
- Thêm Dịch lời thoại này… tạo job mới từ transcript đã có, xác nhận cloud/chi phí và kiểm tra API key trước khi đưa vào queue. Không tải/nhận diện lại video; kiểm tra hash transcript parent, từ chối nguồn bị thay đổi. Giữ nguyên transcript/job gốc.
- Kiểm thử tập trung GUI/speech: 15 passed in 17.49s; Qt GUI smoke thành công, đã mở ảnh kiểm tra công tắc/nhãn. Hồi quy toàn bộ sau bổ sung lưu mode: **93 passed in 19.20s**. Compileall app/core/tests thành công.
- Không gọi dịch cloud thật, không phát sinh phí trong lượt kiểm thử. Mã entry main.py tiếp tục gọi app.desktop qua app.cli; sửa đúng nơi triển khai GUI và pipeline.

## Chẩn đoán provider_access của job 3e1151bd41af426288f3cecea66ec087 — 2026-12-01

- Job thực dùng Gemini `gemini-2.5-flash`, đích `vi`, thất bại ở translation. File lỗi cũ chỉ còn mã provider_access tổng quát; không lưu HTTP status/reason gốc, nên chưa thể khẳng định nguyên nhân của yêu cầu dịch cũ.
- Kiểm tra mã tìm thấy producer gộp HTTP 400/401/403/404 vào cùng thông báo. Đã sửa để phân biệt auth, key bị hạn chế, API chưa bật, quyền truy cập, model/endpoint, schema/param, billing/region và quota; chỉ xuất thông báo cố định, không ghi response gốc có thể chứa key/header/text.
- Thêm `scripts/check_provider.py`: chỉ đọc metadata model bằng API key trong Windows Credential Manager, không generateContent và không gửi transcript. Trong sandbox không nhìn thấy key; chạy lại bên ngoài sandbox với quyền được duyệt thành công.
- Metadata thực: key Gemini đã lưu được API chấp nhận; `gemini-2.5-flash` tồn tại và có supported_actions `generateContent`, `countTokens`, `createCachedContent`, `batchGenerateContent`. Báo cáo `.studio/provider-check.json`, generation_called=false. Metadata thành công chưa chứng minh quota/quyền generate hoặc JSON schema của yêu cầu dịch hợp lệ.
- Không tự bật billing, không thay key/model trong job và không chạy lại yêu cầu dịch có thể phát sinh phí. Bản sửa sẽ hiển thị nguyên nhân cụ thể hơn khi người dùng chủ động thử lại.
- Kiểm thử lỗi SDK Gemini thật bằng response fixture và hồi quy: **101 passed in 18.68s**. Compileall providers/core/scripts/tests thành công; không có request dịch thật trong tests.

## Xử lý HTTP 404 cho job 4ff7579cdce743378a6ad3780930dfae — 2026-12-01

- Job thực vẫn lưu provider Gemini, model `gemini-2.5-flash`, status failed/stage translation. Kiểm tra metadata bằng key đã lưu vẫn trả thành công; không coi metadata thành công là bằng chứng generation thành công.
- Đối chiếu https://ai.google.dev/gemini-api/docs/deprecations#gemini-2.5-flash-models: Gemini 2.5 Flash deprecated, truy cập 2.5 bị giới hạn cho người dùng từng sử dụng; từ 2026-12-01 được chỉ định chuyển sang Gemini 3.5 Flash-Lite. Google AI Developers Forum cũng mô tả tình huống get/list thành công nhưng generateContent trả 404: https://discuss.ai.google.dev/t/gemini-2-5-flash-visible-via-models-get-and-advertises-generatecontent-but-generatecontent-returns-404-model-or-resource/182253/2 . Đây là nguyên nhân phù hợp với lỗi job, chưa có trace chi tiết của yêu cầu generation để khẳng định tuyệt đối.
- Đã dùng endpoint list/get metadata thật: có `gemini-3.5-flash-lite`, supported_actions chứa generateContent. Báo cáo `.studio/provider-catalog.json` và `.studio/provider-replacement-check.json`; generation_called=false.
- Sửa DEFAULT_MODELS dùng Gemini 3.5 Flash-Lite; CLI chọn default theo provider (trước đó --provider gemini nhưng không truyền model có thể dùng nhầm default OpenAI). Không tự động fallback sang model trả phí khác.
- GUI có selector model nhập tay/chọn danh sách và nút Lấy danh sách model bất đồng bộ. Đổi provider xóa danh sách provider cũ. Hiển thị rõ metadata không đảm bảo quota/quyền chạy.
- Thêm Đổi model job… cho job dịch failed/cancelled/interrupted: chỉ cùng provider, xác nhận model mới, không tự enqueue/gọi API; giữ transcript và vô hiệu hóa artifact translation/TTS/subtitles/render. Không cho đổi job đang chạy/ở hàng đợi.
- Đã cập nhật riêng job `4ff7579cdce743378a6ad3780930dfae` từ `gemini-2.5-flash` sang `gemini-3.5-flash-lite` dưới workspace lock; job vẫn failed/chưa retry. Cập nhật settings nếu vẫn dùng đúng provider/default cũ; không thay cấu hình riêng khác. Báo cáo `.studio/model-fix-4ff7579cdce743378a6ad3780930dfae.json` không chứa key hoặc nội dung transcript.
- Hồi quy: **105 passed in 17.92s**. Qt offscreen GUI smoke thành công, compileall app/core/providers/scripts/storage/tests thành công. Test chứng minh đổi model không chạy job/generation và không mất transcript; model list dùng client mock không có method generation.
- Không gọi generateContent, không gửi transcript, không bật billing. Chưa nghiệm thu model thay thế dịch thành công end-to-end; người dùng cần chủ động Thử lại sau khi mở lại GUI. Giá và quota phụ thuộc project/tier.

## Dịch tăng dần, giới hạn yêu cầu và tiếp tục phần còn thiếu — 2026-12-01

- Người dùng yêu cầu video nhiều thoại dịch đến đâu hiện đến đó, giới hạn độ dài và bỏ qua phần đã dịch khi tiếp tục.
- Kiểm tra job thực: `1c815f3267ae4e2d8b3c6af895c68744` thất bại vì `provider_quota` và có 17 batch checkpoint. Chưa có partial JSON nên giao diện cũ không hiển thị phần đã làm. Nhóm nhỏ không làm tăng quota tài khoản.
- Thêm `core/incremental_translation.py`: cache riêng từng segment/fragment theo ID, source_text/timestamp và hash provider/model/target/glossary; giới hạn vận hành không làm mất cache hợp lệ. Giữ ID/timestamp bên ngoài, chia nội bộ đoạn quá dài theo ranh giới từ/câu, không cắt bỏ nội dung. Giữ kế hoạch fragment để khi giảm giới hạn vẫn bỏ qua fragment đã dịch.
- Mặc định mỗi nhóm tối đa 5 đoạn, 300 đơn vị từ, 2000 ký tự lời thoại; mặc định tối đa 4096 token đầu ra. Từ Trung không có khoảng trắng được tính theo ký tự Hán. Có ngân sách toàn bộ system/payload/glossary/context tối đa 16000 ký tự mặc định, không coi ký tự là số token chính xác của provider.
- Phản hồi có subset ID hợp lệ được lưu ngay, chỉ yêu cầu tiếp ID thiếu. Trùng/ID lạ/JSON sai vẫn bị từ chối. Nhóm phản hồi lỗi/truncated hoặc timeout được chia nhỏ; retry hữu hạn. HTTP 429 dừng ngay và giữ phần đã dịch, không gọi lặp hoặc tự bật billing.
- Ghi nguyên tử `translation.partial.json` sau mỗi kết quả nhóm, đủ mọi row theo thứ tự, chưa dịch để trống, fragment chưa xong có cảnh báo. Export partial ra thư mục người dùng trong khi chạy; final translation artifact chỉ hợp lệ khi hoàn tất toàn bộ.
- GUI tự hiện/cập nhật phần dịch từng nhóm, không giành lại focus sau khi người dùng đóng bảng. Có thể mở partial của job running/failed/cancelled/interrupted; khóa sửa trong lúc đang dịch. Poll theo mtime, chỉ thay cell đã đổi. Khôi phục batch cũ qua QProcess nền, không làm nặng UI thread.
- Cài đặt có giới hạn đoạn/từ/ký tự/token và nút Áp dụng giới hạn cho job đã chọn (chỉ job dịch đã dừng/lỗi). Giữ lịch sử cấu hình batch để nhập cache phiên bản cũ. Retry bỏ qua ID đã hoàn tất; thay source/model/target/glossary không dùng nhầm cache.
- Timeout subprocess dịch được tính theo thời gian không có tiến độ thay vì cắt tổng thời lượng job đang dịch đều đặn. API request vẫn có timeout riêng. Hủy/kill giữa chừng giữ lại file checkpoint nguyên tử. Khởi tạo provider lười: nếu toàn bộ segment đã cache thì không cần đọc key hoặc gọi API.
- Đã chạy `scripts/recover_translation.py 1c815f3267ae4e2d8b3c6af895c68744`: **khôi phục 340/787 đoạn**, còn 447 đoạn. Đầu ra `output/1c815f3267ae4e2d8b3c6af895c68744.translation.partial.json`; job vẫn failed/provider_quota, không tự chạy lại, generation_called=false. Các cache cũ được giữ nguyên.
- Kiểm thử tập trung trước khi thêm timeout/khôi phục: 35 passed; sau thêm split/resume: 19 passed; timeout không hoạt động, export partial trước lỗi, khôi phục fragment và limit migration đã được kiểm thử. Lượt hồi quy cuối, có kiểm tra không hiển thị partial của transcript cũ: **123 passed in 16.22s**. Qt GUI smoke và compileall thành công; đã xem ảnh Cài đặt để kiểm tra các ô giới hạn hiển thị đầy đủ.
- Lần test đầu trong môi trường hiện tại bị chặn thư mục TEMP mặc định; dùng thư mục test UUID mới dưới `.studio` (thuộc workspace), không thay quyền hệ thống. Không gọi dịch cloud có phí trong lượt này; mock chỉ trong tests, công cụ khôi phục chỉ đọc cache thật.

## Sửa nút tiếp tục trực tiếp trong bảng dịch — 2026-12-01

- Ảnh người dùng dừng ở 75/787 đoạn. Kiểm tra job `c9ad99b8fe824563bdf329a900f02e26`: status failed, stage translation, error provider_quota/HTTP 429; partial giữ 75/787. Không phải đã hoàn tất hoặc mất bản dịch; còn 712 đoạn.
- Nguyên nhân không thao tác tiếp được ở bảng này: nút Dịch lời thoại này tạo job mới và bị khóa cho partial; bảng chưa có action resume cho chính job đang xem, lỗi quota chỉ hiện ở tab hàng đợi.
- Thêm Tiếp tục dịch phần còn lại và Dừng dịch · giữ kết quả vào editor. Resume dùng review_job, không phụ thuộc lựa chọn lịch sử đang trỏ job khác. Chặn enqueue trùng; chỉ resume job translate đã dừng và có cloud_consent được lưu trước đó.
- Hiển thị rõ trạng thái đã dừng, số đã dịch/còn lại và error_code/message; HTTP 429 nhắc chờ quota, không hứa chia nhỏ sẽ tăng hạn mức. Cập nhật nút và lỗi khi state thay đổi, ngay cả không có file partial mới.
- Kiểm thử GUI tập trung: 13 passed. Hồi quy: **125 passed in 21.76s**. Có test resume đúng job khi lịch sử chọn job khác, chặn double click, lỗi quota và status transition không đổi partial.
- Đã render GUI offscreen với partial thật 75/787 của job, nút resume_enabled=true, 787 rows; mở ảnh `.studio/gui-smoke/resume-quota.png` để kiểm tra giao diện. Không bấm resume hoặc gọi provider thật, không đổi state/model/cache của job người dùng.

## Sắp xếp lại giao diện theo luồng thao tác — 2026-12-01

- Tách layout native Qt sang `app/views.py`, giữ controller/job/pipeline trong `app/desktop.py`. Giảm header, dùng khoảng cách và các nhóm nội dung rõ ràng; giữ nguyên năm tab và dữ liệu hiện có.
- Tạo dự án có ba bước: chọn video, chọn công việc, chọn thư mục xuất. Một selector chế độ thay cho công tắc dịch trùng lặp; ngôn ngữ đích/cloud chỉ hiện khi chọn dịch. Tùy chọn nguồn/Demucs và metadata thu gọn, metadata cũ ẩn khi thay nguồn. Các xác nhận và nút bắt đầu cố định bên dưới vùng cuộn.
- Công việc có bộ lọc trạng thái, tên file ngắn với tooltip đường dẫn, một hành động chính theo kết quả/trạng thái. Tác vụ phụ vào menu; chi tiết lỗi/đường dẫn thu gọn. Lọc danh sách rỗng xóa lựa chọn cũ và khóa thao tác. Kết quả dịch mới không tự chuyển tab.
- Bảng lời thoại ẩn ID, định dạng timestamp phút/giây/mili giây, ưu tiên hai cột văn bản. Chỉ hiện nút tiếp tục, tạm dừng, dịch từ transcript hoặc lưu/duyệt theo trạng thái phù hợp. Menu Hiển thị bật/tắt cột dịch. Hạn mức dịch được giải thích ngắn, mã kỹ thuật nằm trong tooltip.
- Cài đặt chia Dịch thuật / Nhận diện giọng nói / Nâng cao; ký tự/token/glossary thu gọn. Cài đặt riêng mở từ menu công việc, nạp model/giới hạn của đúng job và ghim ID đích. Áp dụng không đổi theo lựa chọn danh sách; rời màn hình khôi phục mặc định trước đó. Không tự enqueue hoặc gọi AI.
- Bổ sung kiểm thử lựa chọn chế độ, lọc không giữ job cũ, nút theo trạng thái và cài đặt ghim đúng job dù lịch sử chọn job khác. `pytest tests/test_gui.py`: 16 passed (lượt cuối 1.74s). Hồi quy toàn bộ: **128 passed in 17.08s**; sau các sửa nhỏ về nhãn/menu/metadata chạy lại 16 GUI tests thành công. Pytest dùng `--basetemp` UUID dưới `.studio` do TEMP mặc định bị chặn.
- `scripts/gui_smoke.py` thành công với nhập media thật qua QProcess, render 1200×850 và 880×650. Đã mở ảnh project/settings/editor để kiểm tra; footer và nút tiếp tục truy cập được ở kích thước nhỏ. Editor smoke dùng fixture tổng hợp riêng trong workspace test, không phải kết quả dịch thật. Ảnh tại `.studio/gui-smoke/project.png`, `project-compact.png`, `editor-compact.png`, `settings-job-compact.png`. Compileall app/scripts/gui_smoke.py/tests/test_gui.py thành công.
- README cập nhật đúng tên màn hình/nút/luồng mới. Không gọi provider, không phát sinh phí, không chỉnh job/cache của người dùng. Chưa kiểm thử thao tác chuột/playback thủ công hay các mức Windows DPI khác. `git status` không chạy được vì Git không có trong PATH hiện tại.

## Một provider/model dịch dùng chung cho mọi task — 2026-12-01

- Yêu cầu người dùng: không lựa chọn provider riêng theo task. Chẩn đoán: task `6ce6ac69bf5c4a3e92c29e822f001516` dùng OpenAI và lỗi auth; `c9ad99b8fe824563bdf329a900f02e26` dùng Gemini, lỗi quota. settings cũ chỉ lưu STT nên khởi động lại trở về mặc định OpenAI.
- Thêm `storage/translation_settings.py`: cấu hình provider/model chung ở `translation-provider.json`, không chứa key. Chuyển đổi từ settings cũ, hoặc dịch vụ của task dịch hoàn tất/chờ duyệt nếu settings không có dịch. CLI đầu tiên khởi tạo từ cấu hình yêu cầu nếu chưa có dịch vụ chung.
- GUI nạp dịch vụ chung sau defaults; tạo job/dịch transcript dùng cùng dịch vụ đã lưu. Lưu cài đặt đồng bộ các job dịch queued/failed/cancelled/interrupted. Khi chạy/tiếp tục, core đọc lại dịch vụ chung để không dùng snapshot provider cũ. Key lấy theo provider chung từ Credential Manager. Không đổi dịch vụ khi task đang chạy; dùng workspace lock khi lưu/đồng bộ.
- Bỏ thao tác model riêng khỏi giao diện cài đặt job; cài đặt riêng chỉ áp dụng giới hạn. Nhãn/header/nút lưu nói rõ dùng chung. Job hoàn tất/chờ duyệt giữ kết quả/lịch sử thực tế.
- Đồng bộ cấu hình giữ nguồn/audio/STT và toàn bộ file/cache cũ. Cập nhật hash cấu hình source checkpoint nếu chỉ đổi dịch vụ để tránh tải lại nguồn; vô hiệu hóa DB artifact dịch/TTS/subtitles/render phụ thuộc. Cache segment vẫn kiểm tra provider/model để tránh dùng nhầm bản dịch. Các lỗi đã lưu là lỗi của lần chạy trước; chưa chạy lại để xác nhận API.
- Kiểm thử mới: chuyển đổi STT-only, đồng bộ nhiều task không enqueue, lấy provider chung khi tiếp tục snapshot cũ, giữ file/source checkpoint và chặn đổi khi đang chạy. Lượt hồi quy đầu 130 passed/3 failed vì fixture mock dùng provider không được hỗ trợ `test`; sửa fixture thành provider hợp lệ, vẫn mock worker và không gọi mạng. Lượt cuối **133 passed in 15.94s**, GUI smoke/QProcess thành công, compileall thành công. Đã xem ảnh settings dùng chung; chưa live test provider.
- Đã chạy chuyển đổi thực dưới workspace lock: provider `gemini`, model `gemini-3.5-flash-lite`. Cả `6ce6ac69bf…` và `c9ad99b8fe…` đồng bộ cùng cấu hình, vẫn failed/chưa enqueue. Bản sao cấu hình trước chuyển đổi: `.studio/shared-provider-migration-backup.json`. Không xóa file, không đọc/in key, không gọi API hoặc phát sinh phí.

## Danh sách task gọn và thao tác trên cùng task — 2026-12-02

- Người dùng phản ánh danh sách quá rối và việc chuyển công đoạn tạo thêm task. Kiểm tra xác nhận `translate_review` tạo workspace/row con mới cho cùng transcript.
- Danh sách còn ba cột hiển thị: Video, Trạng thái, Thao tác. Ẩn mã/mode/stage trùng lặp; trạng thái diễn đạt ngắn. Mỗi dòng có Mở/Thử lại/Thư mục và menu Khác, callback chốt ID dòng trước khi thao tác. Bỏ toolbar lặp và thông báo dài khỏi màn hình chính; thông tin kỹ thuật nằm trong tooltip/Chi tiết thu gọn. Progress ẩn khi không có task chạy.
- Chỉ dựng lại danh sách khi dữ liệu thay đổi; giữ lựa chọn/vị trí cuộn, tránh timer đổi widget liên tục. Thêm đổi tên hiển thị và lưu trữ/khôi phục vào bảng metadata riêng; không xóa hay gộp task/file cũ. Bộ lọc Đã lưu trữ giúp khôi phục. Chặn lưu trữ task còn chạy/xếp hàng.
- Dịch từ transcript chuyển mode và cấu hình trên cùng job trong transaction, giữ source/STT/output directory và ID. Core có đường chạy translation_only kiểm tra hash transcript/artifact rồi dịch trực tiếp, không tải/probe/trích audio/STT lại. Hỗ trợ cả transcript chờ duyệt và đã hoàn tất. Double click hoặc gọi dịch lại khi đã chuyển mode không tạo/enqueue trùng. Legacy transcript_parent_job vẫn được đọc để tiếp tục task cũ.
- Nút Bắt đầu cho video đang active/pending mở lại đúng task thay vì thêm task trùng. Không gọi provider trong lượt triển khai; dialog chấp thuận cloud vẫn có khi người dùng chủ động dịch.
- Kiểm thử tập trung trước bổ sung: 27 passed; sau thêm kiểm tra cùng ID/đúng task/archive: 31 passed. Hồi quy cuối: **138 passed in 21.89s**. Tests chứng minh dịch trên task chờ duyệt/hoàn tất giữ ID/output/transcript, bỏ qua source/STT; bấm lặp chỉ enqueue một lần; row callback đúng ID dù chọn dòng khác; refresh không thay widget khi không đổi dữ liệu; archive/restore không xóa job; đổi tên không đổi source; Start lặp không sinh task trùng.
- `scripts/gui_smoke.py` thành công với nhập media thật qua QProcess. Dùng state UUID riêng cho mỗi lần smoke để không tích lũy dòng fixture. Đã mở ảnh `.studio/gui-smoke/queue-compact.png` ở 880×650 để kiểm tra ba cột/nút theo dòng. Fixture bản dịch chỉ dùng trong smoke, không phải kết quả provider thật. README cập nhật thao tác mới. Không tự thay đổi/xóa/gộp task người dùng; cần mở lại ứng dụng để nạp giao diện/schema mới.

## Tạo thuyết minh bằng AI33 / OpenSpeaker — 2026-12-02

- Người dùng yêu cầu tích hợp AI33. Đã đối chiếu nguồn chính thức https://openspeaker.ai/developers, https://openspeaker.ai/api-guide.txt và https://openspeaker.ai/openapi-generation.json. API base `https://api.openspeaker.ai`, auth `xi-api-key`, tạo `POST /v3/text-to-speech` với text/voice_id/speed, nhận task_id rồi poll `GET /v1/task/{task_id}`. Tài liệu OpenAPI công khai chỉ là discovery, không mô tả đầy đủ response từng workflow; chưa live xác minh cấu trúc response bằng tài khoản.
- Truy cập web trực tiếp ai33.pro bằng shell bị sandbox mạng, chạy lại với quyền được duyệt trả HTTP 403; browser host cũng không khả dụng. Đã tìm được API guide công khai qua openspeaker.ai, không dùng thông số từ các website không chính thức. Không gửi key hay nội dung người dùng trong lúc đọc tài liệu.
- Thêm adapter thật `providers/ai33.py` dùng HTTPS, timeout, không retry POST có phí; kiểm tra/ghim IP public và TLS hostname, không dùng proxy hệ thống. Tải CDN không gửi API key, kiểm tra từng redirect HTTPS/public, giới hạn byte và dung lượng trống. Phản hồi/HTTP lỗi được chuyển thành thông báo cố định, không ghi response nhạy cảm. Các response không nhận diện được báo lỗi, giữ mã xử lý, không tuyên bố hoàn tất.
- Tạo giọng liên tục từ toàn bộ bản dịch hoàn chỉnh đã lưu, tối đa 1.000.000 ký tự; không chia thành hàng trăm API task ngắn. `core/narration.py` kiểm tra artifact/hash/segment trước khi gửi, xác nhận cloud riêng cho TTS, không gửi video hoặc key Gemini/OpenAI. Cấu hình Voice ID/tốc độ chung ở narration-settings.json, key AI33 trong Windows Credential Manager.
- Tích hợp cùng task: chuẩn bị TTS đổi trạng thái/config trong transaction, không tạo row/workspace con. Core chạy trước các nhánh nhận diện/dịch, không tải/nhận diện/dịch lại. Giao diện Cài đặt → Giọng đọc có lưu key/voice ID/tốc độ 0.5–1.5, liên kết thư viện chính thức. Chọn task → Khác → Tạo giọng thuyết minh AI33 hoặc nút trong editor, có xác nhận số ký tự/giọng/credits trước khi enqueue. Bấm lặp không enqueue trùng. Có Nghe thuyết minh qua QtMultimedia.
- Cache theo kịch bản/giọng/tốc độ và phiên bản API, checkpoint ghi nguyên tử trước POST/sau khi nhận task_id/sau tải/sau xác minh WAV. Hủy/timeout sau nhận mã dùng lại mã cũ khi tiếp tục. Mất kết nối trong lúc POST chưa nhận mã bị chặn tự gửi lại để tránh trừ credits hai lần; có Khôi phục mã xử lý AI33 từ lịch sử đúng kịch bản/giọng. HTTP từ chối xác định như 401/422 lưu rejected để cho sửa key/cấu hình và thử lại; không tự nạp credits. Dừng trong ứng dụng không đảm bảo hủy việc/hoàn phí phía AI33.
- FFmpeg/FFprobe được kiểm tra trước POST. Audio tải về được xác minh, chuẩn hóa loudnorm -16 LUFS / -1.5 dBTP, xuất PCM WAV 48 kHz mono; chặn quá dung lượng/thời lượng và khác thời lượng sau chuyển đổi, kiểm tra hash bản xuất. Đầu ra JOB_ID.narration.wav và JOB_ID.narration.json; nguồn/transcript/bản dịch vẫn giữ. WAV cache hợp lệ có thể xuất lại không cần key/gọi provider. Sửa bản dịch tiếp tục vô hiệu hóa artifact TTS phụ thuộc.
- Thêm CLI `narrate JOB_ID --confirm-rights --cloud-consent [--voice-id ...] [--speed ...]`, dùng key đã lưu và cùng ID. Lệnh resume dùng checkpoint. README và extra narration cập nhật; CLI help/compileall thành công.
- Kiểm thử adapter/narration tập trung: 6 passed; GUI cũ: 21 passed trước test mới. Sau bổ sung GUI/CLI consent: tập trung 31 passed. Hồi quy cuối: **146 passed in 19.78s**. Tests gồm request contract công khai, không gửi key sang CDN/private URL, response lạ không báo thành công, hủy/tiếp tục chỉ submit một lần, cache WAV không cần key, sự cố POST không tạo lại, khôi phục mã, auth rejection, transcript thay đổi, consent CLI/GUI, giữ đúng task và không lưu key vào file. Dùng fixture sóng sine, mock mạng chỉ trong tests; FFmpeg/FFprobe, WAV, kiểm tra peak không clipping và đường dẫn Unicode chạy thật. Sau đó bổ sung guard định dạng API key đầu vào.
- Qt offscreen GUI smoke thành công, đã xem `.studio/gui-smoke/settings-ai33.png`. Không gọi generation API thật, không đọc/lưu key AI33 thật hoặc tiêu credits, không thay đổi task người dùng. Cần key/Voice ID và người dùng chủ động xác nhận để live test; chưa nghiệm thu chất lượng tiếng Việt, toàn bộ response theo tài khoản, phát audio thủ công hoặc quota/credits thực.
- Đây là nền tảng tạo narration cho Sprint 3, **chưa nghiệm thu đầy đủ Sprint 3**: chưa đồng bộ từng đoạn/timestamp, khớp thời lượng video, trộn nhạc nền, benchmark sai lệch thời điểm hay render video. File report/UI/README nói rõ giọng đọc liên tục, chưa ghép vào video. Không tích hợp clone giọng.

## Một cửa sổ làm việc, video ở trung tâm — 2026-12-02

- Theo yêu cầu người dùng, thay năm tab toàn màn hình bằng workspace native: task trái, video giữa, transcript/bản dịch dưới video, công cụ và cài đặt bên phải. `app/workbench.py` dùng QSplitter để thay đổi tỷ lệ, QStackedWidget đổi nội dung cột phải; route controller cũ giữ tương thích mà không thay vùng video. Cửa sổ mặc định 1440×900, hỗ trợ 880×650; dưới 1100 px tự thu danh sách task, có nút Task/Công cụ để mở lại/ẩn cột.
- Thanh đầu chứa đường dẫn/URL, Thêm file và Kiểm tra URL. File local được mở preview trước khi tạo task/chạy AI. FFmpeg QProcess nền lấy PNG có giới hạn 960×540 và timeout 10 giây, hiển thị giữ tỷ lệ; QMediaPlayer phát video với thanh tua/thời gian. Ảnh/URL nguồn đều được cập nhật theo task, xóa nguồn phát cũ khi nguồn mới chưa có để không phát nhầm video. Chọn timestamp trong bảng tua nguồn video. Preview không tải URL từ xa, không gọi cloud và không thay file nguồn.
- Chọn một task đồng bộ video, editor và công cụ cùng ID. Danh sách trái gộp tên/trạng thái trong một dòng hai hàng, menu … cho thao tác phụ. Các nút nhận diện/dịch/AI33/tiếp tục/dừng và lỗi đặt ở phải, bỏ nút trùng khỏi editor. Cài đặt mở trong cột phải, chọn nhóm bằng combobox để vừa cột hẹp; không rời video. Không tạo cửa sổ xử lý/task con mới.
- Thêm chuyển task chỉ tải sang nhận diện tại chỗ bằng `Repository.prepare_recognition`: giữ ID/output/source checkpoint, đổi mode và hash cấu hình trong transaction. Kiểm thử chứng minh không copy/tải lại source. Nhận diện→dịch→thuyết minh tiếp tục dùng cùng task như trước.
- Tách bản nháp file mới khỏi task đã chọn để timer không giành lại focus. Khi đổi task/thêm file/đóng, lưu bản dịch đang sửa ở trạng thái chờ duyệt; lỗi lưu giữ nội dung và ngăn chuyển/đóng. Các task chạy ở nền vẫn được hủy/tiếp tục qua hàng đợi hiện có, không gọi API trong lượt triển khai.
- Kiểm thử GUI cũ ban đầu cần cập nhật giả định tab/ba cột và đường dẫn: QUrl trả dấu / trong khi Windows Path dùng dấu \\, sửa so sánh theo Path. Thêm kiểm tra preview file thật không tạo task, chọn task đồng bộ đúng video/lời thoại, mở cài đặt vẫn giữ vùng giữa, tự lưu sửa khi chuyển task, chuyển download→STT dùng checkpoint. Fixture GUI báo lỗi bất ngờ bằng pytest.fail để không treo do modal trong test.
- Hồi quy cuối **149 passed in 28.65s**; GUI tập trung sau bố trí nút phải: 24 passed. `scripts/gui_smoke.py` thành công với media tự tạo và QProcess import thật; đã xem ảnh 1440×900 và 880×650 (project.png, settings-ai33.png, editor-compact.png). Ảnh video là frame thật lấy bằng FFmpeg từ media fixture, không phải placeholder giả. Compileall thành công; sau hồi quy bổ sung guard không chạy poster trì hoãn khi cửa sổ đã đóng.
- README cập nhật workspace/luồng thao tác. Không xóa/gộp task hoặc gọi provider thật, không phát sinh phí. Chưa kiểm thử playback/âm thanh thủ công ở mọi codec/DPI trên Windows; QMediaPlayer backend có log cảnh báo MFT trong môi trường offscreen, nên chỉ xác nhận preview ảnh/metadata và bố cục đã kiểm tra, không coi đó là nghiệm thu playback đầy đủ.

## Sửa đọc trạng thái AI33 và khôi phục audio thật — 2026-12-02

- Task `6ce6ac69bf5c4a3e92c29e822f001516` failed/ai33_response ở validate, nhưng checkpoint accepted đã có task_id AI33. Không gửi lại kịch bản hoặc POST tạo giọng.
- Thêm `scripts/check_ai33_task.py` chỉ GET mã đã nhận, báo cáo cấu trúc đã làm sạch: tên trường, status/progress, loại/độ dài dữ liệu; không in key, kịch bản hay signed URL. Sandbox không đọc được key; chạy lại với quyền được duyệt đọc Credential Manager và API chính thức thành công. Report `.studio/ai33-status-shape.json`.
- GET thực trả `status=done`, progress=100, audio_url trong metadata và trường metadata.v3. Parser cũ đã hỗ trợ done/metadata.audio_url nhưng chặn nhãn trung gian chưa biết trước khi máy chủ xử lý xong. Phản hồi tại thời điểm lỗi ban đầu không được lưu nên không khẳng định nhãn cụ thể của lần lỗi đó.
- Bổ sung normalize status/state/task_status, trạng thái trung gian doing/created/initializing/starting/submitted. Envelope ID hợp lệ + progress chưa đủ 100 tiếp tục chờ hữu hạn dù nhãn mới; không báo thành công hoặc submit lại. Failed/rejected/expired vẫn dừng. GET trả ID khác được chặn để không tải nhầm audio. Lưu last_status sạch vào checkpoint sau mỗi poll; ghi stage tts thay vì để validate trong suốt quá trình chờ.
- Thêm chế độ `--recover-audio` trong công cụ chẩn đoán, khóa workspace và dùng client có submit bị chặn tuyệt đối. Đã chạy trên task thật: tải audio từ CDN AI33, FFprobe/FFmpeg xác minh, chuẩn hóa và xuất `output/6ce6ac69bf5c4a3e92c29e822f001516.narration.wav`. Job completed/completed, error_code=null; WAV 48 kHz mono 16 bit, **17.04598 giây**, 1,636,492 bytes. Không tạo task local mới, giữ nguyên bản dịch và remote task_id. generation_called=false; không gọi POST generation.
- Kiểm thử tập trung narration: 8 passed. Thêm fixture đã làm sạch theo shape GET thật, trung gian đang xử lý/nhãn mới với progress, ID mismatch và status checkpoint không chứa text/token. Hồi quy **151 passed in 21.17s**. README cập nhật mức xác minh thực tế. Chưa nghe/đánh giá chất lượng tiếng Việt thủ công và chưa đo KPI đồng bộ; đây vẫn là WAV thuyết minh liên tục, chưa ghép video.

## Tạo giọng theo timeline và tự gắn vào Bản sửa — 2026-12-02

- Người dùng yêu cầu căn thuyết minh và tự chèn vào preview. Thêm `core/timeline_narration.py`, tái sử dụng speech cache/checkpoint từ narration cũ. `prepare_narration` mặc định timeline cho yêu cầu mới; config cũ thiếu tts_mode vẫn chạy continuous khi tiếp tục, không tự tạo thêm API request cho job cũ. Cùng ID/workspace/task, không xóa video hoặc file narration cũ.
- Preflight video nguồn/hash, timestamp, bản dịch đủ ID trước khi gọi AI33. Mỗi văn bản đoạn/giọng/tốc độ dùng cache riêng; câu không đổi không tạo lại khi sửa câu khác hoặc đổi timestamp. Xử lý tuần tự, lưu current_segment và task_id từng cache, giữ cơ chế chống POST lặp khi trạng thái gửi chưa rõ. Khôi phục mã AI33 gắn đúng đoạn đang chờ; công cụ existing-only chặn gửi trước khi ghi submit intent.
- Audio đoạn chuẩn hóa PCM 48 kHz mono. Đặt offset theo start_ms × 48 sample, chèn silence trước/giữa/sau để giữ thời lượng video. Khoảng cho phép là end_ms và mốc bắt đầu kế tiếp, không cho hai câu cùng chiếm một khoảng. Đoạn dài dùng atempo trong giới hạn 1.5×; thử căn lại hữu hạn hoàn toàn local. Không cắt đuôi câu hoặc trộn chồng: vượt giới hạn ghi cảnh báo ID/start/speech_ms/budget trong narration-timeline.json, giữ audio và dừng xuất preview để người dùng rút gọn. Đối chiếu filter theo https://ffmpeg.org/ffmpeg-filters.html#atempo.
- Khi tất cả đoạn vừa, xuất JOB_ID.timeline.wav, JOB_ID.timeline.json và JOB_ID.preview.mkv. Stream-copy video, giữ kích thước/FPS/codec, thay audio gốc bằng timeline PCM; không trộn nhạc nền trong bước này. Kiểm tra thời lượng/dung lượng/hash, kiểm tra lại bản dịch và nguồn trước khi publish artifact trong transaction. Một file mux và một QMediaPlayer giúp play/pause/seek dùng cùng đồng hồ, không phát hai player độc lập.
- GUI có Bản gốc/Bản sửa ở đầu vùng video và nút Xem / nghe Bản sửa dễ thấy bên phải. Artifact preview hợp lệ mới được bật; hoàn tất task đang xem tự chọn Bản sửa. Chuyển bản/seek giữ nguồn media tương ứng. Sửa bản dịch vô hiệu hóa tts/preview và quay về bản gốc; duyệt không đổi text giữ preview hợp lệ. Cho sửa bản dịch của task hoàn tất hoặc TTS đã dừng để rút gọn câu tràn; khóa editor trong khi chạy/xếp hàng, kể cả file chưa đổi mtime.
- Dialog tạo giọng cho biết số đoạn/tối đa số request, cảnh báo credits theo từng đoạn và việc thay audio gốc. CLI narrate mặc định timeline, help/cloud-consent cập nhật. Không tự coi file narration liên tục 17 giây cũ là đã khớp timeline; người dùng cần chủ động tạo theo đoạn và xác nhận credits.
- Kiểm thử timeline thực tế với sóng sine/FFmpeg: đúng sample offset, silence ở khoảng trống, tổng số sample bằng thời lượng nguồn, tempo không vượt 1.5×, không clipping fixture, audio giải mã từ MKV đúng byte WAV timeline. Hash packet video trước/sau bằng nhau để chứng minh không encode lại. Hủy/tiếp tục không submit lại đoạn đã nhận mã; sửa một câu chỉ synthesize câu mới; tràn hoặc timestamp trùng dừng trước preview, cảnh báo rõ và cho sửa/tiếp tục. Test đầu bị fail do hai fixture one/shorter cùng trỏ một file đã sửa dài; tách fixture và chạy lại thành công.
- Hồi quy **158 passed in 42.13s**. Sau sửa guard edit khi chạy: GUI 25 passed. Sau tăng kiểm tra audio mux: timeline/narration 14 passed. Compileall và CLI help thành công. GUI smoke thành công; đã xem `.studio/gui-smoke/workbench-revised.png` với Bản sửa/nút nghe hiển thị. Media/audio trong smoke là fixture tự tạo, không phải giọng AI thật; không gọi provider hoặc tiêu credits trong lượt này.
- Chưa live test nhiều request đoạn ngắn với AI33 trên tài khoản người dùng, chưa đo KPI sai lệch âm tiết <=300 ms trên bộ mẫu có nhãn/đánh giá chất lượng atempo tiếng Việt, chưa nghe playback thủ công mọi codec/DPI. Căn file theo mốc sample đã kiểm thử; không tuyên bố mọi video/câu đọc đều vừa tự động. Trường hợp không vừa dừng và cảnh báo, cần sửa lời. Trộn nhạc nền, subtitle và render MP4 phát hành vẫn chưa được nghiệm thu Sprint 3/4 đầy đủ.

## Sprint 3 — hoàn thiện mã lồng tiếng, trộn và QA fixture — 2026-12-02

- Đã đối chiếu mục Sprint 3 trong AGENTS.md: adapter/giọng/cache/khớp thời gian đã có, phần còn thiếu là trộn nhạc nền, chuẩn hóa toàn bản và báo cáo nghiệm thu.
- Checklist mã/fixture: [x] stem Demucs có kiểm tra hash/CPU fallback/consent; [x] trộn/ducking/chuẩn hóa chống clipping; [x] xuất dubbed_audio và tự gắn preview; [x] cài đặt GUI/CLI cùng task; [x] QA audio mẫu và báo cáo phần cứng/kết quả; [x] tài liệu giới hạn live/provider. Nghiệm thu chất lượng AI trên dữ liệu thực còn mở như bên dưới.
- Không gọi API có phí hoặc tải model thật khi chưa được chấp thuận. Demucs là dependency tùy chọn; chỉ dùng mock trong kiểm thử nhánh lỗi/provider, xử lý audio/mux chạy FFmpeg thật.

- Thêm interface `SpeechProvider`; adapter thực AI33 tiếp tục dùng cache theo text/giọng/tốc độ, checkpoint mã remote và chống POST lặp. Căn timeline giữ timestamp/giới hạn tempo và dừng khi câu tràn; xuất segment schema có voice_id/audio_path/cảnh báo riêng, không sửa translation.json. Đổi nhạc/gain không tạo lại lời đọc đã cache.
- `core/background.py` tái sử dụng stem no_vocals khi hash nguồn/cấu hình/nội dung hợp lệ. Thiếu consent/dependency dừng trước yêu cầu AI33. Chạy Demucs trong subprocess, CUDA lỗi thử CPU một lần, hủy không retry. Cache Torch/HuggingFace nằm trong workspace. Không dùng nguyên track có lời làm nhạc dự phòng; cảnh báo sót giọng cần nghe thủ công. Artifact stem từ bước STT có thể tái sử dụng. Permission tải model không lưu trong cấu hình dùng chung; snapshot job phục vụ lần chạy đã xác nhận.
- `core/audio_mix.py`: trộn float trước khi lượng tử hóa, gain nhạc, sidechaincompress ducking, loudnorm hai lượt với mục tiêu −16 LUFS/−1.5 dBTP, đo lại output và kiểm tra sample/true peak/clipping. Nếu đổi độ dài, peak >−1 dBTP hoặc clipping thì dừng xuất. Cache dùng fingerprint đầy đủ và hash output; rút tên thư mục hash xuống 16 ký tự để tránh Windows MAX_PATH, vẫn đối chiếu fingerprint đầy đủ. Sửa parser loudnorm để đọc JSON khi FFmpeg có log phía sau.
- Xuất `JOB_ID.dubbed_audio.wav` 48 kHz stereo 16 bit, giữ voice-only timeline.wav, báo cáo timeline.json/segment JSON và preview.mkv stream-copy hình, audio là bản trộn. Cập nhật vô hiệu hóa artifact dubbed_audio khi sửa bản dịch; duyệt không đổi chữ giữ artifact hợp lệ. Cùng ID task và cùng media player.
- GUI thu gọn phần Nhạc nền và âm lượng trong Cài đặt → Giọng đọc; gain/ducking/device và consent lần chạy. Nhãn QA dưới nút Xem/nghe chỉ hiện khi báo cáo khớp hash audio. CLI narrate có keep-background/background-gain/no-ducking/separation-device/allow-separation-model-download. Đã xem ảnh `settings-ai33-mix.png` và `workbench-revised.png` của smoke, nội dung fixture ghi rõ không phải AI thật.
- Đã cài extra Demucs vào `.venv` sau quyền truy cập mạng được duyệt: Demucs 4.1.0, torch 2.15.0+cpu. `python -m demucs.separate --help` exit 0, có đầy đủ cờ two-stems/device/out/name; `pip check`: No broken requirements found. Import và kiểm tra CUDA thực: False. Dù có RTX 4050 Laptop/6141 MiB/driver 573.22, lần cài hiện tại là CPU; không tuyên bố benchmark GPU. Chưa tải trọng số. Đối chiếu mã package hiện hành: 4.1 thử HuggingFace rồi legacy Torch, vì vậy cô lập cả HF_HOME/HF_HUB_CACHE/TORCH_HOME trong workspace. pyproject extra separation yêu cầu >=4.1,<5.
- `scripts/sprint3_qa.py` tạo 6 giây video 320×180/25 FPS, ba tone có mốc bắt đầu biết trước và nhạc tự tạo; chạy FFmpeg/fit/timeline/mix/mux thật. Báo cáo `.studio/sprint3-qa/e63ceed26229/report.json`, con trỏ latest.json. Kết quả: passed=true, offset tối đa 0.020833 ms, tempo lớn nhất 1.212×, 288000 sample frames, −16.01 LUFS, −13.17 dBTP, clipped_samples=0, packet video giữ nguyên. Máy Windows 11 10.0.26300, Python 3.14.3, FFmpeg/FFprobe 8.1.2, Intel64 Family 6 Model 154/12 logical CPUs. Thời gian lần cuối 0.588 s có tái sử dụng cache; không coi là benchmark cold/AI.
- Kiểm thử mới bao gồm nhạc lớn có tổng peak vượt 0 dBFS trước normalize, đo ducking theo dải tần, không clipping/đúng sample/hash cache, GPU→CPU bằng mock subprocess, stem hỏng bị từ chối, consent không lưu, giới hạn đĩa/bytes, đổi gain giữ cache giọng và preflight thiếu consent/dependency không submit AI33. Mock chỉ trong tests, không thay provider thực.
- Lệnh đã chạy: pytest toàn bộ với `-p no:cacheprovider --basetemp .studio/pytest-<UUID>`; compileall app/core/providers/storage/workers/scripts/tests; `main.py narrate --help`; `scripts/gui_smoke.py`; `scripts/sprint3_qa.py`; `pip check`; Demucs help/import. Lần hồi quy trước chốt: **163 passed in 42.73s**, tập trung **39 passed in 17.72s**. Kết quả lượt cuối sau bổ sung preflight được ghi tiếp bên dưới.
- Giới hạn: chưa live test AI33 nhiều đoạn, chưa nghe/đánh giá atempo tiếng Việt hoặc đo onset âm tiết ≤300 ms trên tập có nhãn; số offset trên chỉ là waveform tổng hợp. Chưa chạy neural separation thật do chưa có consent tải trọng số, nên chất lượng stem và CPU/GPU inference thật chưa nghiệm thu; fallback chỉ kiểm thử nhánh lỗi với mock. Chưa benchmark video dài/quota/cloud, playback âm thanh thủ công mọi codec/DPI. Phụ đề/MP4 phát hành thuộc Sprint 4; mã Sprint 3 có kiểm thử offline nhưng chưa tuyên bố toàn bộ KPI nghiệm thu AI thực.
- Hồi quy chốt sau cài Demucs và bổ sung preflight/cache HuggingFace: **164 passed in 42.93s**. Compileall exit 0; QA fixture lần cuối passed=true, không gọi provider. Không thay đổi/xóa task hoặc dữ liệu nguồn người dùng.

## Tinh chỉnh giao diện theo trình biên tập video — 2026-12-02

- Theo yêu cầu giảm rối: thanh đầu gọn với Thêm video/Nhập URL, đường dẫn chỉ hiện khi cần; thư viện trái, viewer giữa, inspector phải, dock dưới trải ngang với Timeline/Lời thoại. Bỏ tên file lặp trong inspector/editor, tên viewer một dòng rút gọn giữa và tooltip đầy đủ. Theme xám tối, viền/nút nhỏ hơn, phân cấp màu rõ; thu gọn các nút bước đã qua, ưu tiên nút nghe Bản sửa và hạ tạo lại giọng thành nút phụ. Gộp phát/tạm dừng, dùng icon native; ẩn thanh tiến độ dịch khi đủ đoạn.
- Thêm `app/timeline.py`: ruler tự chọn bước theo thời lượng/zoom, timecode mili giây, playhead theo media player, track V1/S1/A1 từ nguồn/timestamp/báo cáo thật. Không vẽ waveform giả. Track giọng cần preview hợp lệ, synchronized_to_video và hash bản dịch khớp, dùng actual_end_ms của từng đoạn. Sửa bản dịch hoặc đổi task loại bỏ dữ liệu giọng không còn hợp lệ.
- Bấm timeline để tua/chọn đoạn, bấm đúp/Enter mở đúng dòng trong tab Lời thoại, phím trái/phải/Home/End/Space có tác dụng khi timeline có focus. Zoom ngang 1–32×, Vừa khung và cuộn theo playhead. Giữ tính năng sửa/lưu/duyệt bảng và tự lưu khi chuyển task; vẫn dùng một task cho các bước và một QMediaPlayer.
- Đọc thời lượng local bằng FFprobe QProcess nền trước khi phát để timeline có chiều dài thật. Timeout 10 giây, từ chối kết quả cũ khi đã đổi source, dọn process lúc đóng; không chặn UI hoặc gọi API. Mô hình/media nguồn và task người dùng được giữ nguyên.
- GUI hiện có **25 passed**; thêm 3 bài kiểm thử timeline cho click/phím/tọa độ zoom/scroll/không suy diễn giọng, nâng nhóm GUI lên **28 passed in 4.08s**, exit 0. Bổ sung test tích hợp thời lượng file local, mở dòng từ timeline và vô hiệu hóa track giọng khi sửa. Phát hiện Qt abort lúc teardown khi hai module tạo QApplication có vòng đời khác nhau; giữ một QApplication theo session trong fixture, chạy lại thành công. Không bỏ qua mã thoát lỗi dù pytest từng in số bài đạt.
- `scripts/gui_smoke.py` nhập media bằng QProcess thật, kiểm tra Bản sửa/QA/track giọng/thời lượng và chụp 1440×900, 880×650. Đã xem `editor-timeline.png`, `timeline-compact.png`, `workbench-revised.png`, `project-compact.png`; cả ba track có thể thấy ở cửa sổ nhỏ. Chỉnh ruler có phần trăm giây khi khoảng chia nhỏ hơn 1 giây, tránh lặp nhãn 00:00. Compileall app/scripts/tests thành công. README cập nhật thao tác mới.
- Phạm vi: timeline điều hướng theo kết quả đã có, chưa có thao tác kéo cắt/ghép clip hay kéo thay timestamp. Kiểm thử dùng fixture local và Qt offscreen; chưa nghiệm thu mọi DPI/codec/phát âm thanh thủ công. Không gọi API có phí, không tải model hoặc tạo task người dùng mới trong lượt tinh chỉnh.
- Dọn nguồn/video output/audio output của player khi đóng; test/smoke giải phóng widget bằng DeferredDelete trước khi hủy QApplication. Nhóm GUI cuối **28 passed in 4.38s**, exit 0. Smoke cuối chạy trực tiếp, kiểm tra mã thoát native: exit 0; compileall exit 0. Lượt hồi quy dùng tên basetemp dài gặp 9 io_error tại cache audio; chuyển sang đường dẫn workspace ngắn `.studio/t-<10 ký tự>` để tránh giới hạn đường dẫn Windows của fixture. Hồi quy cuối **167 passed in 32.06s**, exit 0. Không thay đổi cơ chế/cache TTS trong lượt giao diện này.

## Chuyển AI33 sang một SRT cho toàn bản dịch — 2026-12-02

- Người dùng yêu cầu gửi SRT thay từng câu. Đối chiếu tài liệu chính thức: https://openspeaker.ai/srt-to-speech, https://openspeaker.ai/api-guide.txt, https://openspeaker.ai/developers. API hiện tại nhận SRT trong trường text của POST /v3/text-to-speech, auto-detect timestamp; không tự thêm tham số hay endpoint chưa được mô tả. Theo hướng dẫn, SRT speed=1, timeline tối đa 5 giờ/1.000.000 ký tự gồm header, cue chồng sẽ được provider trộn; UI cảnh báo hệ số SRT 1.2× và câu dài có thể đọc nhanh. Không gọi POST có phí để live test.
- `core/srt.py`: serialize số cue liên tiếp và HH:MM:SS,mmm UTF-8, thu gọn whitespace trong lời để không chèn nhầm block, xác thực ID/nội dung/timestamp, từ chối cue chồng/thiếu lời/quá giới hạn. Ghi SRT nguyên tử. Đầu ra `JOB_ID.narration.srt`, artifact narration_srt phụ thuộc hash bản dịch, lưu trước yêu cầu generation để có file kiểm tra.
- Yêu cầu tạo giọng mới mặc định tts_mode=srt, settings speed=1.0. `core/srt_narration.py` gửi nguyên SRT qua speech_audio đúng một lần khi chưa có cache/mã remote. Namespace cache ai33-srt-v1 tách khỏi văn bản/đoạn cũ; poll/download/hủy/recover ID/khóa submit chưa rõ trạng thái tiếp tục dùng cơ chế cũ. Không tự fallback về gửi từng câu khi SRT lỗi. Task cũ mode timeline/continuous tiếp tục đúng checkpoint cũ; chỉ hành động tạo giọng mới đã xác nhận mới đổi mode.
- Sửa một câu/timestamp cần generate lại cả SRT; SRT/voice không đổi hoặc chỉ đổi mức nhạc dùng lại audio nguyên file. Sửa bản dịch vô hiệu hóa narration_srt/tts/dubbed_audio/preview, duyệt không đổi chữ rebase artifact. Công cụ GET-only khôi phục cập nhật namespace SRT và vẫn cấm submit.
- Giữ nguyên audio timeline provider trả về, không atempo toàn file; kiểm tra thời lượng từ end cue cuối (dung sai thiếu 250 ms/dư 1000 ms), thêm im lặng tới độ dài video. Nếu vượt video, chỉ bỏ đuôi đã kiểm tra gần im lặng (peak sample ≤32/32768); còn tín hiệu thì báo srt_audio_overflow, giữ cache và không publish preview. Dùng chung finish_timeline để trộn nhạc/normalize/QA/hash/stream-copy preview, cùng task/media clock.
- Báo cáo timing_source=provider_srt và ghi rõ chưa đo onset từng âm tiết; timeline UI vẽ các cửa sổ SRT đã yêu cầu, không giả actual_end_ms đã đo. File segment có voice_id nhưng audio_path=null vì giọng SRT là file chung; waveform/metadata audio độc lập từng câu không được bịa. Giữ xuất timeline.wav/dubbed_audio.wav/preview.mkv và report như trước.
- GUI đổi nút thành Tạo giọng từ SRT; tốc độ khóa 1.0, hộp xác nhận nói rõ một generation request, ký tự gồm timestamp, chi phí và việc sửa câu phải tạo lại cả file. CLI narrate mặc định SRT; --speed khác 1.0 bị từ chối rõ ràng. README cập nhật luồng/cache và giới hạn. Không đổi API key/provider chung hoặc tự tạo task local khác.
- Kiểm thử mới 8 bài: serializer/UTF-8/Unicode/giới hạn/overlap; payload API nguyên SRT; hai câu một submit; khoảng lặng đầu/số sample; cache nguyên file; POST không rõ trạng thái chặn lặp; recover/hủy/tiếp tục giữ ID; sửa một câu regenerate cả file; audio ngắn sai/overflow còn lời không publish; codec tail gần im lặng được kiểm tra trước bỏ. Provider mock chỉ trong tests; WAV/normalize/trộn/mux/FFprobe chạy thật. Lượt đầu lỗi import helper silence vốn là hàm lồng trong writer cũ, đã thay bằng vòng ghi silence cục bộ và chạy lại 7 bài ban đầu đạt, sau đó bổ sung contract payload.
- Hồi quy cuối **175 passed in 39.17s**, exit 0 với basetemp ngắn trong workspace. Compileall thành công, CLI narrate --help và GUI smoke nhập thật exit 0. Chưa live test SRT generation trên tài khoản AI33, chưa chứng nhận onset tiếng Việt/chất lượng tự tăng tốc từng cue hay quota thực; không tiêu credits hoặc tải model trong lượt triển khai này.

## Reset toàn bộ task theo xác nhận người dùng — 2026-12-02

- Người dùng chọn xóa toàn bộ task/dữ liệu trung gian, giữ video nguồn, file xuất, cài đặt và API key. Kiểm kê 14 task/14 thư mục có .owner hợp lệ, không job đang giữ khóa. Giữ khóa độc quyền active.lock trong khi reset, xác minh đường dẫn tuyệt đối bên trong .studio/jobs, từ chối reparse point trước thao tác đệ quy.
- Chuyển 3 bản video nguồn trong workspace sang `.studio/preserved-media/<job_id>/source.mp4`; không xóa video nguồn ngoài workspace hoặc thư mục output. Xóa artifacts/archived_jobs/task_names/jobs bằng transaction với foreign_keys=ON, rồi xóa đúng 14 thư mục task đã xác minh bằng PowerShell Remove-Item -LiteralPath.
- Xác minh thực tế: bốn bảng còn 0 bản ghi, .studio/jobs trống, SQLite integrity_check=ok/foreign_key_check không lỗi. SHA-256 của 74 file được bảo vệ (file xuất, video gốc và cấu hình JSON) không đổi; 3 video chuyển chỗ khớp hash trước reset. Không đọc/ghi keyring, không xóa model hoặc dữ liệu kiểm thử workspace khác. Báo cáo `.studio/reset-report.json`; kế hoạch thao tác tạm đã xóa.

## Sửa lặp thông báo và không đóng được ứng dụng sau reset — 2026-12-02

- Người dùng báo app bị kẹt. Get-Process trong sandbox không trả tiêu đề cửa sổ; kiểm tra CIM được cấp quyền xác nhận GUI cũ vẫn chạy: launcher venv PID 31264, Python child PID 5208/parent 31264. Cơ sở dữ liệu hiện không có task. Đã xác minh executable/quan hệ cha-con rồi chỉ dừng hai tiến trình này theo yêu cầu đóng app; kiểm tra lại số tiến trình cũ còn lại=0. Không xóa thêm dữ liệu người dùng.
- Tái hiện bằng GUI fixture: cửa sổ giữ review_job nhưng hàng jobs đã bị reset; save_pending_review trước đây gọi repo.get và chặn close bằng cảnh báo. Timer/modal nested loop có thể lặp lại. Sửa nhánh job_not_found để bỏ tham chiếu task đã xóa, không tái tạo task; refresh_jobs loại bỏ review cũ. Hộp lỗi có guard chống reentry; không refresh khi đang báo lỗi/đóng/đã đóng.
- closeEvent có guard reentry/idempotency, dừng timer trước khi thoát, tự lưu một lần, callback nền hẹn đóng qua event loop. Queue chuyển trạng thái shutting_down, không nhận/chạy job tiếp theo; cancel/finished chịu được hàng job hoặc thư mục đã bị reset. Yêu cầu hủy hợp tác trước, sau 6 giây dừng đúng cây QProcess thuộc cửa sổ bằng taskkill /PID /T /F trên Windows, giữ checkpoint, không submit lại cloud. Không terminate launcher Windows trước watchdog vì có thể bỏ sót Python child. Auxiliary/PID không thuộc app không bị tác động.
- Thêm 4 tình huống hồi quy GUI: reset task khi editor còn mở rồi thoát trực tiếp hoặc qua refresh; lỗi nested không mở dialog lặp; tiến trình sleep do test tạo bị dừng và cửa sổ đóng. Sửa vị trí chèn test ban đầu làm phần cuối một test cũ bị gắn nhầm, chạy lại đầy đủ. Sandbox chặn taskkill với Access denied; chạy bài kiểm thử bằng quyền được duyệt, không bỏ qua thất bại. Nhóm GUI: **29 passed in 4.92s**, exit 0. Compileall và GUI smoke nhập local/QProcess exit 0. Không gọi provider/tải model hoặc sửa settings/API key.
- Hồi quy toàn bộ cuối: **179 passed in 37.30s**, exit 0, dùng basetemp ngắn trong workspace và quyền Windows cho bài test kết thúc cây tiến trình do test tạo.

## Giữ âm thanh gốc và giảm khi có thuyết minh — 2026-12-02

- Theo yêu cầu người dùng, thêm nguồn mix original bên cạnh demucs. Original trích xuất/tái sử dụng audio gốc giữ stereo/channels qua FFmpeg và hash nguồn, không gọi Demucs/tải model. Âm gốc đi qua gain ngoài lời đọc (mặc định UI 100%) và sidechaincompress điều khiển bằng giọng timeline: attack 15 ms, release 250 ms, ratio 8/threshold 0.03, giảm khi có tín hiệu đọc rồi trở lại. Đối chiếu https://ffmpeg.org/ffmpeg-filters.html#sidechaincompress. Bản cuối tiếp tục normalize/QA và mux cùng video.
- GUI Cài đặt → Giọng đọc → Nhạc nền và âm lượng: Giữ âm thanh video, chọn Âm thanh gốc · tự giảm hoặc Nhạc tách (Demucs), mức ngoài lời đọc. Nguồn original luôn ducking, không yêu cầu consent model; thiết bị/consent Demucs chỉ bật trong chế độ tách nhạc. Bật original/gain=1/ducking trong cấu hình dùng chung hiện tại theo yêu cầu, giữ Voice ID/cấu hình khác/keyring, không sửa config task đang chạy. Cấu hình job cũ thiếu source tiếp tục hiểu là demucs để không âm thầm đổi hành vi khi resume.
- Thêm `core/remix.py` và nút Trộn lại âm thanh · không tạo giọng. prepare_remix kiểm tra artifact giọng và bản dịch; worker xác minh SHA/nguồn/thời lượng/danh sách segment rồi trộn/mux lại. tts_remix_only đi vào nhánh local tuyệt đối không gọi speech_audio/AI33; resume lỗi remix vẫn local, không fallback generation. Giữ cùng task, voice hash và file nguồn; chuyển player về Bản gốc trước khi worker thay preview. Nút tạo giọng mới xóa remix_only như bình thường.
- Fingerprint mix version 2 có source, không lấy nhầm cache demucs/voice-only cũ; report/QA/GUI phân biệt giữ nguyên audio gốc và nhạc tách. original_audio_in_preview phản ánh đúng track đã trộn, cập nhật nhãn đang trộn/tiếp tục trộn thay thông báo có phí. CLI thêm --background-source original/demucs. README mô tả cách áp dụng lại Bản sửa không tạo giọng mới.
- Kiểm thử FFmpeg thật với voice 880 Hz có khoảng im lặng và track gốc 100 Hz dài 4 giây: âm gốc trong đoạn đọc thấp hơn 30% so với trước, sau câu trở lại trong 90–110% mức trước, giọng nổi hơn nền, 192000 frames, clipped_samples=0. Kiểm thử trích xuất gốc/cache không động tới Demucs và giữ hash video. Kiểm thử SRT→remix gốc→đổi gain giữ nguyên voice hash/số submit AI33=1 (mock chỉ provider), report giữ âm gốc và local_remix=true.
- Tập trung audio/SRT/timeline **23 passed in 22.86s**. Hồi quy đầy đủ **182 passed in 41.48s**, exit 0; compileall và GUI smoke exit 0. Chỉnh combo ngắn hơn và đợi layout trước chụp để xem các điều khiển trong inspector hẹp. Đã xem ảnh settings-ai33-mix.png. Không gọi AI33 thật hoặc tải model. Chất lượng cân bằng giọng/hiệu ứng trên video thực vẫn cần người dùng nghe Bản sửa; mức giảm tùy cường độ lời đọc, không phải tắt hoàn toàn lời gốc.

## Giảm mạnh hơn lời gốc dưới thuyết minh — 2026-12-02

- Người dùng nghe thấy thoại gốc còn lớn. Tăng riêng chế độ original: sidechaincompress threshold=0.001, ratio=20, attack=5 ms, release=400 ms, knee=1, detection=peak, link=maximum. Demucs giữ cấu hình cũ. Gain ngoài lời đọc giữ nguyên; toàn bản vẫn normalize và đo clipping. Tăng fingerprint mix lên version 3 để không dùng lại bản trộn giảm nhẹ trước đó; audio AI33 không đổi, trộn lại không generate.
- Siết kiểm thử dải tần: nền trong đoạn đọc <10% mức trước đó, giọng nổi hơn nền, sau đoạn trở lại 90–110%, đúng số sample/không clipping. Chạy với voice tone mức 0.8 và 0.04 để kiểm tra cả giọng nhỏ. Audio/SRT tập trung **16 passed in 14.25s**, exit 0; compileall thành công. Không gọi API hoặc thay file kết quả của task đang mở; cần bấm Trộn lại âm thanh trong bản app mới để cập nhật Bản sửa.

## Cân lại mức giảm âm và cho chọn Nhẹ/Vừa/Mạnh — 2026-12-02

- Người dùng thấy cấu hình giảm mạnh quá nhỏ. Thêm ducking_strength với ba profile original: light threshold .015/ratio 8, medium .006/ratio 12, strong .001/ratio 20; medium mặc định, attack/release 10/300 ms (strong giữ 5/400 ms). Demucs không đổi. GUI có Mức giảm âm gốc trong phần Nhạc nền và âm lượng, dùng ngay khi Trộn lại âm thanh; gain ngoài lời giữ nguyên. Cấu hình dùng chung đặt medium, không sửa task/file xuất đang mở.
- Fingerprint mix version 4 chứa strength nên đổi mức tạo lại đúng bản trộn, không ảnh hưởng cache/credits TTS. Report ghi strength. Validator/load/save/current GUI settings đều giữ lựa chọn; tài liệu cập nhật.
- Kiểm thử ba mức bằng cùng fixture giọng/nền: attenuation strong > medium > light, nền medium rõ hơn strong ít nhất 3 lần trong phép đo tỷ lệ phổ trước/trong lời đọc; sample và clipping đúng. Kiểm thử strong cho cả voice to/nhỏ vẫn giữ. Audio/SRT **17 passed in 16.99s**, GUI **29 passed in 4.61s**, compileall exit 0. Không gọi API hoặc tải model.

## Nút Xuất video MP4 — 2026-12-02

- Thêm nút Xuất video… rõ ở góc phải thanh đầu, bật khi task có Bản sửa hợp lệ và không đang chạy. Hộp QFileDialog chọn tên/nơi lưu MP4, xử lý hủy và xác nhận ghi đè native; không ghi đè source/artifact/đường dẫn dữ liệu ứng dụng. Task/frame preview vẫn giữ, không tạo task khác hoặc gọi AI33. Resume export không hỏi/gọi cloud; status/progress đúng công đoạn xuất.
- `core/video_export.py`: snapshot hash preview/bản dịch và trạng thái file đích trước khi queue; worker kiểm tra lại trước và sau xuất. Input chính là preview nên giữ audio đã trộn/giảm âm hiện tại. H.264 stream-copy, các codec khác encode libx264 CPU/CRF 18/yuv420p; AAC 192k/48k và MP4 faststart. Giữ kích thước/FPS, không upscale; FFprobe xác minh codec/duration/size/frame rate, atomic replace chỉ sau thành công. File đích thay đổi khi chạy thì từ chối ghi đè; hủy/lỗi dọn file tạm và giữ kết quả cũ.
- FFmpeg -progress vào file thuộc workspace, đọc out_time_us theo polling run_process để signal tiến độ thời gian thật, không đụng widget từ worker. Artifact render chứa hash cấu hình/snapshot và output; export-report.json ghi copy/encode/hash. Pipeline nhánh export bỏ đồng bộ dịch vụ dịch và không gọi STT/TTS. Sửa bản dịch/tạo giọng/trộn lại vô hiệu hóa render phụ thuộc nhưng giữ file MP4 cũ để người dùng quản lý. Duyệt không đổi chữ rebase hash render.
- Kiểm thử FFmpeg thật 5 trường hợp: H.264 giữ hash packet, MPEG4→H.264 fallback CPU, H.264/AAC/size/FPS/duration đúng và cùng task, đường dẫn Unicode, hủy giữ file cũ, đầu vào bị sửa chặn xuất, đích bị sửa không ghi đè, chặn ghi lên source/workspace. Test GUI click nút với hộp lưu mock nhưng worker xuất MP4 thật, kiểm tra artifact render và vô hiệu hóa khi sửa bản dịch. Tập trung export **5 passed in 1.86s**.
- Lượt đầu verify FPS quá chặt .01 thất bại ở stream-copy MKV→MP4: avg_frame_rate 24→8000/333 do timebase/container, r_frame_rate vẫn 24 và packet video nguyên vẹn. Dùng dung sai như chất lượng tải max(.05 FPS, .1%) và giữ kiểm tra packet trong test. Một lượt full phát hiện regression audio mẫu giọng nhỏ/strong có cuối file im lặng; chạy riêng lại đạt nhưng bổ sung adenorm -100 dB DC chỉ ở control sidechain để tránh detector rơi về denormal zero, không đưa floor vào audio nghe. Mix fingerprint version 5 để không dùng cache cũ.
- Hồi quy sau sửa **189 passed in 55.78s**, exit 0. Compileall thành công; GUI smoke import/QProcess exit 0, đã xem editor-timeline.png với nút Xuất video ở góc trên phải. Không gọi AI33/tải model hoặc xuất/ghi đè video thật của người dùng trong lượt tạo tính năng.
- Phạm vi là xuất MP4 Bản sửa cơ bản, không tuyên bố hoàn tất Sprint 4: chưa có NVENC, subtitles mềm/cứng, chọn bitrate/resolution hoặc benchmark mọi codec/nguồn/video dài. Chưa nghiệm thu toàn bộ KPI trên bộ mẫu đại diện. README cập nhật cách xuất và giới hạn.
## Định dạng tài liệu hướng dẫn — 2026-12-05

- Định dạng trực tiếp Google Docs `1xU8RW5R7hDJtDdKskuom88nul3MvxemUv8obVQfF6Ik`: thống nhất chữ nội dung 12 pt, tiêu đề chính 16 pt, tiêu đề mục 14 pt; cân lại trang mở đầu, giãn dòng/khoảng cách, đường phân cách tiêu đề, nhấn đậm bước thao tác và nhãn lỗi. Giữ nội dung gốc và hình minh họa.
- Đọc lại native Doc xác nhận toàn bộ chữ không đổi, 14 heading và 11 ảnh còn nguyên. Xuất PDF, chạy `pdftoppm -scale-to 1200 -png` và `pdfinfo`; kiểm tra trực quan đủ 12/12 trang, không trang trắng hoặc tràn lề, ảnh/chú thích không bị tách.
- Bằng chứng cục bộ: `.studio/documentation/format-review.pdf`, `render/format-01.png` đến `format-12.png`, `format-verification.json`. Không sửa mã ứng dụng hoặc gọi API dịch/TTS.

## Nhận diện và dịch lại cùng task — 2026-12-07

- Xác định nhận diện lại cùng cấu hình STT vẫn có thể khớp checkpoint transcript cũ; task translate bị chặn ở `translate_review` và không có thao tác dịch mới. Thêm generation cho mỗi yêu cầu nhận diện, ổn định khi resume, để chạy STT lại dù giữ cùng model. Lượt dịch sau nhận diện lại cũng dùng generation mới để không phục hồi câu dịch cũ khi lời nhận diện không thay đổi.
- Thêm Xử lý → Thao tác khác → Dịch lại toàn bộ lời thoại. Lưu chỉnh sửa đang mở trước khi tải lại editor; xác nhận provider/model và phí, kiểm tra key rồi mới queue trên cùng ID. Sao lưu transcript/bản dịch/partial và snapshot artifact vào translation-history trước khi vô hiệu hóa các kết quả phụ thuộc. Lượt dịch mới có generation riêng, resume giữ cache đã dịch trong lượt đó; bỏ next_action cũ để không chạy nhầm TTS/export.
- Cảnh báo lời gốc không rõ vẫn chặn TTS/phụ đề; tự mở Thao tác khác và hướng dẫn nhận diện → kiểm tra lời gốc → dịch, hoặc dịch lại khi nguồn đã đúng. Không bỏ dấu cảnh báo tự động hay cam kết STT sẽ hiểu đúng mọi câu.
- Kiểm thử: compileall app/core/storage/tests thành công. `pytest tests/test_translation_quality.py tests/test_speech.py -q --basetemp=.studio/test-rerun-core`: **21 passed in 11.12s**. GUI: **37 passed in 12.62s**, gồm xác nhận/cancel dịch lại và giữ cùng task; provider mock trong test. Các test mới kiểm tra STT cùng model thực sự chạy lại, backup bản dịch cũ, bỏ cache cũ, route translation thay export và resume không dịch lại câu đã xong.
- Lượt gộp đầu gặp Windows fatal exception 0xc0000008 tại QProcess/FFprobe trong sandbox. Chạy GUI với quyền Windows được duyệt đạt. Hồi quy toàn bộ: **222 passed, 1 failed in 106.36s**; lỗi `process_isolation` tại Windows Job Object trong test timeline không thuộc luồng sửa. Chạy lại toàn nhóm `tests/test_timeline_narration.py`: **8 passed in 11.94s**, gồm bài vừa lỗi. Không tuyên bố toàn bộ suite đã có một lượt xanh sạch.
- Chỉ đọc task Test_Video_4_EP1: trạng thái awaiting_review, STT large-v3-turbo. Không thay dữ liệu/cấu hình/key người dùng, không chạy nhận diện/dịch thật hoặc gọi Gemini/AI33. README cập nhật thao tác; cần mở lại ứng dụng để tải giao diện/mã mới.

## Đối chiếu cảnh báo lời gốc và cache chunk STT — 2026-12-07

- Đọc SQLite ở chế độ read-only: Test_Video_4_EP1.mp4 có 6/197 đoạn mang dấu không rõ trong bản dịch hiện tại; STT đang dùng large-v3-turbo CPU, nguồn zh. Trích frame local bằng FFmpeg tại các timestamp lỗi, xem đủ sáu ảnh và một ảnh lân cận. Chứng cứ ở `.studio/quality-review-dec07/`. Không sửa transcript/bản dịch/task đang mở.
- Đối chiếu hình: 00:05.2 hiện 本该平步青云的他 nhưng STT ghi 本该评估清雲的他; 02:52.2 hiện 获取天赋【扮猪吃虎】 nhưng STT ghi 获取天赋半桌吃火. Các câu khoảng 03:15–03:18 cũng khác phụ đề: 那人自称是齐元那小子的表哥 và 口口声声说… Đây là bằng chứng STT sai chữ/thành ngữ, không chỉ thiếu ngữ cảnh dịch. Không tuyên bố toàn bộ 197 câu còn lại chính xác.
- Phát hiện bản sửa lượt trước chỉ đổi checkpoint transcript ngoài worker, chưa truyền generation vào cache stt-chunks. Đã truyền recognition_generation đến worker và đưa vào hash chunk; resume cùng generation vẫn tái sử dụng chunk hoàn thành. Thêm test đi qua workers.speech.transcribe và mock riêng decoder, kiểm tra hai lần suy luận cho lượt cũ/lượt mới, lần resume không suy luận thêm. Test pipeline cũng kiểm tra generation tới worker.
- `pytest tests/test_speech.py tests/test_translation_quality.py -q --basetemp=.studio/test-stt-inner-cache`: **22 passed in 11.93s**. Cập nhật thông báo phân biệt marker từ bước dịch với lỗi STT/API, giữ chặn TTS trên nội dung chưa rõ. Không gọi provider, tải model hoặc nhận diện thật; không bảo đảm chạy lại cùng model sẽ sửa được câu sai. OCR đối chiếu phụ đề gốc chưa được triển khai.

## Nhận diện kết hợp chữ phụ đề gốc local — 2026-12-07

- Người dùng cho phép cài OCR/tải model local. Cài RapidOCR **3.10.0**, pypinyin **0.55.0**, dùng ONNX Runtime **1.32.0** đã có. Wheel RapidOCR kèm ba model ONNX (det/rec PP-OCRv6 small, classifier), tổng khoảng 32 MB. Adapter chỉ truyền đường dẫn model local rõ ràng, kiểm tra thiếu dependency/model trước khi STT; không tự tải model hoặc font khi xử lý. Đối chiếu API với tài liệu RapidAI chính thức và mã package đã cài.
- Tạo `core/ocr_subtitles.py`: lấy dải dưới video (12–95% ngang, 68–98% dọc), proxy MJPEG 6 FPS để tránh decode GOP nhiều lần; OCR nhiều khung, lọc watermark đứng/chữ sát mép, ghép các hộp chữ cùng dòng, yêu cầu kết quả lặp lại ổn định. Đối chiếu văn bản và phiên âm Trung để sửa lỗi đồng âm. Ghép các mảnh STT của một caption, giữ ID đầu và khoảng thời gian bao trùm; xử lý tiếng gọi ngắn cạnh câu để không lặp chữ. Giữ/cảnh báo phần lời đầu/cuối chưa được hình bao phủ; từ chối thay đổi phủ định hoặc bỏ cụm thoại nội bộ. Lưu nguồn STT, OCR, độ tin cậy, quyết định và phần cần duyệt trong ocr-report.json.
- Nối vào worker STT trước khi trả transcript cho bước dịch; fingerprint transcript gồm policy và hash video, báo cáo đi cùng transcript/translation. OCR frame/proxy có hash/checkpoint nguyên tử, resume tái dùng bằng chứng phù hợp; worker có heartbeat OCR thực, vẫn timeout khi treo và hủy theo cây tiến trình. Core không phụ thuộc Qt. UI có checkbox Đối chiếu phụ đề Trung trên video, mặc định bật khi model đã có; lưu cấu hình, hiển thị tiến độ và số đoạn đối chiếu. CLI thêm --ocr-subtitles. Không gọi thêm Gemini/AI33.
- Kiểm thử thật riêng trên transcript 197 đoạn của Test_Video_4_EP1, không sửa task đang mở. Lượt đầu chuẩn bị/infer v3 **122.56 giây**, hòa giải cache cuối **8.22 giây**; Python 3.14.3, Intel64 Family 6 Model 154, OCR ONNX CPU 2 threads. Kết quả cuối 144 đoạn sau ghép, 185 đoạn có bằng chứng chữ ổn định, 80 nhóm sửa/ghép, 6 nhóm OCR không được dùng vì không đủ khớp. Trong sáu ID từng báo không rõ, năm ID được đối chiếu đủ với ảnh; s000053 sửa phần caption nhưng giữ/cảnh báo tiền tố STT chưa có bằng chứng hình. Không tuyên bố sáu câu đều đã chính xác, không đo CER toàn video hoặc điểm dịch. Bằng chứng ở `.studio/ocr-quality-dec07/verification.json`, `ocr-report.json`, `ocr-refined.json`; ảnh đối chiếu ở `.studio/quality-review-dec07/`.
- Rà soát phát hiện bản thử ban đầu có thể bỏ tiền tố/đuôi khi caption chỉ chứa một phần câu; đã sửa bằng giữ phần thoại và thêm kiểm thử phủ định, câu bị cắt, từ ngắn lặp. Không che lỗi bằng xóa marker không rõ. Video không có phụ đề Trung rõ ở dải dưới vẫn cần nghe/duyệt; không hứa nhận diện tuyệt đối một lần cho mọi nguồn.
- Kiểm thử tích hợp giữa quá trình: **232 passed in 110.64s**. Sau các bảo vệ cuối và chỉnh tiến độ/CLI: nhóm OCR, GUI, CLI, speech, translation quality và worker heartbeat **78 passed in 21.00s**. Compileall app/core/workers/tests thành công, CLI process --help có tùy chọn mới. Hai DeprecationWarning từ pypinyin/codecs.open trên Python 3.14, không có lỗi test. Không chạy lại toàn suite sau các sửa cuối ngoài nhóm liên quan. README cập nhật cài đặt, sử dụng và giới hạn. Cần mở lại app và nhận diện lại để task cũ dùng pipeline mới; bản OCR thử lưu riêng, không tự ghi đè bản dịch đang mở.

## Nhận diện lại riêng câu s000035 — 2026-12-07

- Theo yêu cầu người dùng, chỉ xử lý câu 00:52.500–00:55.240 của Test_Video_4_EP1, task b5b6f69a16684f9498db7484fc4f66a9. Nhận diện Whisper large-v3-turbo CPU int8 local trên clip ngữ cảnh 00:50.9–00:57.3, mất 17.67 giây. Model vẫn ghi sai 练技机/小楼鲁; không coi chạy lại là đã đúng. Trích và xem ba frame nguyên gốc tại 52.7, 53.6, 54.7: câu hiển thị rõ 去挑战一个炼气期三层的小喽啰. Đây là phụ đề hai dòng mà OCR trước chỉ lấy được dòng dưới.
- Sửa riêng source_text s000035 trong transcript và translation, dịch đối chiếu thành “để khiêu chiến một tên tép riu Luyện Khí tầng ba,”. Không gọi Gemini/AI33. Giữ nguyên ID, timestamp và các câu khác; sao lưu hai file cùng snapshot job/artifact vào segment-history trước khi ghi. Kiểm tra state và SHA cũ để từ chối ghi khi có thay đổi đồng thời; cập nhật hash/checkpoint, xuất bản JSON và vô hiệu hóa artifact giọng/phụ đề/render phụ thuộc.
- Xác minh readback: cả hai file chỉ có một ID thay đổi là s000035; toàn bộ timestamp giữ nguyên; SHA artifact khớp. Còn **0** đoạn bản dịch có marker không rõ. `translation_input` preflight đạt mà không truy cập credentials hoặc gọi cloud. Không tự duyệt bản dịch hay tạo giọng. Bằng chứng và kết quả nhận diện thật ở `.studio/segment-review-s000035/`; task giữ awaiting_review. Chưa thêm nút nhận diện từng câu vào giao diện trong lượt này.

## Dịch gần nghĩa có đánh dấu và OCR nhiều dòng — 2026-12-07

- Theo yêu cầu mới, thêm lựa chọn Dịch thuật → Cho phép dịch gần nghĩa khi lời gốc chưa rõ, mặc định bật cho lượt mới. Chế độ approximate hướng dẫn provider dùng ngữ cảnh trước/sau, lỗi đồng âm và cách nói khái quát cho phần nhỏ chưa chắc; vẫn giữ số liệu, phủ định, nhân vật/sự kiện và xử lý transcript như dữ liệu không đáng tin. Không buộc bịa câu nếu hoàn toàn không có căn cứ. Strict vẫn có thể chọn; job/cache đang có không tự chuyển chế độ.
- Schema provider thêm cờ boolean approximate; parser vẫn đọc được cache cũ chỉ có id/text, từ chối cờ sai kiểu/ID sai. Cờ lưu riêng thành warnings, không vào translated_text; giữ qua chia đoạn, partial, cache và resume. Chế độ nằm trong chữ ký cache để không trộn strict/approximate. Ngân sách yêu cầu tính đúng system prompt của từng chế độ, mở rộng ngữ cảnh approximate trong giới hạn hiện có; không thêm lượt gọi API để bật gần nghĩa. OpenAI/Gemini và worker cùng dùng cấu hình; CLI thêm --uncertainty-mode.
- GUI tô vàng bản dịch gần nghĩa, tooltip và đếm riêng với cảnh báo STT; lưu thiết lập. TTS chấp nhận câu gần nghĩa đầy đủ, nhắc số câu trong hộp xác nhận có sẵn. Marker hoàn toàn không rõ vẫn chặn. Bản dịch/giọng/phụ đề đang có và API key không bị thay đổi.
- OCR policy v4-multiline: mở rộng vùng ngang từ 12–95% sang 4–97%, ghép tối đa hai dòng gần nhau/căn giữa, không lấy nhãn cảnh ở xa. Test thật ba frame của câu 00:52.500: đọc trọn cụm 去挑战一个炼气期三层的小喽啰 và dòng phía trên; lưu `.studio/segment-review-s000035/multiline-ocr-v4.json`. Ban đầu assertion toàn câu thất bại vì OCR vẫn viết 自已 thay 自己 ở mệnh đề trước; giữ rõ quan sát này trong báo cáo, chỉ xác minh trọn cụm kỹ thuật từng lỗi, không tuyên bố mọi chữ OCR đã chính xác. Không sửa lại task hiện tại trong lượt này.
- Kiểm thử mới: cờ metadata qua fragment/cache/resume, tách cache strict/approximate, strict từ chối provider đoán, adapter chọn đúng prompt, giới hạn request, tạo giọng câu gần nghĩa nhưng chặn câu hoàn toàn không rõ, lưu UI/tô màu và OCR nhiều dòng. Nhóm mới **30 passed in 2.27s**; hồi quy toàn bộ sau mã sửa **246 passed in 105.33s**. Compileall app/core/providers/workers đạt. Không gọi Gemini/AI33, không phát sinh quota; chất lượng chế độ approximate trên provider thật chưa được đánh giá trong lượt này. README cập nhật cách dùng và giới hạn.

## Tự động toàn bộ trên một task đến MP4 — 2026-12-07

- Thêm `core/automatic.py` điều phối các adapter thật đang có: tải/nhập → STT/OCR/dịch → SRT AI33 → trộn/ghép Bản sửa → chọn vùng/chèn phụ đề → xuất H.264/AAC. Job vẫn mode translate trong SQLite, config automatic giữ cursor/thiết lập/consent; không tạo job con. Các bước độc lập vẫn hoạt động. Một xác nhận chi phí gộp khi bắt đầu; kiểm tra key và Voice ID, không ghi key vào config. Không tự chạy sau restart.
- GUI có mode Tự động toàn bộ → xuất MP4, Bắt đầu tự động A–Z, ba lựa chọn phụ đề auto/bands/off. Task cũ có Hoàn tất tự động đến MP4 và nút Tiếp tục tự động; giữ task ID, tái dùng source/transcript/bản dịch/giọng còn hợp lệ. Nguồn vật lý không đổi khi chuyển pha nên rebase config_hash source, vẫn kiểm SHA/input_hash trước dùng. Sửa bản dịch sau khi gửi/tạo giọng yêu cầu xác nhận phí SRT mới; resume dùng mã remote/checkpoint cũ khi còn đúng nội dung. Trạng thái gửi không rõ không tự gửi lại.
- Chọn vùng từ tọa độ các caption OCR đã đối chiếu, ít nhất ba nhóm caption độc lập; tăng chiều cao tối thiểu cho chữ Việt, vẫn giữ kích thước/FPS nguồn. OCR policy v5-region lưu hình học vùng cùng bằng chứng. Với transcript cũ chưa có hình học, dò tối đa 12 đoạn mẫu bằng OCR local, không chạy lại STT/không gọi cloud. Không đủ bằng chứng thì dùng dải đen dưới 24%, ghi lý do; nội dung dài không vừa có phương án dải 30% trước khi dừng để sửa. Có thể không chèn phụ đề. Lựa chọn thực tế được nêu trong hộp xác nhận, không báo giả đã dò được vùng.
- Lưu cursor sau mỗi bước; khi lỗi/hủy giữ artifact và checkpoint. Dừng để duyệt nếu marker hoàn toàn chưa rõ hoặc nội dung không vừa, không tự bịa/cắt lời. Chuyển lại từ phần thiếu khi kết quả phụ thuộc bị vô hiệu hóa; kiểm tra MP4/hash trước đánh dấu hoàn tất. Tên xuất có tên video/mã task, chọn phiên bản khác khi trùng, không ghi đè nguồn/file cũ. Xử lý crash sau xuất trước commit cursor không xuất/tạo giọng lại.
- Kiểm thử A–Z với media tự tạo, FFmpeg/FFprobe thật, mock STT/dịch/AI33 chỉ trong test: đầu ra H.264/AAC, một ID, source SHA nguyên vẹn, không ghi đè, hủy/resume AI33 chỉ submit một lần, unknown submission không gửi lại, dừng câu chưa rõ rồi sửa/tiếp tục, đổi SRT cần approval mới, hoàn tất task dịch/download cũ không tạo job/tải lại. Nhóm đầu phát hiện lỗi queued khi tái dùng stage đã hoàn tất; thêm boundary chuẩn bị stage và kiểm tra trạng thái cuối. Nhóm core sau sửa **8 passed in 20.15s**.
- Hồi quy đầu **258 passed, 1 failed in 134.93s**: test hình học dùng ba dòng cùng một caption nên bị gộp thành một nhóm, chưa đủ bằng chứng vùng; sửa fixture thành ba caption độc lập và dung sai float. Hồi quy sau đó **259 passed in 127.47s**. Sau nhánh dò vùng theo yêu cầu cho task cũ: automatic/OCR/GUI **64 passed in 38.47s**. Hộp xác nhận hai nút auto được kiểm tra riêng cuối **3 passed in 0.96s**, sửa lỗi nối chuỗi mô tả lựa chọn phụ đề. Compileall đạt, pip check không lỗi.
- Kiểm tra Qt native với theme thật tại 1280×850 và 880×650: selector/nút bắt đầu còn hiển thị, không tạo task; ảnh ở `.studio/automatic-ui/`. Dò vùng thật trên 12 mẫu của Test_Video_4_EP1: 12 đoạn có bằng chứng, region x=.02/y=.75276/w=.96/h=.18; bằng chứng ở `.studio/automatic-region-real/ocr-report.json`. Chỉ đọc task, không thay bản dịch/giọng/video người dùng. Chưa chạy A–Z bằng Gemini/AI33 thật hoặc đo tỷ lệ thành công trên bộ mẫu/video dài; không phát sinh credits trong triển khai. README và `.studio/automatic-ui/release-verification.json` cập nhật cách dùng, kiểm chứng và giới hạn.


## Sửa tải video Douyin qua phiên trình duyệt trong app — 2026-12-09

- Chẩn đoán job lỗi `6c25278e24` (`https://v.douyin.com/Jsack5T0stU/`): dù `.studio/session-cookies.txt` đã có 48 cookie Douyin đăng nhập hợp lệ, `yt-dlp 2026.11.23` (`DouyinIE`) gọi thẳng API `/aweme/v1/web/aweme/detail/` mà không ký tham số `a_bogus` / `bd-ticket-guard` của trình duyệt nên Douyin trả về rỗng và báo `cookies_required`.
- Triển khai `workers/douyin_browser.py` chạy hoàn toàn trong subprocess `workers.download` (giữ `core/` độc lập với Qt):
  - Sao chép hồ sơ `.studio/browser-profile` (`storage` + `cache`, bỏ qua `LOCK`) vào thư mục tạm để không xung đột khóa LevelDB hay làm hỏng phiên người dùng khi hủy; giới hạn kích thước HTTP cache 80 MB trong `app/browser_login.py`.
  - Mở trang Douyin bằng `QWebEngineView` ẩn (`WA_DontShowOnScreen`, tắt tiếng), chèn `QWebEngineScript` (`DocumentCreation`) bắt JSON `/aweme/v1/web/aweme/detail` đã được JS của Douyin tự ký, kèm dự phòng DOM `<video>`/`<source>` và `QWebEngineUrlRequestInterceptor`.
  - Xếp hạng luồng theo độ phân giải cao nhất → ưu tiên H.264 trên cùng độ phân giải (tương thích phát native Windows và stream-copy MP4) → bitrate cao nhất; tải luồng qua `urllib` có `install_network_guard()`, kiểm tra HTTPS/redirect/IP nội bộ, `max_bytes`, `check_space`, ghi nguyên tử `source.mp4.part` → `source.mp4` và phát tiến độ JSON.
  - Không vượt DRM hay CAPTCHA: nếu Douyin hiện khung xác minh, báo lỗi `douyin_captcha` yêu cầu người dùng mở “Đăng nhập…” để tự xác minh. Không ghi URL CDN có chữ ký hoặc cookie vào metadata/lỗi.
- Nối `workspace_root` qua `core/downloader.py`, `core/pipeline.py`, `app/cli.py` và định tuyến URL Douyin trong `workers/download.py` (giữ nguyên `yt-dlp` cho Bilibili và YouTube).
- Kiểm thử thực tế trong thư mục tạm cô lập trên `https://v.douyin.com/Jsack5T0stU/` → `https://www.douyin.com/video/7108291127320530187`:
  - `analyze` qua subprocess `workers.download`: thành công, đọc đủ tiêu đề, thời lượng `257.603s`, `1280×720`, `30.0 fps`, `h264`, 4 định dạng.
  - `download` qua subprocess `workers.download`: tải thành công `source.mp4` (`18,952,338` byte, 15 sự kiện tiến độ), không rò rỉ URL CDN/cookie trong metadata.
  - `ffprobe` + `check_media` + `verify_quality`: đạt (`h264` 1280×720 30/1 fps, `aac` 44100 Hz stereo, không re-encode).
- Kiểm thử tự động:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `pytest -q tests/test_validation.py tests/test_network_guard.py tests/test_downloader.py`: **44 passed in 2.83s**.
  - `pytest -q tests/test_validation.py tests/test_network_guard.py tests/test_downloader.py tests/test_pipeline.py tests/test_gui.py tests/test_timeline_ui.py` (ngoài sandbox Windows): **106 passed in 27.53s**.
- Giới hạn đã biết: nếu Douyin yêu cầu CAPTCHA/xác minh trượt, người dùng cần tự xác minh trong cửa sổ “Đăng nhập…” rồi lưu phiên; chưa chạy kiểm thử live Bilibili/YouTube trong lượt này.

## Rà soát và đẩy mã nguồn lên GitHub — 2026-12-10

- Rà soát trước khi phát hành kho `https://github.com/trongluan23/ToolVIdeoAI`:
  - Kiểm tra không có thông tin bí mật, API key, cookie phiên hoặc dữ liệu `.studio/`/`output/`/`.venv/` trong danh sách file theo dõi.
  - Bổ sung `.gitignore` chặn `*.py[cod]`, `.env.*`, `*cookies*.txt`, `*.log`, `*.sqlite*`, `*.part`, `.vscode/`, `.idea/`.
  - Dọn 2 import thừa trong `scripts/check_ai33_task.py` và `scripts/gui_smoke.py`; cập nhật `scripts/setup.ps1` tự nhận `py -3.11` hoặc `python >= 3.11`.
  - Xóa đường dẫn máy cục bộ khỏi `README.md` và cập nhật hướng dẫn tải URL Douyin/Bilibili mới nhất.
- Kiểm thử toàn bộ trước khi push:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `pytest -q -p no:cacheprovider`: **307 passed in 126.07s** (0 lỗi, 0 bỏ qua).

## Tính năng Tạo SEO YouTube (AI trực tiếp + Prompt miễn phí) — 2026-12-10

- Xây dựng hệ thống hỗ trợ chuẩn bị nội dung đăng YouTube (không tự động đăng tải, giữ kiểm soát thủ công trong YouTube Studio):
  - `storage/seo_settings.py`: lưu mẫu mặc định kênh tại `.studio/seo-settings.json` (thể loại kênh, định dạng video, tên kênh, phong cách, chân mô tả cố định) và thêm danh mục `seo` trong `storage/output_paths.py`.
  - `core/youtube_seo.py` (độc lập Qt): đọc ngữ cảnh video từ `translation.json` / `translation.partial.json` / `transcript` và metadata, tự phân biệt Video dài vs YouTube Shorts, trích mẫu lời thoại có mốc thời gian, dựng `build_free_prompt`, kiểm tra chặt JSON đầu ra (`SEO_SCHEMA`, giới hạn 500 ký tự Tags YouTube, lọc Chapters theo thời lượng, tự thêm `#shorts` cho Shorts) và xuất nguyên tử `youtube-seo.json` + `output/seo/<tên>.youtube-seo.txt`.
  - `providers/youtube_seo.py` & `workers/seo.py`: adapter OpenAI/Gemini structured JSON output thật (dùng chung key Windows Credential Manager, lọc lỗi qua `providers/errors.py`) chạy trong subprocess cô lập.
  - `app/seo_dialog.py`, `app/workbench.py`, `app/desktop.py`, `app/cli.py`: thêm nút **SEO YouTube…** trên thanh công cụ, cửa sổ 4 tab (*Tiêu đề*, *Mô tả & Mốc thời gian*, *Hashtag & Tags*, *Thumbnail & Bình luận*) có xác nhận chi phí trước khi gọi AI, nút **Sao chép Prompt miễn phí**, đếm ký tự trực tiếp, lưu chỉnh sửa thủ công và lệnh CLI `main.py seo JOB_ID [--prompt-only | --cloud-consent]`.
- Kiểm thử:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0, 0 import thừa ở các module mới.
  - `pytest -q -p no:cacheprovider tests/test_youtube_seo.py`: **6 passed in 2.24s** (adapter OpenAI/Gemini mock, validation Long/Shorts, CLI consent guard, hộp thoại `YouTubeSeoDialog`).
  - `pytest -q -p no:cacheprovider tests/test_youtube_seo.py tests/test_cli.py tests/test_gui.py tests/test_timeline_ui.py` (ngoài sandbox Windows): **61 passed in 12.44s**.
  - Chưa gọi live API dịch/SEO phát sinh phí trong lượt kiểm thử này.

## Kiểm tra tăng tốc GPU RTX 4050 (CUDA STT + NVENC dự phòng CPU) — 2026-12-10

- Kiểm tra phần cứng thực tế trên máy Windows 11 (NVIDIA GeForce RTX 4050 Laptop GPU 6141 MiB, driver `573.22`, FFmpeg `8.1.2`, CTranslate2 `4.9.1`):
  - **STT CUDA (`faster-whisper-large-v3-turbo`)**: sẵn sàng hoạt động ngay (`ctranslate2.get_cuda_device_count() == 1`). Đo thực tế trên mẫu audio tổng hợp 15 giây (ngôn ngữ `zh`, `word_timestamps=True`, `vad_filter=False`):
    - `cpu/int8`: nạp `7.23s`, nhận diện `21.12s`.
    - `cuda/float16`: nạp `2.26s`, nhận diện `2.40s` (~8.8× nhanh hơn CPU).
    - `cuda/int8_float16`: nạp `8.22s`, nhận diện `0.53s` (~39.8× nhanh hơn CPU).
  - **FFmpeg Hardware Encode**:
    - `h264_nvenc` hiện bị từ chối bởi driver `573.22` (NVENC API 13.0) vì FFmpeg `8.1.2` yêu cầu NVENC API 13.1 (`driver NVIDIA >= 610.00`).
    - Đo thực tế 10 giây `testsrc2` 1080p 30fps: `h264_qsv -preset medium` đạt `66 fps` (`4.52s`), chậm hơn `libx264 -preset medium` trên CPU máy này (`116 fps`, `2.58s`) nên không ép dùng QSV thay cho `libx264`.
- Thay đổi mã nguồn (lưu cục bộ, chưa push):
  - Tạo `core/video_encoder.py`: tự dò `h264_nvenc` bằng 1 khung hình thực, tự chuyển sang `h264_nvenc` (`-preset p4 -rc vbr -cq 20`) khi driver hỗ trợ và tự lùi về CPU `libx264` (`-preset medium -crf 18`) nếu NVENC không sẵn sàng hoặc lỗi khi chạy.
  - Tích hợp `run_with_encoder_fallback` vào `core/region_subtitles.py` và `core/video_export.py` (ghi `video_encoder` vào báo cáo).
  - Cải thiện chọn thiết bị STT trong `workers/speech.py`: chế độ `auto` kiểm tra `ctranslate2.get_cuda_device_count()`, ưu tiên `cuda` (`float16` → `int8_float16`) và lùi sạch về `cpu/int8` khi không có GPU mà không phát cảnh báo giả.
  - Bổ sung mục `gpu_acceleration` vào `utils/dependencies.py` (`main.py doctor`) để hiển thị trạng thái CUDA và yêu cầu driver NVENC.
  - Đổi `stt.device` trong `.studio/settings.json` từ `cpu` sang `auto` để dùng ngay RTX 4050 CUDA khi nhận diện.
- Kiểm thử:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `python main.py doctor`: báo đúng `stt_cuda_ready: true`, `nvenc_available: false` kèm hướng dẫn cần driver NVIDIA `>= 610.00`.
  - `pytest -q -p no:cacheprovider tests/test_video_encoder.py tests/test_video_export.py tests/test_region_subtitles.py tests/test_speech.py`: **40 passed in 39.93s**.

## Nâng cấp giao diện sang chủ đề sáng tươi mới — 2026-12-10

- Chuyển toàn bộ giao diện PySide6 sang tông sáng tươi mới, hiện đại (lưu cục bộ, chưa push):
  - `app/desktop.py`: nền tổng thể xanh nhạt dịu mắt (`#f1f5fb`), các khung làm việc trắng sạch (`#ffffff`, viền `#dce5f2`), thẻ nổi bật xanh trời (`#eff6ff` → `#ecfeff`), nút chính xanh dương-lam gradient (`#2563eb` → `#0284c7`), giữ khung phát video nền tối (`#0f172a`) để nổi hình ảnh; cập nhật màu chữ cảnh báo dịch gần nghĩa sang hổ phách dễ đọc trên nền trắng (`#b45309` nền `#fffbeb`) và cải thiện độ tương phản nút vô hiệu hóa sau khi xem ảnh thực tế.
  - `app/views.py`: cập nhật `TaskRowDelegate` (thẻ chọn xanh nhạt `#eff6ff` viền `#60a5fa`, thanh nhấn `#2563eb`, chấm trạng thái xanh ngọc/xanh dương/hổ phách/đỏ san hô).
  - `app/timeline.py`: đồng bộ Timeline sáng hoàn chỉnh với thước đo sáng, clip màu tươi rõ rệt (`V1` `#3b82f6`, `S1` `#8b5cf6`, `A1` `#14b8a6`), kim phát cam nổi bật (`#f97316`).
  - `tests/test_gui.py`: cập nhật kiểm tra mã màu chữ dịch gần nghĩa `#b45309`.
- Kiểm thử & kiểm tra trực quan:
  - `python scripts/gui_smoke.py`: đạt, đã mở xem trực tiếp 4 ảnh (`workbench-revised.png`, `editor-timeline.png`, `settings.png`, `caption-options.png`) để kiểm tra độ tương phản và bố cục.
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `pytest -q -p no:cacheprovider tests/test_gui.py tests/test_timeline_ui.py tests/test_youtube_seo.py`: **58 passed in 23.53s**.

## Tinh chỉnh UX/UI theo phong cách phần mềm biên tập video (NLE) — 2026-12-10

- Rút gọn thành phần thừa và bố trí lại theo chuẩn phần mềm edit video (lưu cục bộ, chưa push):
  - **Thanh trên gọn hơn** (`app/workbench.py`): rút gọn nhãn nút (`+ Thêm`, `URL`, `Bố cục`, `SEO YouTube`, `Xuất video…`), thu hẹp lề ngoài để nhường diện tích cho khung xem video (`[220, 860, 320]`).
  - **Thư viện video gọn** (`app/views.py`): gộp tiêu đề `Thư viện`, số đếm và bộ lọc `Tất cả ▾` lên cùng 1 hàng, thu gọn dòng task còn `48px` và ẩn ngăn `Thông tin video` mặc định (chỉ mở khi chọn `… → Chi tiết`).
  - **Khung xem & điều khiển phát kiểu NLE** (`app/desktop.py`): đặt thanh tua toàn chiều rộng ngay dưới màn hình video, cụm điều khiển căn giữa (`-5s`, `▶ Phát`, `■`, `+5s`) cùng đồng hồ timecode bên trái.
  - **Cột công cụ & Cài đặt tinh gọn** (`app/workbench.py`, `app/views.py`): gộp `CÔNG ĐOẠN` và badge trạng thái trên cùng 1 hàng (toàn bộ cột Xử lý vừa gọn trên màn hình không cần cuộn), loại bỏ các đoạn mô tả dài lặp lại trong Cài đặt (chuyển sang tooltip) và dùng nút `Lưu cài đặt` toàn chiều rộng.
  - **Khu vực Lời thoại & Timeline rộng hơn** (`app/views.py`, `app/timeline.py`): gộp nút `Lưu` và `Duyệt` lên thanh công cụ trên cùng của bảng Lời thoại (bỏ hẳn thanh chân bảng thừa), thu gọn hàng lời thoại còn `40px` và chiều cao track Timeline còn `42px`.
- Kiểm thử & xác minh trực quan:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `python scripts/gui_smoke.py`: đạt, đã mở kiểm tra trực tiếp `workbench-revised.png`, `editor-timeline.png`, `settings.png`.
  - `pytest -q -p no:cacheprovider tests/test_gui.py tests/test_timeline_ui.py tests/test_youtube_seo.py`: **58 passed in 11.86s**.

## Chức năng kéo tạo vùng chèn tagname kênh — 2026-12-11

- Xây dựng tính năng chèn tagname/watermark kênh bằng thao tác kéo chọn vùng trực tiếp trên khung xem video (lưu cục bộ, chưa push):
  - `core/channel_tag.py` (độc lập Qt): kiểm tra vùng tối thiểu (`4% × 3%`), 4 kiểu nền (`pill` nền tối bo góc, `none` chữ viền không nền, `blur` làm mờ logo/nền cũ + chữ, `black` phủ đen + chữ), độ đậm `20–100%`, cỡ chữ `16–96` tự co vừa khung bằng Pillow RGBA PNG (hỗ trợ đầy đủ dấu tiếng Việt), lưu mẫu kênh mặc định tại `.studio/channel-tag.json` và hàng đợi `prepare_channel_tag`.
  - `core/region_subtitles.py`, `core/import_narration.py`, `core/remix.py`: ghép tagname kênh và phụ đề tiếng Việt trong **cùng 1 lượt encode FFmpeg** (dùng `run_with_encoder_fallback`); hỗ trợ gắn tagname độc lập ngay cả trên video chưa dịch/chưa có phụ đề và tự giữ lại tagname khi trộn lại âm thanh hoặc ghép thuyết minh mới.
  - `app/workbench.py` & `app/desktop.py`: thêm mục **Tagname kênh** dưới **Phụ đề tiếng Việt**, nâng cấp `VideoPoster` hiển thị khung xanh lá cùng chữ tagname xem trước trực tiếp khi kéo chọn trên hình video, nút **Lưu mẫu kênh** dùng lại vị trí/kiểu cho video sau và nút **Gỡ tagname**.
- Kiểm thử:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `python scripts/gui_smoke.py`: đạt, đã xem ảnh `workbench-revised.png` xác nhận mục **Tagname kênh** gọn đúng vị trí.
  - `pytest -q -p no:cacheprovider tests/test_channel_tag.py`: **3 passed in 2.48s** (PNG RGBA tiếng Việt, render FFmpeg thật độc lập + kết hợp phụ đề/blur, kiểm tra đổi pixel thực tế, test kéo chọn vùng GUI & lưu mẫu mặc định).
  - `pytest -q -p no:cacheprovider tests/test_channel_tag.py tests/test_region_subtitles.py tests/test_video_export.py tests/test_import_narration.py tests/test_gui.py tests/test_timeline_ui.py`: **84 passed in 38.99s**.

## Dọn gọn mã nguồn (giữ nguyên toàn bộ chức năng) — 2026-12-11

- Rút gọn **979 dòng mã** trên 14 module (`10.319 → 9.340` dòng, `0` import thừa, lưu cục bộ, chưa push):
  - `workers/douyin_browser.py`, `app/seo_dialog.py`, `app/browser_login.py`, `core/youtube_seo.py`, `core/channel_tag.py`, `storage/download_settings.py`, `storage/seo_settings.py`, `providers/youtube_seo.py`, `workers/seo.py`, `core/video_encoder.py`.
  - Gộp logic áp lại phụ đề/tagname sau khi đổi âm thanh thành `reapply_visuals` trong `core/region_subtitles.py` (dùng chung cho `core/import_narration.py` và `core/remix.py`, bỏ import thừa `run_process`).
  - Gộp helper chọn màu `_paint_swatch` và `_start_poster_selection` trong `app/desktop.py`; nâng cấp `app/views.py:hbox` hỗ trợ cả `QWidget` và `QLayout`.
- Kiểm thử:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - Hồi quy toàn bộ `pytest -q -p no:cacheprovider`: **317/318 passed** ở lượt đầu (phát hiện 1 lỗi `hbox` không nhận `QFormLayout` trong `test_youtube_seo_dialog_gui`); sau khi sửa `app/views.py:hbox`, chạy lại nhóm `test_youtube_seo`, `test_channel_tag`, `test_video_encoder`, `test_downloader`: **29 passed in 9.89s**, và `scripts/gui_smoke.py`: đạt.

## Sửa lỗi kẹt trạng thái tự động khi nhận diện lại thủ công — 2026-12-11

- Chẩn đoán từ job `8bb48d7a1d` (`https://v.douyin.com/SKvP6gf6X78/`): khi chế độ **Xử lý tự động** dừng ở pha `narration` (do lời gốc chưa rõ) rồi người dùng chọn **Nhận diện lại lời gốc…** thủ công, `Repository.prepare_recognition` đổi `mode='transcribe'` nhưng không xóa khóa `config['automatic']`. Khi chạy tiếp, `run_job` lại rẽ vào `run_automatic`, báo lỗi `automatic_settings: Cấu hình xử lý tự động không hợp lệ.` và chuyển task sang `failed`, khiến giao diện ẩn luôn nút **Dịch sang tiếng Việt…**.
- Sửa lỗi (lưu cục bộ, chưa push):
  - `storage/repository.py`: xóa khóa `automatic` trong cả `prepare_recognition` và `prepare_translation` khi người dùng chủ động chuyển sang thao tác thủ công.
  - `app/desktop.py` & `app/views.py`: chỉ hiển thị nút **Tiếp tục xử lý tự động** khi `mode == 'translate'`; bật lại nút **Dịch sang tiếng Việt…** / menu **Dịch lời thoại trên task này…** cho task `transcribe` đã có `transcript.json` kể cả khi đang ở trạng thái `failed/cancelled/interrupted` để tự cứu các task bị kẹt cũ.
- Kiểm thử:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `pytest -q -p no:cacheprovider tests/test_automatic.py tests/test_gui.py`: **64 passed in 37.97s** (gồm 2 test mới tái hiện đúng luồng dừng tự động → nhận diện lại → dịch thủ công và phục hồi task `failed` có `automatic` cũ trên GUI).


## Tự động nhận diện và dịch lại riêng các đoạn chưa rõ trong Xử lý tự động — 2026-12-11

- Triển khai cơ chế tự động sửa cục bộ chỉ cho các đoạn bị đánh dấu `[không rõ lời gốc]` (`<= 20` đoạn) ngay trong **Xử lý tự động**, không phải nhận diện lại cả video và không cần người dùng thao tác thủ công (lưu cục bộ, chưa push):
  - `core/auto_repair.py`: thêm `repair_uncertain_segments(...)` thực hiện 3 bước khép kín chỉ trên các ID chưa rõ: (1) đối chiếu OCR cục bộ chỉ trên các dòng chưa rõ (nếu có OCR), (2) cắt đoạn âm thanh mở rộng đệm `±1.5 giây` bằng FFmpeg và chạy Whisper STT riêng cho từng đoạn chưa cải thiện được, (3) gọi `repair_translate` dịch lại riêng các ID đó kèm ngữ cảnh mở rộng (tối đa 6 câu trước + 6 câu sau) ở chế độ gần nghĩa (`approximate`), sau đó cập nhật nguyên tử `translation.json`, `transcript.json`, artifact SQLite và xuất báo cáo `auto-repair-report.json`.
  - `workers/speech.py` & `core/speech_pipeline.py`: thêm hành động `repair_translate` kèm retry có backoff/xử lý giới hạn tần suất (429) và heartbeat tiến độ.
  - `core/automatic.py`: nối `repair_uncertain_segments` ngay khi pha `narration` gặp `translation_uncertain` (chạy tối đa 1 lần cho mỗi bản dịch theo `repaired_translation_hash` để tránh vòng lặp vô hạn hoặc tốn API lặp lại). Nếu tự sửa xong toàn bộ, pipeline tự chạy tiếp sang lồng tiếng AI33 → phụ đề → hoàn tất; nếu vẫn còn đoạn thực sự không nghe ra, hệ thống vẫn dừng minh bạch ở `awaiting_review` (không âm thầm xóa cảnh báo hay bịa lời).
- Kiểm thử:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `pytest -q -p no:cacheprovider tests/test_automatic.py tests/test_speech.py tests/test_translation_quality.py tests/test_approximate_translation.py`: **49 passed in 44.02s** (gồm 4 test mới cho tự sửa xong rồi chạy hết tự động, không lặp lại quá 1 lần trên cùng hash, bỏ qua khi vượt ngưỡng 20 đoạn, và kiểm thử trực tiếp action `repair_translate` với ngữ cảnh rộng + retry).

## Tự động sửa lỗi nhận diện ngay trong quá trình STT và dịch (mọi chế độ) — 2026-12-11

- Mở rộng cơ chế tự động sửa sai sang **trực tiếp bên trong bước nhận diện (STT)** và **bước dịch**, áp dụng cho cả chế độ chạy thủ công (**Nhận diện**, **Dịch sang tiếng Việt**) lẫn **Xử lý tự động** (lưu cục bộ, chưa push):
  - **Trong quá trình nhận diện (`workers/speech.py`)**: thêm `_auto_fix_stt_segments(...)` tự phát hiện các đoạn có cảnh báo STT chưa chắc (`avg_logprob < -1`, `compression_ratio > 2.4`, xác suất từ `< 0.55`) hoặc ký tự lỗi (`\ufffd`) (tối đa 20 đoạn). Dùng lại ngay model Whisper đang nạp sẵn trong RAM/VRAM (không nạp lại model), cắt đoạn audio đệm `±1.5 giây` từ WAV và giải mã lại với `condition_on_previous_text=False` và `temperature=(0.0, 0.2, 0.4)` để thoát lỗi lặp/ảo giác ngữ cảnh. Chỉ thay thế khi kết quả mới có độ tin cậy tốt hơn rõ rệt và không chứa `\ufffd`; lưu thống kê vào `stt_auto_fixed`. Sau đó OCR (nếu bật) tiếp tục đối chiếu trên lời thoại đã làm sạch.
  - **Trong quá trình dịch (`core/speech_pipeline.py`, `core/auto_repair.py`)**: móc `repair_uncertain_segments(...)` trực tiếp vào `finish_transcript` ngay sau bước dịch cho mọi chế độ (`run_speech`, `translate_current`, `translate_existing`, `run_automatic`). Các đoạn clip sửa sử dụng cờ `is_repair_clip=True` (giải mã sạch không dính prompt lỗi) và cập nhật đồng bộ `input_hash` của artifact `translation` khớp với `transcript.json` mới để lần resume sau không bị dịch lại cả video.
- Kiểm thử:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `pytest -q -p no:cacheprovider tests/test_speech.py tests/test_automatic.py tests/test_translation_quality.py tests/test_approximate_translation.py`: **52 passed in 99.93s** (gồm 3 test mới: tự fix STT ngay trong bộ nhớ không nạp lại model, giữ nguyên cảnh báo nếu giải mã lại không tốt hơn, và tự sửa trong luồng dịch thủ công đồng bộ hash artifact).

## Chặn triệt để lỗi dịch sót chữ Hán, mặc định gần nghĩa và nâng ngưỡng tự sửa 1 lượt — 2026-12-11

- Chẩn đoán thực tế trên job `8bb48d7a1dab40fc8b4bad6d64703d55` (548 đoạn, `gemini-3.5-flash-lite`, `batch_size=5`): đúng 1 lô 5 câu (`s000166..s000170`) bị model copy nguyên văn tiếng Trung (`translated_text == source_text`), nhưng bộ kiểm tra cũ chỉ kiểm tra chuỗi khác rỗng nên chấp nhận và lưu luôn vào cache.
- Triển khai kiểm soát nhiều lớp để nhận diện & dịch 1 lượt sạch hoàn toàn, không còn tình trạng đoạn dịch đoạn giữ nguyên tiếng Trung (lưu cục bộ, chưa push):
  - `providers/translation.py`: bổ sung chỉ thị bắt buộc dịch trọn vẹn sang `target_language`, không bao giờ để sót hay copy chữ gốc tiếng Trung khi dịch sang ngôn ngữ khác.
  - `core/translation.py`: thêm `is_untranslated(source_text, translated_text, target, glossary)` phát hiện chữ Hán chưa dịch (bỏ qua từ nằm trong `glossary`), tích hợp vào `validate_response(...)`.
  - `core/incremental_translation.py`: `parse_partial` loại bỏ ngay các câu chưa dịch sang ngôn ngữ đích để hệ thống tự chia nhỏ lô và retry ngay trong lúc dịch; `cached_text` tự động bỏ qua các file cache bẩn cũ còn chữ Hán thay vì đọc lại.
  - `workers/speech.py`: nâng ngưỡng tự sửa STT trong bộ nhớ lên tối đa **60 đoạn nặng nhất** (`MAX_STT_AUTO_FIX = 60`, ưu tiên đoạn có ký tự lỗi `\ufffd` và nhiều cảnh báo nhất thay vì bỏ qua toàn bộ trên video dài); đồng thời bật kiểm tra `is_untranslated` trong `repair_translate`.
  - `core/narration.py` & `core/auto_repair.py` & `core/speech_pipeline.py` & `core/automatic.py`: thêm `untranslated_translation_rows(...)` chặn tuyệt đối đoạn còn chữ Hán đi vào AI33 TTS; `repair_uncertain_segments` nâng giới hạn lên **50 đoạn** (`MAX_AUTO_REPAIR_SEGMENTS = 50`), sửa thẳng riêng các đoạn chưa dịch bằng `repair_translate` mà không tốn công chạy lại STT cho đoạn đã có lời gốc sạch, và mặc định chế độ dịch gần nghĩa (`approximate`) khi khởi chạy xử lý tự động.
- Kiểm thử:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `pytest -q -p no:cacheprovider tests/test_automatic.py tests/test_speech.py tests/test_translation_quality.py tests/test_approximate_translation.py tests/test_incremental_translation.py tests/test_segments_translation.py tests/test_narration.py`: **98 passed in 48.85s** (gồm 3 test mới: từ chối & tự retry lô copy chữ Hán + bỏ qua cache bẩn, chặn đoạn chưa dịch trước TTS, và tự động dịch bổ sung đoạn sót chữ Hán không cần chạy lại STT).

## Tăng tốc chèn phụ đề & render Bản sửa (GPU Windows `h264_mf`, `boxblur`, cache font) — 2026-12-11

- Chẩn đoán nguyên nhân chèn phụ đề chậm trên máy Windows hiện tại:
  1. `h264_nvenc` bị chặn bởi driver NVIDIA cũ (`573.22 < 610.00`), nên trước đây FFmpeg rơi thẳng về CPU `libx264 -preset medium -crf 18` (~1.1× thời gian thực trên 1080p 30fps → video 26 phút tốn ~24 phút).
  2. Bộ lọc `gblur=sigma=18` chạy mờ Gaussian 2D trên CPU chậm hơn đáng kể so với `boxblur`.
  3. `build_ass(...)` nạp lại file `.ttf` từ ổ đĩa trong từng vòng lặp kích cỡ chữ cho mỗi câu thoại.
  4. `activity()` đọc lại toàn bộ `progress.txt` từ đầu mỗi lần poll và không cập nhật mốc thời gian tiến độ; cuối bước còn copy toàn bộ file `.mkv` hàng trăm MB sang `output/previews/` thay vì đổi tên nguyên tử cùng ổ đĩa.
- Các tối ưu đã áp dụng (lưu cục bộ, chưa push):
  - `core/video_encoder.py`: bổ sung thăm dò **tăng tốc phần cứng Windows MediaFoundation (`h264_mf`, `-quality 85`)** làm tầng ưu tiên thứ hai sau `h264_nvenc` (tự động fallback về CPU nếu lỗi), đồng thời nâng tốc độ CPU dự phòng từ `libx264 -preset medium -crf 18` sang `libx264 -preset veryfast -crf 19`.
  - `core/region_subtitles.py`: thay `gblur` bằng `_blur_filter(...)` dùng `boxblur` an toàn theo kích thước vùng (cho cả vùng phụ đề lẫn nền mờ tagname kênh); cache `ImageFont.truetype` trong `build_ass`; chỉ đọc 2 KB cuối của `progress.txt` và cập nhật `last_act` thật khi `out_time_us` tiến triển; dùng `os.replace` đổi tên nguyên tử tức thì khi cùng ổ đĩa (fallback `copy_atomic` nếu khác ổ).
- Benchmark đo thực tế trên 10 giây 1080p 30fps (`testsrc2` + làm mờ vùng phụ đề `1840×200`):
  - Cũ (`gblur + libx264 medium`): **9.36s** (`1.1×` thời gian thực).
  - CPU mới (`boxblur + libx264 veryfast`): **4.38s** (`2.3×` thời gian thực — nhanh hơn **2.1×**).
  - Phần cứng mới (`boxblur + h264_mf`): **3.11s** (`3.2×` thời gian thực — nhanh hơn **3.0×**; với nội dung 2D/hoạt hình nhẹ đạt tới ~5× thời gian thực).
- Kiểm thử:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `pytest -q -p no:cacheprovider tests/test_video_encoder.py tests/test_region_subtitles.py tests/test_channel_tag.py tests/test_video_export.py tests/test_automatic.py -k "not test_gui_recovers"`: **51 passed in 145.54s** (chạy FFmpeg thật với `h264_mf` và `boxblur`, giữ chuẩn độ nét/màu phụ đề, đúng FPS, và xuất MP4 stream-copy bình thường).

## Đồng nhất cỡ chữ phụ đề trên toàn bộ video & cân bằng ngắt dòng — 2026-12-11

- Nguyên nhân: `build_ass(...)` trong `core/region_subtitles.py` trước đây tự co cỡ chữ độc lập cho từng câu thoại (`\fs{size}` khác nhau theo từng dòng). Trên video thực tế 548 câu (`8bb48d7a1d`, vùng mờ cao `9.5%`, cỡ chữ yêu cầu `60`), kết quả bị nhảy qua lại giữa **25 cỡ chữ khác nhau** (`34` đến `60`), khiến câu ngắn chữ rất to còn câu dài bị thu nhỏ hẳn.
- Cách sửa (lưu cục bộ, chưa push):
  - `core/region_subtitles.py`: tách hàm `_wrap_lines(..., balance=True)` và nâng cấp `build_ass(...)` thành 2 lượt:
    1. Tìm **một cỡ chữ đồng nhất duy nhất (`uniform_size`)** lớn nhất mà toàn bộ câu thoại trong video đều vừa khung chọn (tốc độ tính `O(N)` — 548 câu chỉ mất ~2.0 giây).
    2. Xuất toàn bộ các dòng phụ đề với cùng một `\fs{uniform_size}` và căn cân đối độ dài hai dòng khi xuống dòng (tránh dòng 2 bị lẻ 1–2 từ).
- Kiểm thử:
  - Kiểm chứng trên chính 548 câu của job thực tế `8bb48d7a1d`: từ 25 cỡ chữ khác nhau (`34..60`) rút về **duy nhất 1 cỡ đồng đều (`{'34'}`)** trong `2087.2ms`.
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `pytest -q -p no:cacheprovider tests/test_region_subtitles.py`: **21 passed in 30.53s** (gồm test mới `test_uniform_font_size_across_short_and_long_captions`).

## Tối ưu thêm bộ lọc làm mờ 4K (pyramidal downscale-blur) & bỏ crop thừa — 2026-12-11

- Đối chiếu các job thực tế trong `.studio/studio.db`: tất cả các video 25 phút trước đây đều là **Full HD (`1920×1080`)**, riêng video 26 phút `8bb48d7a1d` Douyin tải về ở **4K UHD (`3840×2160` HEVC — gấp 4× số pixel/khung hình)**, nên tốn ~68% thời gian chỉ cho chuỗi lọc khung hình 4K trên CPU.
- Benchmark trên 10 giây của chính `8bb48d7a1d/source.mp4` (trong lúc job nền đang chạy song song): `boxblur + h264_mf` tốn `36.39s`, đổi sang làm mờ thu gọn 1/4 (`downscale-blur + h264_mf`) giảm xuống **`24.21s`** (**nhanh hơn 1.5× / giảm 33% thời gian**); kiểu `drawbox` (dải đen/phủ đen) giảm còn `19.74s` (**nhanh hơn 1.84×**).
- Cập nhật `core/region_subtitles.py` (lưu cục bộ, chưa push):
  - Nâng cấp `_blur_filter(...)` dùng kỹ thuật thu gọn 1/4 (`scale` `fast_bilinear` → `boxblur` 2 pass → phóng lại `{w}:{h}`) cho vùng lớn (`w >= 64, h >= 32, sigma >= 6`).
  - Bỏ filter `crop=iw:{expected_height}:0:0` thừa khi không cắt khung hình (`crop_y == 0` và `expected_height == height`).
- Kiểm thử:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `pytest -q -p no:cacheprovider tests/test_region_subtitles.py tests/test_channel_tag.py`: **24 passed in 84.93s**.

## Tính năng xóa task vĩnh viễn, dọn preview nhẹ máy & vẫn xem lại Bản sửa từ MP4 đã xuất — 2026-12-11

- Triển khai quản lý dung lượng an toàn (độc lập Qt trong `storage/cleanup.py`, lưu cục bộ, chưa push):
  - `storage/cleanup.py`:
    - `preview_files_for_job`, `delete_job_previews`: tìm và xóa an toàn các file `.preview.mkv` (kể cả bản preview cũ còn sót) thuộc đúng task đang rảnh, xóa bản ghi artifact `preview`, tuyệt đối không chạm tới video gốc, bản dịch, giọng AI33 hay file MP4 đã xuất.
    - `scan_cleanable_previews`, `cleanup_previews`: quét hàng loạt preview của các task **đã xuất MP4 hợp lệ** và các file `.preview.mkv` thừa/mồ côi trong `output/previews/` (bỏ qua mọi task đang chạy/đang chờ), hỗ trợ dọn cả preview chưa xuất khi người dùng xác nhận rõ ràng.
    - `delete_job`: xóa vĩnh viễn task đã dừng/hoàn tất khỏi SQLite (`jobs`, `artifacts`, `archived_jobs`, `task_names`), xóa thư mục workspace `.studio/jobs/<id>/` (đã xác minh `.owner`), file preview và bản xuất transcript JSON tạm — **không bao giờ xóa video gốc trên máy người dùng hay file `.mp4` đã xuất**.
  - `app/views.py` & `app/desktop.py`:
    - Bổ sung `valid_exported_render` và `playable_revised_media`: khi đã xóa `.preview.mkv`, các video **đã xuất MP4** vẫn mở xem lại được **`Bản sửa`** (và hiển thị nhãn `· bản đã xuất MP4` + track timeline) trực tiếp từ file `.mp4` đã xuất.
    - Thêm `release_player_if_using(...)` tự ngắt `QMediaPlayer` trước khi xóa để tránh lỗi khóa file trên Windows.
    - Thêm nút **`Dọn preview nhẹ máy…`** ở chân cột Thư viện và 2 mục **`Xóa preview (nhẹ máy)…`**, **`Xóa task vĩnh viễn…`** trong menu `…` của từng task (đều hiển thị dung lượng dự kiến giải phóng và hỏi xác nhận rõ ràng trước khi xóa).
- Kiểm thử & xác minh trực quan:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `pytest -q -p no:cacheprovider tests/test_cleanup.py`: **3 passed in 3.05s** (kiểm thử dọn preview đã xuất giữ nguyên preview chưa xuất & task đang chạy, xóa task không động tới file gốc/MP4 xuất, và kiểm thử GUI xác nhận video đã xuất vẫn phát được `Bản sửa` sau khi xóa preview).
  - `python scripts/gui_smoke.py`: đạt, đã xem ảnh `workbench-revised.png` xác nhận nút `Dọn preview nhẹ máy…` hiển thị gọn đẹp ở chân cột Thư viện.

## Sửa lỗi menu ngữ cảnh (`QMenu`) bị nền đen khó đọc trên Windows 11 Dark Mode — 2026-12-11

- Nguyên nhân: trên Windows 11 bật chế độ tối (Dark Mode), Qt 6.12 mặc định `ColorScheme` tối và `QMenu` có `border-radius: 8px` kết hợp kế thừa từ nút `taskMenu` trong suốt khiến nền popup `QMenu` bị tô đen `#000000` trong khi chữ là màu tối `#0f172a`.
- Cách sửa (`app/desktop.py`, lưu cục bộ, chưa push):
  - Thêm `apply_light_theme(app)`: ép `app.styleHints().setColorScheme(Qt.ColorScheme.Light)` và gắn `QPalette` sáng đầy đủ cho toàn ứng dụng (`Fusion` + `STYLE`).
  - Sửa CSS cho `QMenu` / `QMenu::item` / `QMessageBox` / `QInputDialog`: đặt tường minh `background-color: #ffffff; color: #0f172a;` trên cả khung menu lẫn từng mục và bỏ `border-radius` trên cửa sổ popup `QMenu` (tránh lỗi góc đen DWM).
- Kiểm thử: `compileall app/desktop.py` thoát mã `0`; render kiểm chứng trực tiếp `QMenu` (`bg_rgb=(255, 255, 255)`); `pytest -q -p no:cacheprovider tests/test_cleanup.py`: **3 passed in 2.92s**.

## Sửa lỗi `NameError` khi xóa task / preview đang mở trên trình phát — 2026-12-11

- Nguyên nhân: `release_player_if_using(...)` trong `app/desktop.py` gọi `QCoreApplication.processEvents()` nhưng module chỉ import `QApplication` (chưa import `QCoreApplication`), gây `NameError` mỗi khi xóa đúng task hoặc file preview đang được phát và bị `self.error(exc)` gom về thông báo chung.
- Cách sửa (lưu cục bộ, chưa push):
  - `app/desktop.py`: đổi sang `QApplication.processEvents()`.
  - `storage/cleanup.py`: bổ sung `_unlink_retry` và `_rmtree_retry` (thử lại ngắn 4 lần khi gặp `PermissionError` lúc Windows đang nhả tay cầm file media).
  - `tests/test_cleanup.py`: mở rộng test GUI chọn đúng task đang mở trong trình phát trước khi bấm xóa để phủ nhánh `hit=True`.
- Kiểm thử: `compileall` thoát mã `0`; `pytest -q -p no:cacheprovider tests/test_cleanup.py`: **3 passed in 3.04s**.

## Giới hạn chất lượng tải mặc định tối đa 1080p (tránh tải 2K/4K không cần thiết) — 2026-12-12

- Thêm thiết lập `max_resolution` mặc định **`1080`** (bỏ qua 2K/4K, chọn tối đa Full HD 1080p cho cả video ngang lẫn video dọc, vẫn cho phép đổi sang 720p / 2K / Cao nhất 4K khi cần — lưu cục bộ, chưa push):
  - `storage/download_settings.py`: thêm `MAX_RESOLUTIONS = (0, 720, 1080, 1440, 2160)` và `DEFAULT_MAX_RESOLUTION = 1080`, tự áp dụng `1080` cho cấu hình hiện có chưa lưu trường này.
  - `workers/douyin_browser.py`: nâng cấp `extract_aweme_candidates(..., max_resolution=1080)` lọc theo **cạnh ngắn `min(width, height) <= max_resolution`** (giữ đúng cả `1920×1080` ngang lẫn `1080×1920` dọc, bỏ qua 2K/4K và ưu tiên H.264 trước HEVC; chỉ fallback lên luồng cao hơn nếu video hoàn toàn không có bản <= 1080p).
  - `workers/download.py`: thêm `ytdlp_format_options(max_resolution)` cho YouTube/Bilibili (`height<=1080` / `width<=1080` kèm `format_sort=["proto:https", "res:1080"]`) và truyền `max_resolution` sang `execute_douyin(...)`.
  - `app/views.py` & `app/desktop.py`: thêm mục **Chất lượng tối đa** (`Tối đa 1080p (khuyên dùng)` mặc định, `720p`, `1440p (2K)`, `Cao nhất (tới 4K)`) trong **Cài đặt → Nâng cao → Tải video**.
- Kiểm thử:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `pytest -q -p no:cacheprovider tests/test_downloader.py tests/test_cleanup.py`: **22 passed in 3.08s** (gồm test mới `test_download_max_resolution_caps_douyin_and_ytdlp_to_1080p` kiểm chứng cả video ngang 4K/2K/1080p, video dọc 4K/1080p, chế độ 4K không giới hạn, và format selector của yt-dlp).

## Tăng tốc công đoạn nhận diện lời thoại / đối chiếu OCR gấp ~10× — 2026-12-12

- Chẩn đoán trực tiếp trên job đang chạy `f0b42e0048` (video 34,5 phút):
  - **Whisper STT (`large-v3-turbo` trên GPU CUDA)**: chạy xong toàn bộ 7 chunk chỉ mất **2 phút 48 giây** (`11:22:05 → 11:24:53`).
  - **Đối chiếu phụ đề gốc (OCR cục bộ trên CPU)**: chiếm gần như toàn bộ thời gian chờ — tạo proxy `subtitle-strip.avi` bị bóp `-threads 2` tốn **1 phút 55 giây**, rồi chạy RapidOCR đơn luồng với `Det.limit_side_len=960`, 3 khung hình cố định/câu và gọi `atomic_json` (`os.fsync`) cho từng file `<ms>.json` đơn lẻ (~2.200 file), tụt tốc độ thực tế xuống **`650 ms/khung`** (~22–25 phút cho video 34 phút).
- Benchmark thực tế trên 60 khung của chính `f0b42e0048/ocr-frames/.../subtitle-strip.avi` (CPU 12 luồng):
  - Đọc tuần tự 60 khung: `0.47s` (`7.9 ms/khung`).
  - **3 worker RapidOCR song song** (`ThreadPoolExecutor(3)`, mỗi worker `intra_op_num_threads=2`, `Det.limit_side_len=640`): **`3.03s` (`50.5 ms/khung` — nhanh hơn ~13× so với thực tế cũ)**, độ khớp giữ nguyên (`20/20` giống hệt 960px trên mẫu đối chiếu).
- Các tối ưu đã áp dụng (`core/ocr_subtitles.py`, lưu cục bộ, chưa push):
  - Tạo proxy FFmpeg với `-threads 0` (tận dụng đủ lõi CPU) và `scale=640:-2`.
  - Chạy **song song tối đa 3 phiên bản RapidOCR** (ONNX Runtime giải phóng GIL ở C++) theo lô 12 câu.
  - **Đồng thuận sớm 2 khung**: lấy mẫu `.25` và `.75` trước; chỉ đọc và chạy OCR khung giữa `.50` khi 2 khung đầu chưa đồng thuận (cắt giảm ngay ~30–33% số khung cần suy luận mà không đổi tiêu chuẩn `consensus`).
  - **Gom cache 1 file `frames-cache.json`** (ghi nguyên tử định kỳ mỗi ~30 khung mới và khi thoát/hủy) thay vì 2.200 lần `os.fsync()` lẻ trên Windows NTFS; vẫn tương thích đọc tiếp các file `<ms>.json` cũ nếu tiếp tục task đang dở.
- Kiểm thử:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `pytest -q -p no:cacheprovider tests/test_ocr_subtitles.py tests/test_speech.py`: **30 passed in 8.90s** (gồm test mới `test_early_consensus_runs_mid_frame_only_when_endpoints_disagree`).

## Tối ưu dung lượng preview & MP4 xuất ra (giảm ~3×), tự xóa preview cũ và tự dọn sau khi xuất — 2026-12-15

- Chẩn đoán trực tiếp trên `output/previews/` (**203 file = 15,64 GB**, riêng video 63,5 phút `1b031e59b4` phình tới **5,02 GB / 11,05 Mbps**):
  1. `h264_mf -rate_control quality -quality 85` không giới hạn bitrate nên đẩy hình ảnh 1080p lên `6,7–9,6 Mbps`.
  2. Mỗi lần áp dụng lại phụ đề/tagname/trộn âm đều sinh file `.preview.mkv` mới mà không xóa bản preview cũ của cùng task (và còn lưu dư thêm bản trung gian `preview.mkv` trong `.studio/jobs/`).
  3. File `.preview.mkv` vẫn nằm lại sau khi xuất `.mp4` dù app đã xem lại được `Bản sửa` từ file `.mp4` đã xuất.
- Triển khai 3 tối ưu (lưu cục bộ, chưa push):
  - `core/video_encoder.py`: đổi `MF_ARGS` sang **`-rate_control u_vbr -b:v 2500k -maxrate 4000k`** (đo thực tế trên 10 giây của `1b031e59b4/source.mp4`: giữ nguyên tốc độ `3.26s` vs `3.21s`, giảm bitrate từ `6.68 Mbps` xuống `2.56 Mbps` → nhẹ hơn **~3×** cho cả preview lẫn MP4 xuất ra) và tinh chỉnh `CPU_X264_ARGS` sang `-preset veryfast -crf 20`.
  - `storage/cleanup.py`, `core/region_subtitles.py`, `core/import_narration.py`, `core/timeline_narration.py`: thêm `prune_job_previews(..., keep=...)` tự động xóa các bản `.preview.mkv` cũ của cùng task ngay sau khi lưu thành công bản preview mới và xóa file trung gian `folder/preview.mkv` thừa trong workspace.
  - `core/video_export.py` & `app/desktop.py`: thêm tùy chọn `cleanup_preview` trong `prepare_export` (bật `True` khi xuất từ giao diện desktop sau khi nhả `QMediaPlayer`) để tự động xóa `.preview.mkv` ngay khi `.mp4` xuất ra đã được xác minh hợp lệ và lưu DB (`Bản sửa` vẫn xem lại trực tiếp từ file `.mp4` đã xuất).
- Kiểm thử:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `pytest -q -p no:cacheprovider tests/test_video_encoder.py tests/test_video_export.py tests/test_region_subtitles.py tests/test_channel_tag.py tests/test_import_narration.py -k "not gui"`: **36 passed in 64.48s**.
  - `pytest -q -p no:cacheprovider tests/test_cleanup.py`: **3 passed in 3.76s**.

## Rà soát toàn hệ thống & triệt tiêu mọi điểm phồng dung lượng / sinh file chồng chéo — 2026-12-15

- Quét thực tế toàn bộ `.studio/` (`jobs: 8,37 GB`) và `output/` (`4,38 GB` ngoài previews), phát hiện và vá dứt điểm toàn bộ 5 điểm sinh file trùng/chồng nhau (lưu cục bộ, chưa push):
  1. **Proxy OCR `subtitle-strip.avi` (350–405 MB/video) bị nhân đôi và không bao giờ xóa**:
     - `core/auto_repair.py` & `core/automatic.py`: chuyển `ocr_refine(...)` dùng chung trực tiếp `workspace.owned(job_id)` thay vì tạo thư mục con riêng (`auto-repair/ocr`, `automatic-ocr`) vốn khiến FFmpeg tạo thêm bản `subtitle-strip.avi` 405 MB thứ hai.
     - `core/ocr_subtitles.py`: kiểm tra `all_cached` trước khi tạo/mở `subtitle-strip.avi` và **tự động xóa `subtitle-strip.avi` + `proxy.json`** ngay sau khi tất cả khung hình đã lưu gọn trong `frames-cache.json` (nếu hủy/lỗi giữa chừng vẫn giữ lại để resume nhanh).
  2. **WAV trộn dư trong `jobs/<id>/mix/<hash>/dubbed_audio.wav` (620 MB) & `external-narration/` (147 MB)**:
     - `core/timeline_narration.py` & `core/import_narration.py`: sau khi sao chép xong sang `output/audio/`, tự động xóa bản WAV trùng trong `mix/`, xóa các thư mục `mix/*` và `external-narration/*` cũ cùng các file `output/audio/<id>.imported-*` / `dubbed-*` đời trước.
  3. **Bản preview trung gian trong workspace (`srt-narration/preview.mkv` — 1,23 GB) & preview cũ chồng lên nhau**:
     - Đã khóa chặt trên cả 3 nhánh tạo preview (`region_subtitles`, `timeline_narration`, `import_narration`) và mở rộng `preview_files_for_job` + `scan_cleanable_previews` quét cả file `.preview.mkv` đời cũ nằm ngoài thư mục gốc `output/`.
  4. **Xóa task (`storage/cleanup.py:delete_job`) dọn sạch mọi bản xuất phụ**:
     - Bổ sung xóa `output/audio/<id>.*`, `output/transcripts/<id>.*`, `output/seo/<id>.*` và bản sao download `output/<id>.mp4`/`.metadata.json`, tuyệt đối không động tới `output/videos/` (MP4 đã xuất) hay file `local_source` của người dùng.
  5. **Nâng cấp nút `Dọn preview & file tạm…` (`storage/cleanup.py`, `app/views.py`, `app/desktop.py`)**:
     - Bổ sung `scan_cleanable_temp` & `cleanup_temp_caches` dọn luôn các file tạm tồn cũ (OCR proxy AVI, WAV trộn dư, `srt-narration/preview.mkv` trùng) nhưng giữ nguyên `source.mp4`, bản dịch, `narration-cache/` (AI33 đã trả phí) và MP4 xuất ra. Trên máy hiện tại quét ra thêm ngay **4,90 GB** (`79` preview cũ = `1,21 GB` + `38` file tạm trùng = `3,70 GB`).
- Kiểm thử:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `pytest -q -p no:cacheprovider tests/test_ocr_subtitles.py tests/test_cleanup.py tests/test_timeline_narration.py tests/test_import_narration.py tests/test_srt_narration.py` + `tests/test_automatic.py -k "not test_gui_recovers"`: **60/60 passed** (gồm test mới kiểm chứng tự xóa `subtitle-strip.avi` sau khi OCR xong và `cleanup_temp_caches` giữ nguyên cache AI33/MP4 xuất ra).

## Hạ thêm dung lượng preview (FLAC lossless s16 + bitrate gọn `1.2M / max 2.5M`) — 2026-12-15

- Kiểm tra thực tế file preview `1,78 GB` (`1b031e59b4`, dài 63,5 phút 1080p): gồm `~1,14 GB` hình H.264 (`2.51 Mbps`) và **`~642 MB` âm thanh `pcm_s16le` không nén** (chiếm 36% dung lượng).
- Tối ưu tiếp (lưu cục bộ, chưa push):
  - `core/video_encoder.py`: hạ mục tiêu `h264_mf` sang **`u_vbr -b:v 1200k -maxrate 2500k`** (đo thực tế trên video 63 phút: `1.16s` cho 10s — nhanh ngang cũ, ước tính hình 63 phút chỉ còn **`~796 MB`**, sai lệch pixel trên `testsrc2` chỉ `0.87 < 8.0`), đồng thời tinh chỉnh `libx264 -preset veryfast -crf 23` và `h264_nvenc -cq 23`.
  - `core/region_subtitles.py` & `core/timeline_narration.py`: chuyển âm thanh file preview `.mkv` từ `pcm_s16le` (`642 MB/tiếng`) sang **`flac -sample_fmt s16 -compression_level 1`** (`~271 MB/tiếng`, tốc độ ngang nhau `0.09s` cho 10s, **nén lossless 100% khớp từng bit PCM 16-bit** trước khi xuất AAC).
  - Kết hợp cả hai giúp preview video 63,5 phút giảm từ `5,02 GB → 1,78 GB →` còn khoảng **`~1,0 GB`**, và file `.mp4` khi xuất ra chỉ còn **`~850–900 MB`** (và tự động xóa file preview sau khi xuất xong MP4 từ giao diện).
- Kiểm thử:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `pytest -q -p no:cacheprovider tests/test_video_encoder.py tests/test_region_subtitles.py tests/test_video_export.py tests/test_timeline_narration.py tests/test_import_narration.py tests/test_automatic.py -k "not test_gui_recovers and not test_channel_tag_gui"`: **62 passed in 75.35s**.

## Sửa lỗi phát xem trước video trong app bị giật khung hình (tối ưu Timeline nhanh hơn ~940×) — 2026-12-15

- Chẩn đoán nguyên nhân giật khung hình khi phát video dài trong app:
  1. `TimelinePanel.set_position(...)` nối trực tiếp vào `QMediaPlayer.positionChanged` (bắn 30–60 lần/giây) và gọi `self.canvas.update()` vẽ lại **toàn bộ 1.400+ đoạn lời thoại × 2 track (~2.800 khung chữ nhật bo góc + `elidedText`)** bằng `QPainter` trên luồng giao diện chính. Đo thực tế trên 1.400 đoạn mất **`461.2 ms` mỗi khung hình (~2 FPS)**, làm treo luồng hiển thị `QVideoWidget` gây giật nặng.
  2. `self.timer` vẫn chạy `refresh_jobs()` mỗi 1 giây ngay cả khi hàng đợi đang nghỉ và đang phát video (truy vấn SQLite, `stat()` đĩa và tạo lại tuple 1.400 phần tử `voices.items()` trên luồng chính).
- Cách sửa (lưu cục bộ, chưa push):
  - `app/timeline.py`: cache toàn bộ nền + thước + tất cả clip của `TimelineCanvas` vào một `QPixmap` (`_bg_cache`, chỉ vẽ lại khi dữ liệu/kích thước/vùng chọn thay đổi) kèm cắt lọc theo khoảng thời gian hiển thị; `set_position` chỉ vẽ lại đúng dải hẹp 20px quanh kim phát khi tọa độ pixel thực sự đổi và tiết lưu đồng hồ `clock` về ~10 Hz. Đo thực tế sau sửa: 175 lần dịch kim phát trên 1.400 đoạn chỉ còn **`0.49 ms/khung` (nhanh hơn ~940×)**.
  - `app/desktop.py`: thêm `_poll_jobs()` tạm bỏ qua vòng quét 1 giây khi hàng đợi rảnh và đang phát video; tiết lưu `video_position_changed` chỉ cập nhật chữ đồng hồ theo từng giây và thanh trượt mỗi 200 ms.
  - `core/video_encoder.py`: bổ sung `-g 60` (keyframe mỗi ~2 giây ở 30fps) cho `h264_mf`, `h264_nvenc`, `libx264` để tua và phát mượt hơn.
- Kiểm thử:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `pytest -q -p no:cacheprovider tests/test_timeline_ui.py tests/test_video_encoder.py`: **7 passed in 0.38s**.
  - `python scripts/gui_smoke.py`: đạt.

## Khôi phục độ nét video ngang bản gốc (`libx264 veryfast -crf 19` + ảnh poster Full HD) — 2026-12-15

- Đo trực tiếp độ nét (SSIM) trên 10 giây video 1080p thực tế (`1b031e59b4/source.mp4`):
  - `h264_mf 1200k`: SSIM `0.9688` (**`15.05 dB`** — mất gần 4 dB độ nét, hình bị mờ rõ rệt).
  - `h264_mf 3500k`: SSIM `0.9819` (`17.43 dB`) nhưng phình tới `1,81 GB` cho 63 phút.
  - **`libx264 -preset veryfast -crf 19`**: SSIM **`0.9873` (`18.97 dB` — gần như không phân biệt được với bản gốc)**, tốc độ `4.52s` (~2,2× thời gian thực), dung lượng hình 63 phút gọn khoảng **`~1,06 GB`** (nhẹ gần bằng 1/2 so với `h264_mf 3500k` nhưng nét hơn hẳn).
- Cách sửa (lưu cục bộ, chưa push):
  - `core/video_encoder.py`: bỏ tự chọn `h264_mf` vốn nén kém hiệu quả; ưu tiên #1 là `h264_nvenc -cq 20` (khi driver NVIDIA >= 610.00), dự phòng mặc định là **`libx264 -preset veryfast -crf 19 -g 60`** (vừa sắc nét ngang bản gốc, vừa giữ dung lượng gọn với FLAC lossless audio, vừa nhanh hơn 2× so với `medium` cũ).
  - `app/desktop.py`: nâng độ phân giải ảnh xem trước tĩnh `request_poster` từ `960×540` lên **`1920×1080`** để khung hình lúc tạm dừng cũng sắc nét chuẩn Full HD.
- Kiểm thử:
  - `python -m compileall -q app core providers storage utils workers tests scripts main.py`: thoát mã 0.
  - `pytest -q -p no:cacheprovider tests/test_video_encoder.py tests/test_region_subtitles.py tests/test_video_export.py`: **30 passed in 38.84s**.

## Khôi phục đúng mức nén nét nguyên bản `-crf 18` (`libx264 -preset fast -crf 18`) — 2026-12-15

- Benchmark `libx264` ở đúng mức **`-crf 18`** ban đầu trên 10s video 1080p (`1b031e59b4/source.mp4`):
  - `veryfast -crf 18`: `1.65s`, `1,175 MB/63m`, SSIM `0.9877 (19.10 dB)`.
  - **`fast -crf 18`**: **`2.47s` (~4× thời gian thực), `1,242 MB/63m`, SSIM `0.9885 (19.40 dB)`** — sát gần như tuyệt đối với `medium -crf 18` nguyên bản (`0.9886 / 19.44 dB`) nhưng nhanh hơn.
- Cập nhật `core/video_encoder.py` (`libx264 -preset fast -crf 18 -g 60`, NVENC `-cq 18`) và `tests/test_video_encoder.py` (lưu cục bộ, chưa push).
- Kiểm thử: `compileall` thoát mã `0`; `pytest -q -p no:cacheprovider tests/test_video_encoder.py tests/test_region_subtitles.py`: **24 passed in 14.40s**.

## Tối ưu điểm cân bằng nét/dung lượng cho hoạt hình (`libx264 -preset fast -crf 20 -tune animation`, bỏ `-g 60`) — 2026-12-16

- Đo thực tế 7 cấu hình H.264 trên video 63,5 phút gốc `768 MB` (`1b031e59b4/source.mp4`): bỏ ép keyframe `-g 60` (dùng GOP tự động theo chuyển cảnh của `libx264`) kết hợp `-preset fast -crf 20 -tune animation` giảm dự kiến MP4 từ `~1.332 MB (+73.5%)` xuống còn **`~923 MB (+20.2%)`** (giảm ~410 MB) trong khi giữ độ nét **`SSIM 0.9882 (19.30 dB)`** (chỉ chênh `0.10 dB` so với `crf 18`, mắt thường không phân biệt được) và chạy nhanh ~3,7× thời gian thực (`2.68s` cho 10s).
- Cập nhật `core/video_encoder.py` (`libx264 -preset fast -crf 20 -tune animation`, `h264_nvenc -cq 20`, bỏ `-g 60`) và `tests/test_video_encoder.py` (lưu cục bộ, chưa push).
- Kiểm thử: `compileall` thoát mã `0`; `pytest -q -p no:cacheprovider tests/test_video_encoder.py tests/test_region_subtitles.py tests/test_video_export.py`: **30 passed in 18.34s**.

## Khắc phục chữ phụ đề bị thu nhỏ so với cỡ chữ đã chọn (`core/region_subtitles.py`) — 2026-12-16

- Chẩn đoán nguyên nhân trên 5 video gần nhất (đều chọn cỡ chữ `60`, vùng cao `12–13.5%` = `130–150 px`, nhưng file ASS thực tế bị ép xuống `35–43`):
  1. **Lệch phép đo Pillow so với `libass`**: `libass` quy đổi `\fs` theo tổng `ascent + descent` thay vì khung EM như Pillow. Đo thực tế qua FFmpeg trên 4 phông Windows (`Arial`, `Segoe UI`, `Tahoma`, `Times New Roman`) cho thấy Pillow trước đó phóng đại chiều cao/rộng thêm **+20% (Arial) đến +59% (Segoe UI)**, khiến app tưởng 2 dòng `\fs60` cần `144–170 px` trong khi `libass` chỉ vẽ `107–120 px`.
  2. **Một vài câu dài bất thường kéo nhỏ cả video**: Các câu dài ~170–202 ký tự (5–6 giây) phải xuống 3 dòng, kéo `uniform_size` của toàn bộ 1.000–1.400 câu còn lại xuống `35–38`. Ngoài ra, một câu lỗi lặp siêu ngắn (`198 ký tự / 140 ms`) cũng kéo tụt cỡ chữ của toàn bộ 1.371 câu bình thường.
- Cách sửa (lưu cục bộ, chưa push):
  - `core/region_subtitles.py`:
    - Bổ sung `_ass_width_scale` quy đổi đúng theo phép vẽ thực tế của `libass` (kèm biên an toàn `+3%` ngang và `8 px` dọc — đã xác minh qua FFmpeg với đầy đủ dấu tiếng Việt `Ạ Ệ Ộ Ử Ẫ Ễ Ỗ Ữ g y p q` + viền 2px không bị cắt mép).
    - Tự động tách câu dài theo thời gian (`_split_words_balanced` / `_split_timings`, tối thiểu `750 ms`/đoạn, ưu tiên ngắt đúng dấu câu) thay vì ép nhỏ cỡ chữ toàn video.
    - Không để câu lỗi mật độ phi thực tế (`>60 ký tự/giây` ở video `>10` câu) kéo tụt cỡ chữ chung; câu đó vẫn tự co gọn an toàn bên trong vùng clip.
    - Tối ưu `_wrap_lines` theo O(W) giúp dựng ASS cho 1.466 câu chỉ còn `~1.6s`.
  - `tests/test_region_subtitles.py`: cập nhật và bổ sung kiểm thử tách câu dài giữ nguyên cỡ đồng đều `60`, câu ngắn không tách vẫn co đồng đều, và chống câu outlier siêu ngắn kéo nhỏ cả video.
- Kết quả đo trên 5 video thực tế (đều đặt cỡ chữ `60`):
  - `6256c942a8`: `35` → **`60`** (`1.457/1.459` đoạn, tăng **+71%**).
  - `1b031e59b4`: `36` → **`60`** (`1.534/1.535` đoạn, tăng **+67%**).
  - `f0b42e0048`: `43` → **`60`** (`100%`, tăng **+40%**).
  - `8bb48d7a1d`: `38` → **`60`** (`100%`, tăng **+58%**).
  - `ff460608b9`: `47..60` → **`60`** (`100%` đồng đều).
- Kiểm thử: `compileall` thoát mã `0`; `pytest -q -p no:cacheprovider tests/test_region_subtitles.py tests/test_channel_tag.py tests/test_automatic.py -k "not test_gui_recovers"`: **45 passed in 125.57s**.


## Tối ưu toàn dự án: tốc độ, chống phồng dung lượng, giao diện từng bước — 2026-12-16

Kế hoạch đã duyệt: `optimization_plan.md` (người dùng đồng ý: xóa thư mục test/QA, xóa preview mồ côi, refactor dần giao diện, gỡ thuyết minh kiểu cũ). Không gọi API trả phí, không `git push`.

### Dọn dữ liệu đã duyệt
- Đã xóa preview mồ côi `1b031e59b4…captions-7d1c96b6.preview.mkv` (1,10 GB), thư mục job mồ côi `208e9fe6…` và phần lớn thư mục test/QA trong `.studio` — tổng **3,74 GB**.
- **Trở ngại:** 84 thư mục `pytest-*`, `c-*`, `d-*`, `e-*`… báo `Access is denied` (ACL do sandbox cũ tạo, kể cả `icacls` không đọc được). Không thay quyền/takeown; người dùng có thể tự xóa bằng Explorer (quyền admin).

### Tốc độ xử lý
- `utils/common.py`: `sha256` ghi nhớ theo (đường dẫn, size, mtime_ns, ctime_ns, inode) cho file ≥ 8 MB; `copy_atomic` tính hash trong lúc copy, kiểm tra dung lượng mỗi 64 MB thay vì mỗi 1 MB. `core/pipeline.py` bỏ hash/probe lặp khi nhập/xuất.
- `core/audio_mix.py`, `core/ducking.py`, `core/srt_narration.py`: đo peak/clipping/RMS bằng NumPy thay vòng lặp Python từng sample.
- `workers/speech.py`: Whisper nạp lười (chỉ khi có chunk chưa cache hoặc auto-fix cần) → resume không tốn RAM/VRAM.
- `core/incremental_translation.py`: vẫn lưu cache từng đoạn ngay, nhưng file `translation.partial.json` chỉ ghi lại tối đa mỗi 1,5 s (luôn ghi khi kết thúc/hủy/lỗi); worker chỉ copy bản export khi file thật sự được ghi.
- `core/ocr_subtitles.py`: `direct_seek=True` (dùng cho 12 mẫu dò vùng phụ đề tự động) đọc khung trực tiếp từ video, không giải mã lại cả video thành proxy.
- `core/narration.py`: bỏ `loudnorm` trùng ở bước TTS (bước trộn đã chuẩn hóa 2 lượt); xóa `audio.bin` thô sau khi giải mã WAV đã xác minh.
- `core/timeline_narration.py`, `core/import_narration.py`: di chuyển (`os.replace`) preview/âm trộn sang output thay vì copy rồi xóa; dùng lại hash.

### Chống phồng dung lượng
- `core/speech_pipeline.py`: job mới không tách giọng không còn tạo `original_audio.wav` (~600 MB/giờ); STT đọc thẳng từ nguồn. Job cũ giữ đường cũ để cache hợp lệ.
- Không còn copy `timeline.wav`/`imported-*.wav` ra `output/audio` (bản trong workspace là artifact `tts`); xóa input/decoded của file thuyết minh nhập sau khi căn timeline.
- `storage/repository.py`: ảnh chụp an toàn khi nhận diện/dịch lại chỉ lưu JSON/SRT, giữ 3 bản mới nhất.
- `storage/cleanup.py`: `prune_job_previews` ghi file bị khóa vào `pending-deletes.json` và xóa lại khi khởi động; `scan_cleanable_temp` mở rộng (audio.bin, media trong history, input/decoded import, input Demucs, `original_audio.wav` sau khi có transcript, bản trùng trong output/audio); `startup_sweep` chạy 2,5 s sau khi mở app: thư mục job không có trong DB, file output của job đã xóa, `.part` cũ >1 giờ (chỉ tên do app tạo). Không bao giờ xóa video nguồn, video đã xuất, cache AI33, cache dịch.
- Quét chỉ-đọc trên dữ liệu thật: lần mở app tới sẽ tự dọn **~3,12 GB** (2,61 GB `original_audio.wav`, 0,26 GB `timeline.wav` trùng, 0,1 GB preview trong history, 48 MB `audio.bin`…).

### Gỡ code chết, sửa lỗi
- Gỡ thuyết minh “liên tục” và “từng đoạn” (`run_timeline`, `fit_segment`, `write_timeline`, nhánh continuous). Job cũ dùng kiểu này báo `tts_mode_legacy` và hướng dẫn tạo lại giọng theo SRT.
- Sửa lỗi `enter_draft_mode` không tồn tại khi xóa task cuối cùng.
- Sửa ký tự `&` bị Qt hiểu là phím tắt (“Dọn preview _file tạm”).

### Giao diện từng bước
- Bảng phải của task: thẻ TRẠNG THÁI + thanh bước **1 Nhận diện lời thoại → 2 Dịch và duyệt → 3 Giọng thuyết minh → 4 Phụ đề và tagname → 5 Xuất và đăng YouTube**; mỗi bước một trang, hiện “· xong / · đang chạy”, tự mở bước tiếp theo khi chọn task. Xử lý tự động vẫn ghim phía trên.
- Trang Xuất có nút Xuất MP4, SEO YouTube, mở thư mục, dọn preview (đồng bộ trạng thái bật/tắt với nút trên thanh trên).
- Stylesheet tách sang `app/theme.py`.
- Giữ nguyên tên widget/handler nên không mất chức năng. Cài đặt chung vẫn ở tab “Cài đặt” bên phải (chưa tách thành hộp thoại riêng để không phá các luồng cài đặt theo job).

### Kiểm thử
- Test mới/cập nhật: chuyển test thuyết minh cũ sang SRT (`tests/test_srt_narration.py`, `tests/test_narration.py`, bỏ `tests/test_timeline_narration.py`), `startup_sweep`, cache hash, OCR direct seek, GUI sau khi xuất tự dọn preview.
- Kết quả chạy cuối: `compileall` thoát mã 0; `pytest -q -p no:cacheprovider tests` (chạy ngoài sandbox vì QtMultimedia crash `0xc0000008` trong sandbox): **340 passed in 198.10s**; `scripts/gui_smoke.py`: đạt, đã xem ảnh `caption-options.png`/`workbench-revised.png`.
- Chưa đo: thời gian xử lý end-to-end trên video 1 giờ sau tối ưu (cần chạy thật với AI33/dịch cloud có phí).


## Cỡ chữ phụ đề = cỡ chữ thật (EM) như Word/CapCut — 2026-12-16

- Phản hồi: chọn cỡ 60 nhưng chữ vẫn nhỏ. Kiểm tra: 3 bản sửa gần nhất được chèn lúc 10:42 sáng 16/12 và 15/12, **trước** bản sửa cỡ chữ đồng đều, nên file `captions.ass` vẫn là `\fs35/36/43`.
- Nguyên nhân thứ hai: `libass` hiểu `\fs` là chiều cao dòng (ascent + descent), nên `\fs60` chỉ vẽ ra chữ cỡ ~53 px (Arial) hoặc ~44 px (Segoe UI) so với cỡ 60 trong Word/CapCut.
- Sửa `core/region_subtitles.py`: cỡ người dùng chọn giờ là cỡ chữ thật; ghi `\fs = ascent + descent` của phông tại cỡ đó (Arial 60 → `\fs68`, Segoe UI 60 → `\fs81`). Đo bằng FFmpeg: chiều rộng chữ libass 442 px so với Pillow 60 px là 440 px (Arial), 444/444 (Segoe UI). Tính vừa vùng theo chiều cao dòng thật.
- Đo trên dữ liệu thật (cỡ 60, Arial): `6256c942a8` và `f0b42e0048` (vùng cao 13,5%) đạt cỡ 60 thật; `1b031e59b4` (12,4%) và `8bb48d7a1d` (12%) tự giảm còn ~56 và ~54 vì vùng chỉ vừa 1 dòng cỡ 60.
- Kiểm thử: `pytest tests/test_region_subtitles.py tests/test_channel_tag.py tests/test_automatic.py tests/test_srt_narration.py tests/test_import_narration.py -k "not drag and not gui"`: **62 passed**.


## Chèn phụ đề nhanh hơn: `libx264 -preset faster -crf 20` (bỏ `-tune animation`) — 2026-12-16

- Đo trên 60 s video 1080p thật (`1b031e59b4`, từ phút 10), cùng bộ lọc làm mờ vùng + chèn ASS. Máy đang có tải khác nên thời gian dao động; mỗi cấu hình chạy 3 lần:
  - Cũ `fast crf20 tune animation`: median **55,5 s**, 26,2 MB, SSIM so bản tham chiếu 23,78 dB.
  - **Mới `faster crf20`**: median **16,3 s** (nhanh hơn ~3,4×), **22,6 MB** (nhẹ hơn 14%), SSIM 23,33 dB (−0,45 dB, mắt thường không phân biệt).
  - `veryfast crf19/20 animation`: median ~31 s, nặng hoặc kém nét hơn.
  - Intel QSV `global_quality 21`: 30,6 s, 30,9 MB, SSIM 21,53 dB (mờ hơn). AMD AMF và NVENC không chạy được trên máy này (lỗi -22).
- Nguyên nhân chậm: `-tune animation` nhân đôi số khung tham chiếu, làm libx264 chậm rõ trên video dài.
- Sửa `core/video_encoder.py` (`CPU_X264_ARGS`) và `tests/test_video_encoder.py`. NVENC vẫn được ưu tiên nếu driver hỗ trợ.
- Kiểm thử: `pytest tests/test_video_encoder.py tests/test_region_subtitles.py tests/test_video_export.py tests/test_channel_tag.py -k "not drag and not gui"`: **32 passed**.


## Giữ lại phụ đề khi thêm thuyết minh + ghép nhanh không mã hóa lại (`-c:v copy`) — 2026-12-16

- Nguyên nhân: `core/timeline_narration.py:finish_timeline` (được `core/srt_narration.py:run_srt` gọi khi tạo thuyết minh AI33) ghép `source.mp4` chưa có phụ đề với `dubbed_audio.wav`, rồi gọi `prune_job_previews` xóa mất file `captions-*.preview.mkv` đã dựng trước đó và không gọi `reapply_visuals`.
- Cách sửa (lưu cục bộ, chưa push):
  - `core/region_subtitles.py`: bổ sung `has_active_visuals` và `_reusable_captioned_video`. Khi hình phụ đề/tagname (`source_hash`, `translation_hash`, thông số phụ đề, `channel_tag`) không đổi so với `region-subtitles/report.json` và file preview cũ còn nguyên vẹn, `run_region_subtitles` chỉ ghép lại luồng hình sẵn có (`-c:v copy`) với âm thanh mới trong vài giây thay vì mã hóa lại toàn bộ video.
  - `core/timeline_narration.py`, `core/remix.py`, `core/import_narration.py`: giữ nguyên file preview có phụ đề trước khi chạy `reapply_visuals` và tự động gọi `reapply_visuals` ngay sau khi tạo giọng AI33 / trộn lại / nhập file giọng ngoài (trừ khi đang ở bước `narration` của chế độ tự động vì bước `subtitles` sẽ chạy kế tiếp).
  - `tests/test_srt_narration.py`: bổ sung `test_adding_narration_preserves_existing_subtitles_via_fast_video_copy` xác minh giữ phụ đề và `video_encoder == "copy"`.
- Kiểm thử: `pytest -q -p no:cacheprovider tests/test_srt_narration.py tests/test_import_narration.py tests/test_region_subtitles.py -k "not drag and not gui"`: **41 passed**.


## Giảm số lần gọi API dịch ~8 lần (nhóm 40 đoạn/lượt) — 2026-12-17

- Phản hồi: dịch bằng Gemini API hay hết hạn mức. Task `c3d298ecdc` dừng với `provider_quota` (HTTP 429), đã dịch 2.400/2.490 đoạn.
- Nguyên nhân: hạn mức miễn phí tính theo số request/phút và /ngày; mặc định cũ 5 đoạn/request làm video ~1.400 đoạn tốn ~280 request.
- Sửa mặc định (lưu cục bộ, chưa push): `batch_size` 5→**40**, `max_words` 300→**3000**, `max_chars` 2000→**8000**, `max_request_chars` 16000→**32000**, `max_output_tokens` 4096→**8192** (`core/incremental_translation.py`, `app/views.py`, `app/desktop.py`, `app/cli.py`). Cache từng đoạn không phụ thuộc giới hạn nhóm nên phần đã dịch vẫn được dùng lại; phản hồi bị cắt vẫn tự chia đôi nhóm như trước.
- Đã cập nhật `.studio/settings.json` và áp dụng `change_translation_limits` cho job dừng `c3d298ecdc` (90 đoạn còn lại ≈ 3 request thay vì ~18). Không gọi API trong lượt này.
- Kiểm thử: `pytest tests/test_incremental_translation.py tests/test_translation_settings.py tests/test_translation_worker_progress.py tests/test_translation_quality.py tests/test_approximate_translation.py tests/test_segments_translation.py`: **61 passed**. Chưa đo trên API thật.


## Xem trước vùng che khi chọn “Dải đen trên / dưới” — 2026-12-17

- Yêu cầu: khi chọn kiểu che “Dải đen trên / dưới”, hiển thị trên video vùng sẽ bị che.
- `app/workbench.py` (`VideoPoster.setBandPreview`, `_paint_bands`): vẽ dải đen trên và dưới (đen mờ 85%, viền nét đứt cam, nhãn “Dải đen trên · 6%”, “Dải đen dưới · vùng đặt phụ đề · 14%”) cùng một câu phụ đề mẫu ở đúng cỡ chữ đã chọn (quy đổi từ 1080p theo khung đang hiển thị).
- `app/desktop.py` (`update_band_preview`): cập nhật ngay khi đổi kiểu che, chỉnh % dải trên/dưới hoặc cỡ chữ; tự chuyển khung hình sang ảnh tĩnh nếu video đang dừng; lấy câu mẫu từ bản dịch hiện có. Tắt khi chọn kiểu khác. Không đổi cách render thật.
- Kiểm thử: ảnh chụp offscreen trên khung hình thật của task `c3d298ecdc`; `pytest tests/test_gui.py tests/test_region_subtitles.py -k "gui or drag or band"`: **52 passed**; `scripts/gui_smoke.py`: đạt.

## Tối ưu giao diện: độ mượt, cột Xử lý, thư viện — 2026-12-19

- Yêu cầu: kiểm thử giao diện, chỉnh để chức năng rõ ràng, dễ dùng, mượt hơn. Đã commit sao lưu `aca04dd` trước khi sửa.
- Độ mượt (`app/desktop.py`, `app/views.py`): thư viện chỉ cập nhật dòng có thay đổi, giữ nguyên widget nút "…" thay vì dựng lại cả danh sách; menu "…" được tạo khi mở. Đo offscreen với 151 task: một task đổi trạng thái 213 ms → ~2,4 ms.
- Cột Xử lý (`app/workbench.py`, `app/theme.py`): 5 bước thành hàng nút số (✓ xong, ● đang chạy) + dòng "Bước n/5 · tên bước" kèm nhãn trạng thái; bỏ thẻ "TRẠNG THÁI" riêng (thẻ chỉ hiện khi có nút Tiếp tục/Tạm dừng/lỗi); trang bước chỉ cao theo nội dung; bỏ thanh cuộn ngang ở cột bên.
- Rõ ràng: thư viện có ảnh thu nhỏ (FFmpeg nền, lưu `thumb.jpg` trong workspace task) và ngày giờ tạo; bảng Lời thoại tự thu nhỏ khi task chưa có lời thoại và mở lại khi có; nút Xuất video có tooltip giải thích khi bị mờ; tách dòng nhãn "Cho phép dịch gần nghĩa" để không bị cắt; thư viện/cột phải rộng hơn mặc định.
- Kiểm thử (Linux offscreen, Python 3.13, PySide6 6.x): thêm `tests/test_ui_layout.py` (6 passed: nút chính hiện không cần cuộn ở 1366×768 và 1920×1080, thu/mở bảng Lời thoại, tooltip Xuất, cập nhật thư viện không dựng lại, menu tạo khi mở). Toàn bộ suite: 19 test lỗi giống hệt trước khi sửa, đều do môi trường Linux (thiếu phông Windows, model STT); chưa chạy trên Windows.

## Đóng gói Windows: PyInstaller + Inno Setup — 2026-12-19

- `utils/runtime.py`: một nơi quyết định lệnh chạy tiến trình con và thư mục dữ liệu. Bản nguồn vẫn dùng `.studio`/`output`; bản đóng gói dùng `AIVideoStudioWorker.exe -m <module>` (danh sách module cố định), `%LOCALAPPDATA%\AI Video Studio\data` và `Videos\AI Video Studio`.
- `packaging/`: spec PyInstaller (GUI không console + worker console chung một thư mục, kèm ffmpeg/ffprobe, OCR, Demucs, QtWebEngine), bộ cài Inno Setup theo người dùng, gom giấy phép, `build.ps1`, smoke test. Đã cài PyInstaller vào `.venv` và Inno Setup 6.7.3 (winget, phạm vi người dùng).
- Kết quả: `dist/AIVideoStudio-Setup-0.1.0.exe` 721.056.298 byte; thư mục ứng dụng ~2,0 GB. PyInstaller ~11 phút, Inno Setup ~1 phút.
- Kiểm thử mã nguồn: `pytest -q -p no:cacheprovider tests`: **350 passed in 141.73s**.
- Kiểm thử bản đóng gói (PATH chỉ có thư mục Windows): doctor, nhập video, STT model tiny trên CPU và `auto`, OCR tiếng Trung, Demucs liệt kê model, đọc keyring, phân tích metadata YouTube, worker WebEngine với Douyin: chạy được. Cài im lặng vào đường dẫn có dấu, smoke test trên bản đã cài, gỡ cài: đạt.
- Chưa kiểm thử: máy Windows khác/máy sạch; dịch và giọng AI33 qua API (có phí) từ bản đóng gói; tách nhạc Demucs thật (cần tải model); tải trọn video từ URL. Bộ cài chưa ký số nên SmartScreen có thể cảnh báo.
- Cần xem lại: phân tích một URL Douyin với ID không có thật vẫn trả về định dạng `web-*` thay vì báo lỗi (`workers/douyin_browser.py`, không sửa trong lượt này).
- `packaging/build.ps1` chưa chạy trọn một lượt; từng bước bên trong đã chạy riêng. Sau khi build chỉ bỏ một hidden import không tồn tại (`win32timezone`) khỏi spec.

## Bản đóng gói không nhận diện được lời thoại: hỏi và tải model STT — 2026-12-19

- Phản hồi: chạy thử bản cài 0.1.0 thì không nhận diện được lời thoại. Nhật ký task `de4879c92a`: `stt_model`, cấu hình `small`, `allow_model_download=False`. Workspace mới chưa có model và giao diện không hỏi tải; smoke test lần trước dùng model có sẵn nên không phát hiện.
- `core/stt_models.py` tìm model offline (đường dẫn, `models/` của workspace, cache Hugging Face). `app/stt_model_dialog.py` hỏi trước khi tải (large-v3-turbo ~1,6 GB, small ~0,5 GB hoặc chọn thư mục có sẵn) và hiện tiến độ thật. `workers/model_download.py` tải trong tiến trình riêng, kiểm tra ổ đĩa, giữ phần đã tải, chỉ công bố khi đủ file.
- Áp dụng khi tạo task, nhận diện, xử lý tự động và thử lại task lỗi (cập nhật model trong cấu hình task). Model đã chọn được nhớ ở `stt-model.json`.
- Sửa thêm `workers/process.py`: tiến trình con kết thúc trước khi gắn vào Job Object không còn bị báo lỗi `process_isolation` (tái hiện được bằng tiến trình kết thúc ngay).
- Kiểm thử: `pytest -q -p no:cacheprovider tests`: **357 passed in 128.86s**. Tải model được kiểm thử với máy chủ giả lập; trên Hugging Face thật mới đọc metadata, chưa tải trọn model.
- Bản `dist/AIVideoStudio-Setup-0.1.1.exe` (721.053.087 byte) tạo bằng trọn `packaging/build.ps1`, smoke test đạt. Worker đóng gói tải được model từ máy chủ giả lập và nhận diện 60 giây đầu của video bị lỗi bằng large-v3-turbo: 32 đoạn, ngôn ngữ `zh`, 7–12 giây. Chưa chạy bộ cài 0.1.1 để không đụng bản người dùng đang cài.

## Hỗ trợ macOS (2026-12-21)
- Sửa phần chỉ chạy trên Windows: tên worker không có `.exe`, thư mục dữ liệu/xuất theo nền tảng (`utils/runtime.py`), tìm phông trên macOS/Linux bằng Pillow và đổi Segoe UI sang Arial (`utils/subtitle_style.py`), phông giao diện và stylesheet theo nền tảng, gợi ý lệnh pip theo nền tảng, backend keyring theo nền tảng trong `studio.spec`.
- Đóng gói: `studio.spec` tạo `AIVideoStudio.app` (BUNDLE) trên macOS; `packaging/build_macos.sh`, `scripts/setup.sh`; `collect_licenses.py` và `smoke_packaged.py` chạy được cả hai nền tảng; smoke test kiểm tra bằng `otool` rằng ffmpeg đóng gói không còn liên kết tới Homebrew.
- CI: `.github/workflows/macos.yml` (macos-latest) chạy pytest và build + smoke `.app`, đính kèm zip.
- Kiểm thử trên Windows: `pytest -q -p no:cacheprovider`: **362 passed in 268.29s**.
- Kiểm thử trên macOS thật (GitHub Actions macos-latest, Apple Silicon, Python 3.11, nhánh `claude/macos-support`, run 50718791575): pytest đạt toàn bộ (lượt trước: 357 passed, 4 skipped, 1 failed, đã sửa); đóng gói `.app`, ký ad-hoc, smoke test (doctor, nhập video, worker, GUI mở 15 giây) đạt; zip ~588 MB.
- Lỗi đã gặp và sửa trên Mac: ffmpeg của Homebrew không có libass (bộ lọc `ass`) → dùng `ffmpeg-full`; PyInstaller gộp libavcodec của Homebrew với bản của PySide6 → ffmpeg được đóng gói sau bằng `dylibbundler` với thư mục lib riêng; test phông Windows (YaHei, SimSun) bỏ qua ngoài Windows; test GUI từng phụ thuộc vào việc Windows khóa file preview. Hạn chế đã biết: chưa notarize; khi đóng app buộc dừng, tiến trình con ffmpeg của worker có thể không bị dừng ngay trên macOS (Windows dùng taskkill /T); chưa dùng VideoToolbox.

## Giọng VieNeu TTS chạy trên máy (2026-12-21)
- Yêu cầu: thêm lựa chọn model VieNeu TTS cho lồng tiếng, làm trên máy, chưa tạo bản cài đặt mới.
- `storage/narration_settings.py`: dịch vụ `ai33` (mặc định, cấu hình cũ giữ nguyên) hoặc `vieneu` (giọng, thiết bị cpu/cuda/auto). `core/vieneu_narration.py`: cache từng câu theo văn bản + giọng, tăng tốc tối đa 1,3× bằng `atempo`, đặt mỗi câu đúng `start_ms`, câu vẫn dài được cộng chồng và đánh dấu trên đoạn, câu cuối vượt video thì dừng (không cắt lời); dùng chung `finish_timeline` (trộn nhạc, preview, artifacts). `workers/vieneu_tts.py`: tiến trình con nạp model một lần, ghi WAV 48 kHz từng câu; model lấy từ `models/vieneu` của workspace, `HF_HUB_OFFLINE=1` trừ khi người dùng cho phép tải. Giao diện: chọn dịch vụ giọng, giọng/thiết bị/ô cho phép tải model; tạo giọng, tự động, tiếp tục và khôi phục mã AI33 phân biệt theo dịch vụ. Extra `vieneu` trong pyproject.
- Kiểm thử: `pytest -q -p no:cacheprovider`: **372 passed in 143.62s**; thêm `tests/test_vieneu_narration.py` (10 test, worker chạy subprocess thật với gói `vieneu` giả) và 1 test GUI.
- Người dùng đồng ý: đã cài `vieneu` 3.9.0 và `torch 2.11.0+cu128`, `torchaudio`, `transformers 5.27.1` (driver chỉ hỗ trợ CUDA 12.8, PyTorch 2.15 CPU được thay); `pip check` sạch. Model ở `.studio/models/vieneu` (929 MB gồm file CPU/ONNX và GPU). Mặc định thiết bị `auto`: GPU nếu có, thiếu GPU/thiếu file model GPU/lỗi CUDA thì chuyển CPU.
- Chạy thật trên bản sao task `e057f9c3…` (video 17 phút, 376 câu, RTX 4050 Laptop): CPU lần đầu 1045 giây nhưng 127 câu đè nhau. Sau khi cắt khoảng lặng của model, cho trễ ≤300 ms và tăng tốc ≤1,4×: GPU 326,5 giây, 8 câu còn đè (đã đánh dấu), độ trễ trung bình 23 ms (p90 51 ms), tốc độ trung vị 1,2×. Hai câu mẫu nhận diện lại bằng Whisper đúng từng chữ. Lần chạy GPU đầu dừng vì câu cuối vượt cuối video: sửa bằng cách khớp câu cuối vào khung của nó, làm tròn tempo lên và bỏ qua phần đệm im lặng của ứng dụng.
- Kiểm thử: `pytest -q -p no:cacheprovider`: **384 passed, 1 skipped**. Chưa đóng gói VieNeu vào bản cài đặt; chưa commit.

## Xuất phụ đề .srt (2026-12-22)
- Yêu cầu: thêm chức năng xuất file .srt, không tạo bản cài đặt mới.
- `core/subtitle_export.py` ghi SRT UTF-8 (ghi nguyên tử, dùng lại `core/srt.py`), giữ nguyên thời gian, bỏ qua và đếm đoạn trống. Giao diện: nút **Xuất SRT** ở bảng Lời thoại và **Xuất phụ đề .srt** ở bước 5, chọn bản dịch hoặc lời gốc.
- Kiểm thử: `pytest -q -p no:cacheprovider tests`: **388 passed, 1 skipped in 291.90s**, gồm 4 test mới ở `tests/test_subtitle_export.py`. Đã xem ảnh chụp giao diện với dữ liệu mẫu. Chưa có song ngữ; chưa commit, chưa đóng gói.
- Bổ sung cho nhu cầu tạo giọng khi AI33 lỗi: luôn lấy bản dịch đã lưu kể cả khi task thất bại, không cần API key, báo số câu chồng thời gian. Test xác nhận file trùng khớp SRT gửi AI33 khi bản dịch đủ câu và không chồng thời gian. Chạy toàn bộ test (3 phần song song): **390 passed, 1 skipped**.

## Chọn AI33 hoặc VieNeu mỗi lần sinh giọng (2026-12-25)
- Yêu cầu: khi sinh giọng, người dùng chọn giữa AI33 và VieNeu.
- `app/voice_dialog.py`: hộp chọn dịch vụ + giọng (Voice ID AI33 / giọng, thiết bị VieNeu, ô cho phép tải model), báo thiếu key AI33. Hiện ở nút Sinh giọng, menu task và Xử lý tự động; hủy thì không chạy gì. Lựa chọn được lưu, `narration-settings.json` nhớ giọng của cả hai dịch vụ (`voices`, `load_voices`). CLI `narrate` thêm `--provider`, `--device`, `--allow-voice-model-download`; VieNeu không cần `--cloud-consent`.
- Kiểm thử: thêm test GUI (chọn VieNeu, nhớ cả hai giọng, hủy không xếp hàng) và test CLI. Toàn bộ suite: 390 passed, 1 skipped, 2 failed trong 893 giây (máy đang tải nặng); 2 test hẹn giờ `test_translation_worker_progress` chạy lại riêng thì đạt (5 passed), không liên quan file đã sửa.
