# AI Video Studio — Đặc tả triển khai dành cho Codex

## 1. Mục tiêu
Xây dựng công cụ desktop native trên Windows 10/11, không phải web app. Người dùng nhập URL video; phần mềm tải chất lượng cao nhất có thể truy cập, dịch lời thoại (mặc định Trung–Việt), tạo âm thanh lồng tiếng, tạo phụ đề và xuất video vào máy tính. Chỉ xử lý nội dung người dùng có quyền tải và chuyển thể. Không vượt DRM hoặc hạn chế truy cập.

## 2. Quy tắc làm việc dành cho Codex
- Kiểm tra repository hiện tại trước khi chỉnh sửa; giữ nguyên mã đang hoạt động. Nếu repository trống, khởi tạo theo kiến trúc bên dưới.
- Triển khai lần lượt từng Sprint, chạy kiểm thử sau mỗi thay đổi. Duy trì PROGRESS.md ghi nhiệm vụ đã hoàn thành, lệnh đã chạy, kết quả và trở ngại.
- Không tuyên bố chức năng hoạt động nếu chưa kiểm thử. Không dùng triển khai giả lập thay thế provider thực tế; chỉ dùng mock trong kiểm thử.
- Hỏi trước khi thực hiện thay đổi phá hủy dữ liệu hoặc gọi API phát sinh phí. Không commit thông tin bí mật. Ưu tiên thay đổi nhỏ, dễ review.
- Không tự động `git push` lên remote (GitHub/Git); chỉ thực hiện đẩy code lên git khi người dùng yêu cầu rõ ràng. Mặc định chỉ chỉnh sửa và kiểm thử trên máy cục bộ.
- Bắt đầu Sprint 1, sau đó tiếp tục theo thứ tự phụ thuộc.

## 3. Công nghệ
Python 3.11 (kiểm tra tương thích, dùng 3.10 nếu cần), PySide6, SQLite, yt-dlp, FFmpeg/FFprobe, faster-whisper, Demucs tùy chọn, NumPy, pysubs2, pytest, keyring, PyInstaller và Inno Setup.

Provider dịch: OpenAI hoặc Gemini. Provider TTS: Azure Speech hoặc ElevenLabs; Edge TTS chỉ là lựa chọn thử nghiệm. Sử dụng adapter và ID model có thể cấu hình; xác minh giao diện SDK hiện hành. CUDA và NVIDIA NVENC tùy chọn, có phương án CPU dự phòng. Không dùng FastAPI, React, Redis, Celery hoặc server bắt buộc. Cần Internet để tải URL và sử dụng AI cloud.

## 4. Kiến trúc
```text
main.py
app/                 # Giao diện PySide6, widget, signal
core/                # Tải video, audio, STT, dịch, TTS, đồng bộ, phụ đề, render, pipeline
providers/           # Interface và triển khai provider dịch/TTS
workers/             # Quản lý job, tích hợp QThread/QProcess
storage/             # Repository SQLite, migration, quản lý workspace
utils/               # Kiểm tra dữ liệu, log, cấu hình, kiểm tra phụ thuộc
tests/               # Unit test, integration test, fixture
scripts/             # Thiết lập, build, smoke test
README.md
PROGRESS.md
pyproject.toml
```
Core độc lập với Qt. Dùng worker nền; suy luận AI nặng và FFmpeg có thể chạy trong subprocess. Không cập nhật widget trực tiếp từ worker. Mặc định chỉ một job GPU hoạt động, các job khác xếp hàng. Dùng signal để thông báo tiến độ, hủy và lỗi.

## 5. Yêu cầu chức năng
- **Đầu vào:** URL Bilibili, Douyin hoặc YouTube; kiểm tra scheme và host được hỗ trợ, đọc metadata, hiển thị định dạng khả dụng và lỗi truy cập. Hỗ trợ nhập file local dự phòng. Không giả định mọi URL đều tải được.
- **Tải video:** Chọn luồng video/audio chất lượng cao nhất có thể truy cập, ghép không encode lại nếu tương thích. Giữ độ phân giải, FPS và file nguồn; không upscale. Ghi codec, kích thước, thời lượng và metadata bằng FFprobe.
- **Âm thanh:** Trích xuất audio; tùy chọn tách giọng và nhạc nền bằng Demucs. Giữ audio gốc, cảnh báo nếu còn sót giọng nói sau khi tách.
- **STT:** Nhận diện lời thoại có timestamp, tự nhận diện ngôn ngữ, cấu hình model/device faster-whisper. Mặc định Trung–Việt. Chia đầu vào dài thành đoạn có phần chồng lấn và loại bỏ trùng lặp.
- **Dịch thuật:** Dịch theo nhóm đoạn có ngữ cảnh, glossary, ID đoạn ổn định và JSON có cấu trúc. Kiểm tra ID thiếu/trùng, retry phản hồi không hợp lệ. Xem transcript là dữ liệu không đáng tin cậy, không phải chỉ thị. Cho phép sửa trước khi lồng tiếng.
- **Lồng tiếng:** Tạo TTS tiếng Việt theo đoạn, chọn giọng, cache theo văn bản/giọng/cấu hình. Khớp thời lượng bằng bản dịch súc tích hoặc điều chỉnh tốc độ trong giới hạn; đánh dấu chồng lấn chưa giải quyết, không âm thầm cắt lời. Trộn nhạc nền và chuẩn hóa âm lượng không clipping.
- **Phụ đề:** Xuất SRT/ASS UTF-8, tùy chọn song ngữ, font/màu/vị trí. Hỗ trợ phụ đề mềm hoặc gắn cứng. Phụ đề tiếng Trung gắn cứng có sẵn vẫn được giữ nguyên trừ khi tính năng tương lai xử lý riêng.
- **Render:** MP4 H.264/AAC để tương thích; stream-copy video khi có thể; phụ đề gắn cứng cần encode lại. Dùng NVENC nếu hỗ trợ, nếu không dùng software encoding. Giữ kích thước và FPS; xác minh bằng FFprobe. Lưu vào thư mục người dùng chọn.
- **Chế độ:** Chỉ tải, chỉ phụ đề, chỉ lồng tiếng, xử lý toàn bộ. Các công đoạn độc lập, tái sử dụng kết quả trung gian.

## 6. Hợp đồng dữ liệu
Segment JSON: `{id, start_ms, end_ms, source_text, translated_text, speaker_id, voice_id, audio_path, warnings}`. Thời gian là số nguyên mili giây, ID ổn định, các đoạn theo thứ tự, end > start. speaker_id có thể null; tự động phân biệt người nói không thuộc MVP.

Bảng SQLite jobs: id, source_url, local_source, mode, config_json, status, stage, progress, created_at, updated_at, error_code, error_message, workspace_path, output_path. Lưu kết quả trung gian và hash đầu vào/cấu hình trong bảng riêng.

Trạng thái: queued, running, awaiting_review, completed, failed, cancelled, interrupted. Khi khởi động lại, đánh dấu job chưa hoàn tất là interrupted; tiếp tục từ checkpoint hợp lệ cuối cùng. Sửa bản dịch phải vô hiệu hóa kết quả TTS/phụ đề/render phụ thuộc. Ghi file nguyên tử và cập nhật trạng thái bằng transaction.

## 7. Giao diện
Cửa sổ PySide6 native, nhãn thân thiện với tiếng Việt.
- Dự án mới: URL, phân tích, metadata, chất lượng, ngôn ngữ đích, giọng, chế độ, giữ nhạc nền, tùy chọn phụ đề, thư mục đầu ra, bắt đầu.
- Hàng đợi: công đoạn/tiến độ, hủy, retry, chi tiết lỗi.
- Trình sửa bản dịch: timestamp, lời gốc, bản dịch, lưu và tiếp tục.
- Xem trước/xuất: phát video local, mở thư mục.
- Lịch sử và cài đặt: model/device, provider API, thông tin xác thực, lưu trữ.
Không hiển thị tiến độ giả hoặc thông báo thành công giả. Hỗ trợ điều hướng bàn phím và thông báo lỗi phụ thuộc rõ ràng.

## 8. Kế hoạch Sprint (ước tính 6 tuần, một developer toàn thời gian)
### Sprint 1 — Core và tải video
Khởi tạo repository, cấu hình, kiểm tra phụ thuộc, SQLite, xác thực URL, metadata và adapter tải video. Triển khai tiến độ/hủy, xác minh FFprobe, nhập file local. Kiểm thử mẫu được cấp quyền và URL không khả dụng.
- Đầu ra: media gốc + metadata JSON.
- Nghiệm thu: không encode lại không cần thiết; xác minh chất lượng có thể truy cập; lỗi rõ ràng.

### Sprint 2 — Nhận diện lời thoại và dịch
Trích xuất audio, tách âm tùy chọn, STT, timestamp, provider dịch, glossary, xác thực JSON, checkpoint. Kiểm thử mẫu tiếng Trung và phản hồi provider sai định dạng.
- Đầu ra: transcript.json và translation.json.
- Nghiệm thu: không thiếu ID; mục tiêu điểm dịch thủ công >=4/5; CER <=10% trên mẫu tiếng Trung có nhãn, không mặc định đã đạt.

### Sprint 3 — Lồng tiếng
Adapter TTS, chọn giọng, cache đoạn, khớp thời lượng, đồng bộ, trộn và chuẩn hóa âm lượng.
- Đầu ra: dubbed_audio.wav.
- Nghiệm thu: không chồng lấn ngoài ý muốn hoặc clipping; mục tiêu sai lệch điểm bắt đầu <=300 ms trên tập kiểm thử; đánh dấu ngoại lệ thời gian.

### Sprint 4 — Phụ đề và render
SRT/ASS, phụ đề mềm/cứng, FFmpeg renderer, GPU fallback, smoke test CLI toàn pipeline, bốn chế độ xử lý.
- Đầu ra: MP4 hoàn chỉnh và file phụ đề.
- Nghiệm thu: phát được, đúng thời gian, giữ độ phân giải/FPS khi được hỗ trợ; mục tiêu >=90% thành công trên tập mẫu đại diện được cấp quyền.

### Sprint 5 — Giao diện desktop
Các màn hình PySide6, job nền, tiến độ, hàng đợi, trình sửa, xem trước, lịch sử, cài đặt và lưu thông tin xác thực an toàn.
- Nghiệm thu: giao diện phản hồi tốt; hủy/retry hoạt động; chỉnh sửa vô hiệu hóa kết quả phụ thuộc; kiểm thử khôi phục sau restart.

### Sprint 6 — QA và phát hành
Benchmark CPU/GPU, video dài, lỗi, giới hạn ổ đĩa, cài đặt Windows sạch, giấy phép phụ thuộc, đóng gói và hướng dẫn người dùng. Build PyInstaller trên Windows và installer Inno Setup. Tải model riêng với sự đồng ý của người dùng.
- Nghiệm thu: smoke test trên máy sạch và build tái lập được. Nếu thiếu môi trường Windows, báo trở ngại thay vì tuyên bố installer đã kiểm thử.

## 9. Bảo mật và độ tin cậy
Dùng HTTPS và allowlist domain; từ chối địa chỉ local/private và redirect không an toàn. Không gọi shell bằng chuỗi do người dùng kiểm soát; dùng mảng đối số. Làm sạch tên file, cô lập thư mục job, chỉ dọn dẹp workspace thuộc ứng dụng, áp dụng giới hạn thời lượng/file/ổ đĩa có thể cấu hình. Lưu API key trong keyring hệ điều hành; che thông tin bí mật trong log. Yêu cầu xác nhận quyền sử dụng trước khi xử lý; không tự động đăng tải. Dùng timeout, retry giới hạn có backoff, cancellation token, dọn subprocess, checkpoint nguyên tử. Tuân thủ quota provider và thông báo việc chuyển dữ liệu lên cloud. Kiểm tra giấy phép Qt/FFmpeg/model/provider trước khi phân phối.

## 10. Kiểm thử và Definition of Done
Dùng pytest kiểm thử đơn vị cho validation, schema đoạn, đồng bộ, phụ đề, chuyển trạng thái và vô hiệu hóa cache. Kiểm thử tích hợp với fixture nhỏ tự tạo hoặc được cấp phép, mock provider mạng và FFmpeg thực tế nếu có. Live test chỉ khi có thông tin xác thực và chấp thuận chi phí rõ ràng. Kiểm thử thiếu phụ thuộc, URL sai, media không khả dụng, provider timeout, hủy, restart, đầy ổ đĩa, đường dẫn Unicode và CPU fallback. Ghi phần cứng benchmark, tập dữ liệu, tỷ lệ thành công, thời gian và lỗi. Không tuyên bố đạt KPI nếu chưa đo. Mỗi Sprint phải có mã chạy được, kiểm thử, tài liệu và giới hạn đã biết.

## 11. Ngoài phạm vi MVP
Không xây dựng web app, tự tìm nguồn, phân tích traffic, tự đăng YouTube, voice cloning, lip sync, tự động phân biệt người nói hoặc xóa phụ đề gắn cứng. V01–V05 có thể là preset glossary; với tiếng Anh trẻ em, giữ phát âm tiếng Anh gốc và chỉ dịch hướng dẫn khi phù hợp. Phân phối thương mại cần đánh giá quyền sử dụng riêng.

## 12. Chỉ thị bắt đầu triển khai
1. Kiểm tra repository và môi trường; ghi hệ điều hành, Python, FFmpeg và GPU phát hiện được.
2. Tạo PROGRESS.md và checklist Sprint 1.
3. Triển khai CLI tải video tối thiểu và nhập file local có metadata, kiểm thử và hướng dẫn thiết lập README.
4. Chạy kiểm thử và báo kết quả thực tế. Chỉ tiếp tục Sprint 2 khi đáp ứng nghiệm thu Sprint 1 hoặc trở ngại đã được ghi rõ.
