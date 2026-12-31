# AI Video Studio — Desktop Windows

## Xử lý tự động trên video đã nhập

Mở lại app sau cập nhật. Bạn **nhập/tải video thủ công** bằng Thêm video và Tải / nhập video. Chọn task đã nhập, cấu hình provider dịch, API key, Voice ID và key AI33 trong Cài đặt. Trong **Phụ đề tiếng Việt**, chọn phông chữ, cỡ chữ và màu chữ; chọn cách chèn phụ đề ở bảng Xử lý rồi bấm **Xử lý tự động…**. Hộp xác nhận nêu chi phí dịch và AI33. Tất cả bước xử lý dùng chung một task.

Nút **Xử lý tự động…** được ghim ngay đầu bảng Xử lý bên phải, không cuộn theo các tùy chọn phụ đề. Với video mới chỉ đang xem trước, nút hiện mờ: xác nhận quyền sử dụng và bấm **Tải / nhập video** trước. Khi nhập xong trên cùng task, nút tự động được bật. Mỗi lần mở app mặc định bắt đầu bằng tải/nhập, không tự khôi phục chế độ nhận diện/dịch của phiên trước.

Luồng tự động: **nhận diện + OCR → dịch → tạo giọng AI33 từ SRT → ghép âm → chèn phụ đề**. App dừng ở **Bản sửa**, không tự nhập/tải và không tự xuất MP4. Bạn xem/nghe Bản sửa rồi bấm **Xuất video…** và chọn nơi lưu. Giọng và mức âm nền lấy từ cài đặt hiện tại. Vùng phụ đề có thể tự chọn theo OCR, dùng dải đen dưới hoặc tắt. Thiếu bằng chứng OCR, app dùng dải đen dưới 24% và ghi lý do; có thể tăng lên 30% cho câu dài.

**Kiểu/cỡ chữ trong xử lý tự động:** app đo chiều cao từng dòng và so khớp hình chữ trên tối đa 12 mẫu OCR đáng tin cậy với các phông Trung có sẵn trên máy. Khi ít nhất ba mẫu rõ đồng thuận, phụ đề Việt dùng phông/cỡ ước lượng theo bản gốc; phông thiếu ký tự Việt được thay bằng phông Việt cùng kiểu. Đây là ước lượng từ ảnh, không phải đọc được chính xác tên phông thiết kế. Không đủ bằng chứng hoặc cỡ ngoài 24–96 sẽ dùng phông/cỡ bạn chọn làm dự phòng và ghi lý do trong `automatic-subtitles.json`. Màu vẫn theo lựa chọn người dùng. Bản dịch dài vẫn tự xuống dòng/giảm cỡ để vừa vùng; có thể chỉnh thủ công sau khi xem Bản sửa. Không tải model mới hay gọi API để đo chữ.

Kết quả còn hợp lệ được dùng lại trên cùng task. Khi dừng hoặc gián đoạn, bấm **Tiếp tục xử lý tự động**. Mã AI33/checkpoint được giữ, không tự gửi lại khi trạng thái lần gửi trước chưa rõ. Đổi bản dịch sau khi đã gửi/tạo giọng cần xác nhận phí SRT mới. Phông/cỡ/màu áp dụng cho cả chèn phụ đề thủ công và tự động; thay định dạng rồi Áp dụng để tạo Bản sửa mới. Cỡ chữ tính trên khung tham chiếu 1080p, tự xuống dòng và có thể giảm để vừa vùng, tối thiểu 24; nếu vẫn không vừa, app yêu cầu chỉnh vùng/nội dung.

Không cần duyệt giữa các bước trong trường hợp bình thường; câu gần nghĩa vẫn được dùng và đánh dấu trong bản dịch. Nếu hoàn toàn chưa rõ lời gốc, thiếu dữ liệu, phụ đề không vừa hoặc provider báo lỗi, app dừng để sửa thay vì tự bịa/cắt nội dung. Sau khi sửa, lưu rồi tiếp tục tự động. App không tự chạy lại task sau restart. `automatic-report.json` và `automatic-subtitles.json` lưu kết quả/lựa chọn trong workspace. Luồng đã kiểm thử với media/FFmpeg thật và provider mock; chưa gọi dịch/AI33 thật cho lượt triển khai tính năng này.

## Tổng quan

Công cụ desktop Windows có **giao diện native PySide6 và CLI Python**. Có tải/nhập video, trích xuất audio, nhận diện faster-whisper, dịch OpenAI/Gemini, sửa bản dịch và tạo giọng AI33 qua một SRT có timestamp. Bản sửa ghép video nguồn với thuyết minh, giữ âm thanh gốc hoặc nhạc tách và chuẩn hóa âm lượng; có nút xuất MP4 H.264/AAC và chèn phụ đề Việt gắn cứng trong vùng người dùng chọn. Core độc lập Qt. Chỉ dùng nội dung có quyền tải và chuyển thể; không vượt DRM hoặc hạn chế truy cập. Phụ đề mềm và tùy chọn render nâng cao chưa hoàn tất.

## Mở giao diện

**Bố cục gọn:** thanh trên có **Thêm video** (mũi tên bên cạnh để nhập URL), **Bố cục** và **Xuất video**. Video ở giữa; bảng **Lời thoại** mở mặc định phía dưới, có thể chuyển sang Timeline. Dùng Phát và lựa chọn Bản gốc/Bản sửa ngay dưới/trên video. Bảng Xử lý chỉ hiện bước đang dùng; **Phụ đề tiếng Việt** chứa chọn vùng/làm mờ/chèn chữ, còn **Thao tác khác** chứa nhận diện lại, trộn lại âm thanh và mở thư mục. Menu **Bố cục** cho ẩn/hiện thư viện hoặc bảng xử lý trên cửa sổ nhỏ. Cài đặt provider/model/giọng vẫn ở nút Cài đặt, không thay cấu hình hay dữ liệu hiện có.

**Dịch sát nghĩa và duyệt lời gốc:** chất lượng bản dịch phụ thuộc lời nhận diện. Trong Cài đặt, chọn model STT mạnh hơn tiny; trên máy hiện tại đã tải `large-v3-turbo`, dùng CPU int8, ngôn ngữ `zh` cho video Trung. Nhận diện local có thể chậm hơn tiny. Task đã có kết quả có nút **Nhận diện lại lời gốc…**: giữ nguyên task, sao lưu bản dịch/giọng/Bản sửa trước khi nhận diện lại. Khi lời gốc mới xong, kết quả phụ thuộc cũ bị vô hiệu hóa. Có thể sửa trực tiếp cột **Lời gốc** ở bước nhận diện rồi lưu trước khi dịch.

**Dịch gần nghĩa khi nhận diện chưa rõ:** trong **Cài đặt → Dịch thuật**, tùy chọn **Cho phép dịch gần nghĩa khi lời gốc chưa rõ** mặc định bật cho lượt dịch mới. AI được phép suy ra cách hiểu hợp lý từ các câu trước/sau, lỗi đồng âm và glossary; có thể dùng cách nói khái quát cho chi tiết nhỏ chưa chắc nếu vẫn đủ căn cứ về ý chính. Không được tự bịa tên, số, quan hệ, phủ định hoặc sự kiện. Tắt tùy chọn để dùng chế độ nghiêm ngặt. Chế độ mới áp dụng khi bắt đầu dịch/dịch lại, không tự thay bản dịch cũ hay đổi lượt đang tiếp tục.

Câu dịch gần nghĩa có **chữ màu vàng**, tooltip và số lượng trong bảng Lời thoại. Thông tin này nằm trong warnings, được giữ qua chia câu/cache/dừng rồi tiếp tục; không chèn nhãn vào lời đọc hoặc phụ đề. Câu có bản dịch gần nghĩa đầy đủ vẫn được tạo giọng/chèn chữ; hộp xác nhận tạo giọng nhắc số câu cần kiểm tra. Nếu hoàn toàn không suy ra được hành động/ý nghĩa, AI vẫn đánh dấu không rõ để sửa thay vì tạo câu tùy tiện. CLI: `process ... --uncertainty-mode approximate` (mặc định), hoặc `--uncertainty-mode strict`. Không có lượt gọi API bổ sung chỉ để bật chế độ này; vẫn cần xác nhận cloud/chi phí khi bắt đầu dịch.

Dịch sử dụng các câu trước/sau, bản dịch trước đó và glossary, giữ ID và các chi tiết như phủ định, quan hệ nhân vật, số liệu. Ngữ cảnh cũng nằm trong giới hạn yêu cầu; kết quả vẫn lưu và hiển thị theo từng nhóm để tiếp tục sau lỗi. Đổi lời gốc làm mất hiệu lực cache dịch theo ngữ cảnh. Những câu không đủ dữ kiện được đánh dấu `[không rõ lời gốc]`; cần sửa trước khi tạo giọng. Cảnh báo STT không phát hiện được mọi lỗi đồng âm, nên vẫn cần nghe đối chiếu và duyệt. Không cam kết mọi bản dịch tự động đều chính xác.

**Bấm dịch một lần đến hết:** giới hạn số câu/từ/ký tự/token chỉ giới hạn từng yêu cầu, không giới hạn tổng video. App tự chuyển nhóm, lưu/hiện kết quả liên tục; nếu phản hồi chạm giới hạn đầu ra, tự chia nhỏ kể cả một câu dài, rồi ghép lại đúng ID/timestamp. Khi bị HTTP 429 tạm thời, app chờ theo `Retry-After`/`retryDelay`, hoặc tăng dần từ 30 đến 300 giây, hiện đếm ngược và tiếp tục trên cùng task. Có thể hủy trong khi chờ. Mỗi nhóm chờ tối đa 8 lượt và tổng không quá 30 phút; nếu vẫn bị chặn, dừng có checkpoint để tiếp tục sau. Quota ngày đã hết, hạn mức bằng 0, thiếu tín dụng hoặc key/quyền truy cập sai vẫn cần xử lý tài khoản, app không vượt quota hay tự bật billing. Đóng/mở app rồi Tiếp tục sẽ bỏ qua câu/mảnh câu đã dịch; không tự chạy API sau restart.

**Nhận diện / dịch lại:** chọn video → **Xử lý → Thao tác khác → Nhận diện lại lời gốc…**. Thao tác này chạy STT mới kể cả khi giữ cùng model; sau khi xong, kiểm tra/sửa lời gốc rồi bấm **Dịch sang tiếng Việt…**. Nếu lời gốc đã đúng và chỉ muốn dịch mới, chọn **Dịch lại toàn bộ lời thoại…**, đọc và xác nhận chi phí API. Bản dịch cũ được sao lưu trong `translation-history` của workspace task; kết quả giọng/Bản sửa phụ thuộc bị vô hiệu hóa và cần tạo lại. Dịch lại dùng lượt cache mới; dừng rồi **Tiếp tục dịch phần còn lại** vẫn giữ các câu đã hoàn thành trong lượt đó. Không tạo task mới. Khi bị chặn do `[không rõ lời gốc]`, bảng **Thao tác khác** tự mở; cũng có thể nghe đối chiếu, sửa ô Bản dịch và lưu mà không dịch lại toàn bộ.

**Nhận diện kết hợp OCR local:** trong **Cài đặt → Nhận diện giọng nói**, bật **Đối chiếu phụ đề Trung trên video (OCR local)**. Nếu đã cài đủ model, tùy chọn mặc định bật. Khi bắt đầu nhận diện, app nghe bằng Whisper rồi đọc chữ ở dải dưới video, kiểm tra nhiều khung hình và đối chiếu chữ/phiên âm trước khi chuyển sang dịch. OCR hỗ trợ hai dòng phụ đề gần nhau, mở rộng dải ngang để giảm cắt mất đầu câu. Các mảnh STT cùng một phụ đề được ghép để tránh lặp câu, giữ ID đầu tiên và khoảng thời gian bao trùm. Chữ trên hình không liên quan hoặc không ổn định không được tự dùng thay lời thoại. Phần thoại đầu/cuối chưa được OCR bao phủ được giữ lại và đánh dấu cần đối chiếu, không âm thầm xóa.

OCR chạy trên máy, không dùng key/credits Gemini hay AI33 và không tự tải model trong lúc xử lý. Máy mới cần được cho phép trước khi cài `.venv\Scripts\python.exe -m pip install -e ".[ocr]"`; extra này kèm RapidOCR 3.10.0, ONNX Runtime và từ điển phiên âm. CLI có `process ... --ocr-subtitles`. Video cần phụ đề Trung đủ rõ ở dải dưới; nếu không có hoặc nằm ở vị trí khác thì tắt tùy chọn và kiểm tra STT bằng âm thanh. Đây là đối chiếu nhận diện, khác với chọn vùng che/chèn phụ đề Việt. Kết quả trước/sau và các trường hợp chưa đủ bằng chứng lưu trong `ocr-report.json` của workspace; cache nằm ở `ocr-frames`. Một lượt thao tác bao gồm cả nghe và đọc hình, chưa bảo đảm mọi câu đúng tuyệt đối.

Ngày 04/12/2026 đã chạy Gemini thật theo chấp thuận của người dùng cho hai video hiện có, sau đó đối chiếu và sửa thủ công các lỗi nguồn/dịch rõ ràng bằng phụ đề gốc. Hai task `bb5009b87d…` (11 đoạn) và `d2c6d239d3…` (66 đoạn) đang chờ duyệt bản mới. Bản decoder và Gemini ban đầu còn ở `.studio/translation-repair`; bản dịch, giọng và preview cũ còn trong `translation-history` của từng task. Chưa tạo lại giọng AI33 hoặc xuất lại video. Mở lại ứng dụng, chọn task, kiểm tra tab **Lời thoại** rồi duyệt trước khi tạo giọng mới.

**Dải đen trên/dưới như video thuyết minh:** chọn task → mở **Phụ đề tiếng Việt** → **Che chữ gốc → Dải đen trên / dưới**. Chỉnh độ cao dải trên (0–40%) và dải dưới (8–40%), cỡ chữ rồi bấm **Áp dụng dải đen và phụ đề**. App phủ đen kín theo chiều ngang trên hình gốc, tự đặt phụ đề Việt trong dải dưới; không cần kéo chọn vùng. Giữ nguyên chiều rộng/chiều cao/FPS/thời gian/âm thanh, không scale hay cắt khung. Nếu câu không vừa, tăng dải dưới hoặc giảm cỡ chữ. Khi xong chọn Bản sửa rồi Xuất video.

**Che chữ theo vùng tự chọn:** trong cùng mục Che chữ gốc, hai lựa chọn **Làm mờ / Phủ đen** vẫn cho kéo tạo vùng bất kỳ. Bấm **1. Kéo chọn vùng trên video**, kéo chuột trên hình để tạo khung, chỉnh cỡ chữ rồi bấm **2. Áp dụng phụ đề**. Riêng mục **Cắt hình thật · nâng cao** là thao tác cắt bỏ pixel, giảm chiều cao video; dùng khi thực sự muốn thay kích thước, khác với chế độ dải đen giữ khung phía trên. Đường nét đứt chỉ hiện cho cắt thật khi chọn vùng. Xử lý local trên cùng task, không gọi AI.

Chữ Việt trắng đậm có viền đen, căn trong vùng chọn và theo timestamp bản dịch. Chữ tự xuống tối đa ba dòng, giảm cỡ có giới hạn; câu không vừa sẽ báo ID để rút gọn hoặc tăng vùng. Vùng được làm mờ bằng Gaussian blur hoặc phủ đen kín suốt video. Crop cắt thật phần hình trên/dưới, giảm chiều cao đầu ra, giữ chiều rộng/FPS/thời lượng và âm thanh; không kéo giãn hoặc upscale. Vùng chữ tính lại theo phần hình còn lại. Nếu crop loại bỏ hết vùng chọn thì cần chọn lại vùng; câu quá dài vẫn báo lỗi thay vì cắt chữ. Đây là vùng cố định do bạn chọn; nếu chữ gốc đổi vị trí giữa video, cần kiểm tra lại toàn bộ. Không dùng AI/OCR hoặc tải model cho thao tác này.

**Khôi phục hình gốc** bỏ phụ đề thêm, vùng che và crop, vẫn giữ âm thuyết minh đã trộn. Mỗi lần áp dụng lưu Bản sửa mới, giữ file cũ và video nguồn; hủy/lỗi không làm mất preview trước đó. Có thể dùng trước khi tạo giọng (khi đó giữ âm nguồn). Trộn lại âm thanh hoặc nhập file giọng mới giữ tùy chọn che/crop/phụ đề đang bật; khi tạo lại giọng AI33 cần áp dụng lại phụ đề. Font, kiểu che, mức mờ, crop và vùng đã áp dụng được lưu trong task. Cấu hình cũ mặc định Làm mờ/không crop. Khi cột công cụ dài có thể cuộn; Esc thoát chế độ chọn vùng. Cài mới cần extra desktop hoặc render (pysubs2, Pillow), FFmpeg có libass và Segoe UI Bold của Windows.

Trên máy phát triển hiện tại, dependencies đã cài trong `.venv`. Nhấp đúp **`launch.bat`** hoặc mở PowerShell:

```powershell
cd ToolVIdeoAI
.\.venv\Scripts\python.exe main.py gui
```

Chạy `main.py` không đối số cũng mở giao diện. Cài đặt mới: cài extra `.[desktop,speech,translation,test]`. Không cần trình duyệt hoặc server.

1. **Bố cục biên tập:** thư viện video bên trái, khung xem lớn ở giữa, công cụ bên phải. Phía dưới trải ngang có hai chế độ **Timeline / Lời thoại**. Kéo vách ngăn để chia diện tích; nút Thư viện/Công cụ bật tắt từng cột.
2. **Thêm video:** bấm **+ Thêm video** để chọn file; **Nhập URL** mở thanh đường dẫn thu gọn. File local mở ảnh xem trước bằng FFmpeg nền và đọc thời lượng bằng FFprobe nền, không tự tạo task hoặc chạy AI. Chọn bước/thư mục ở cột phải, xác nhận quyền sử dụng/cloud nếu cần rồi bắt đầu. Video URL hiện sau khi tải/nhập hoàn tất. Thêm file khác không làm mất chỉnh sửa đã lưu của task cũ.
3. **Chọn task:** bấm một dòng bên trái để đồng bộ video, lời thoại và công cụ sang đúng task. Tên và trạng thái gộp gọn trong dòng; menu **…** có đổi tên, lưu trữ, giới hạn và các thao tác phụ. Lưu trữ không xóa dữ liệu, có thể khôi phục bằng bộ lọc Đã lưu trữ. Các task cũ không tự gộp/xóa.
4. **Xử lý ở cột phải:** nhận diện → dịch → giọng AI33 dùng cùng một task. Các bước nhận diện/dịch đã qua được thu gọn; nút nghe Bản sửa là thao tác chính khi đã có kết quả, tạo lại giọng là thao tác phụ. Task chỉ tải có thể chuyển sang nhận diện bằng nút bước 1, giữ nguồn đã nhập. Bước dịch dùng lại transcript; giọng đọc dùng bản dịch hoàn chỉnh. Tiếp tục/tạm dừng/lỗi nằm cùng cột. Các thao tác cloud vẫn cần key và xác nhận chi phí; không tự gọi cloud khi chọn task/xem video.
5. **Timeline và sửa lời:** Timeline có track V1 video, S1 lời thoại/bản dịch và A1 giọng theo từng đoạn đã tạo. Bấm để tua/chọn đoạn, bấm đúp hoặc Enter để mở đoạn trong tab Lời thoại. Mũi tên trái/phải tua 1 giây, Home/End tới đầu/cuối, Space phát/tạm dừng khi timeline có focus. Thu phóng và Vừa khung giúp xem video dài. Track giọng chỉ hiện khi có báo cáo căn thời gian khớp bản dịch và Bản sửa hợp lệ. Tab Lời thoại hiển thị bảng timestamp/lời gốc/bản dịch và nút lưu/duyệt. Có thể sửa bản dịch đã hoàn tất hoặc task TTS bị dừng; lưu thay đổi vô hiệu hóa giọng/Bản sửa cũ để không phát nhầm. Chỉnh sửa được lưu trước khi chuyển task/thêm file/đóng ứng dụng. Chọn **Bản gốc / Bản sửa** trên khung xem để so sánh. Bản sửa dùng thuyết minh mới, thêm nhạc đã tách nếu bật Giữ nhạc nền.
6. **Cài đặt cùng cửa sổ:** bấm Cài đặt ở đầu cột phải, chọn Dịch thuật / Nhận diện giọng nói / Nâng cao / Giọng đọc từ danh sách. Khung xem và timeline vẫn giữ nguyên. Bấm Xử lý để quay lại công cụ. STT mặc định small/CPU; máy phát triển đã có tiny local. Chỉ tải model nếu bạn cho phép. Cửa sổ dưới 1100 px tự thu thư viện; bấm Thư viện để mở lại. Timeline dùng để xem/chọn/tua theo kết quả hiện có; chưa có kéo cắt/ghép clip hoặc đổi timestamp bằng chuột.

API key không ghi vào JSON/SQLite/log. Cài đặt lưu ở `.studio/settings.json`, job lưu ở SQLite. Quyền sử dụng/cloud/tải model không được tự bật sau khi mở lại. Khi đóng ứng dụng có job chạy, ứng dụng yêu cầu hủy nội bộ và chờ dọn subprocess trước khi đóng. Job chưa xong từ lần crash được đánh dấu gián đoạn, cần chọn tiếp tục; không tự phát sinh phí sau restart.

### Giọng VieNeu TTS (chạy trên máy)

Mỗi lần bấm **Sinh giọng…** (hoặc mục Sinh giọng thuyết minh trong menu task, hay **Xử lý tự động…**), app hỏi dùng **AI33** (cloud, tính credits) hay **VieNeu TTS** (trên máy, miễn phí), kèm giọng của từng dịch vụ (25 giọng có sẵn của VieNeu‑TTS v3 Turbo) và thiết bị. Lựa chọn và giọng của cả hai dịch vụ được nhớ cho lần sau; **Cài đặt → Giọng đọc** đặt giá trị chọn sẵn. CLI: `narrate <job> --provider vieneu [--voice-id "Mai Anh"] [--device auto]`, AI33 vẫn cần `--cloud-consent`. VieNeu đọc từng câu trên máy, không gửi bản dịch lên cloud và không tính phí. Khoảng lặng thừa đầu/cuối mỗi câu được cắt. Mỗi câu bắt đầu tại `start_ms`, trễ tối đa 300 ms nếu câu trước chưa dứt; câu dài hơn khoảng thời gian được tăng tốc tối đa 1,4×, nếu vẫn dài thì đoạn đó được đánh dấu "lấn sang câu sau" để rút gọn. Câu cuối vượt cuối video làm task dừng, không cắt lời. Câu không đổi được dùng lại khi tạo lại giọng (`vieneu-narration/clips` trong workspace task).

Cài thư viện: `.venv\Scripts\python.exe -m pip install -e ".[vieneu]"`. Model (~1 GB, Hugging Face `pnnbao-ump/VieNeu-TTS-v3-Turbo`) chỉ được tải khi tích **Cho phép tải model VieNeu lần này**, và nằm trong `models/vieneu` của thư mục dữ liệu. Mặc định **Tự động**: dùng GPU NVIDIA (PyTorch CUDA) nếu có, không có GPU, thiếu file model GPU hoặc CUDA lỗi thì tự chuyển sang CPU (ONNX Runtime) và ghi cảnh báo. Máy này dùng `torch 2.11.0+cu128` (driver hỗ trợ CUDA 12.8), cài bằng `pip install torch==2.11.0+cu128 torchaudio==2.11.0+cu128 transformers --extra-index-url https://download.pytorch.org/whl/cu128`. Bản cài đặt `.exe` hiện tại chưa kèm VieNeu.

## Ghép file thuyết minh có sẵn

Chọn video trong thư viện → **Thêm file thuyết minh…** trong bảng Xử lý → chọn WAV, MP3, M4A hoặc định dạng âm thanh FFmpeg đọc được. Nếu là video mới, chọn **Chỉ tải / nhập video gốc**, xác nhận quyền sử dụng và nhập xong trước; không cần nhận diện/dịch. Không cần API key hoặc tạo giọng AI33.

File bắt đầu ở **00:00**, giữ nguyên nhịp đã có, không tự căn từng câu theo lời thoại. File ngắn được đệm im lặng đến hết video; phần dài hơn chỉ bỏ khi đã xác minh gần như im lặng, còn tiếng thì báo lỗi để bạn chỉnh file, không âm thầm cắt lời. File người dùng chọn được sao chép vào workspace, không sửa bản gốc. Dùng tùy chọn Giữ âm nền/mức giảm âm trong Cài đặt → Giọng đọc; khi ghép file, nền lấy từ video gốc và giữ nhỏ cố định, không chạy Demucs.

Khi xong app tự mở **Bản sửa**. Có thể Phát để nghe, Trộn lại âm thanh hoặc **Xuất video…**. Timeline hiển thị file trên hàng A1. WAV xuất ở `audio`, Bản sửa ở `previews`, MP4 ở `videos`; vẫn cùng một task. Nếu đã chèn phụ đề, app dựng lại phụ đề với âm mới. Lỗi/hủy trước khi công bố giữ Bản sửa cũ; file và cache cũ vẫn còn.

## Xuất video MP4

Các file mới được chia trong thư mục kết quả đã chọn:

```text
output/
  transcripts/   Lời gốc, bản dịch JSON, bản dịch tạm, SRT thuyết minh
  audio/         Giọng đọc WAV, âm thanh đã trộn, báo cáo âm thanh
  videos/        Video MP4 xuất cuối cùng
  previews/      Video Bản sửa để xem trước
  seo/           Bộ nội dung SEO YouTube (.youtube-seo.txt)
```

### Xuất phụ đề .srt

Mở task có lời thoại → bấm **Xuất SRT** ở đầu bảng Lời thoại, hoặc **Xuất phụ đề .srt** ở bước 5 → chọn **Phụ đề bản dịch** hoặc **Phụ đề lời gốc** → chọn nơi lưu. Mặc định lưu trong thư mục `transcripts` với tên `…_ban_dich.srt` / `…_loi_goc.srt`. Chữ đang sửa được lưu trước khi xuất; đoạn chưa có nội dung được bỏ qua và báo số lượng. Bước này chạy trên máy, không gọi AI. File thuyết minh `JOB_ID.narration.srt` không bị thay đổi.

**Dùng để tạo giọng khi AI33 lỗi:** không cần API key; xuất được cả khi bước tạo giọng thất bại. Khi bản dịch đủ câu và không chồng thời gian, nội dung **Phụ đề bản dịch** giống hệt SRT app gửi AI33. Đưa file này vào công cụ tạo giọng khác, rồi dùng **Thêm file thuyết minh…** để ghép audio nhận về vào video.

### Tạo SEO YouTube (Tiêu đề, Mô tả, Mốc thời gian, Hashtag & Tags)

Chọn task video → bấm **SEO YouTube…** trên thanh công cụ phía trên. Ứng dụng tự đọc lời thoại đã dịch (hoặc lời gốc), tự nhận diện định dạng **Video dài (16:9)** hoặc **YouTube Shorts** và hỗ trợ 2 chế độ:

- **Tạo SEO bằng AI…**: gọi 1 yêu cầu có cấu trúc qua Gemini/OpenAI đã lưu trong **Cài đặt → Dịch thuật** (hỏi xác nhận chi phí trước khi gửi), sinh 4 gợi ý Tiêu đề, 2 dòng mở đầu + Mô tả hoàn chỉnh, Mốc thời gian (Chapters `00:00`… cho video dài), 3–5 Hashtag, danh sách Tags dưới 500 ký tự, gợi ý chữ Thumbnail và Bình luận ghim. Kết quả lưu tại `output/seo/` và tải lại ngay cho lần mở sau.
- **Sao chép Prompt miễn phí**: gom tiêu đề, lời thoại rút gọn và cấu trúc SEO chuẩn vào clipboard (0 đồng API) để dán vào ChatGPT hoặc Gemini web.
- Có **Lưu mẫu kênh** (thể loại, tên kênh, phong cách, chân mô tả cố định) lưu tại `.studio/seo-settings.json` và nút sao chép nhanh từng mục vào YouTube Studio. Không tự động đăng lên YouTube.
- CLI: `.\.venv\Scripts\python.exe main.py seo JOB_ID --prompt-only` (miễn phí) hoặc `--cloud-consent` (gọi AI).

Lưu/chỉnh lời thoại, tiếp tục dịch, tạo giọng và trộn lại đều sử dụng cách chia này. Checkpoint/cache nội bộ vẫn nằm trong `.studio/jobs`; dữ liệu cũ giữ nguyên đường dẫn để các task cũ tiếp tục hoạt động. Không tự di chuyển hoặc xóa file cũ. Video tải/nhập gốc và metadata giữ vị trí như trước.

Chọn task có Bản sửa hợp lệ → bấm **Xuất video…** ở góc trên bên phải → chọn tên và nơi lưu `.mp4`. Mặc định video được lưu riêng trong **`output/videos`**; nếu đã chọn thư mục kết quả khác thì dùng thư mục con **`videos`** tại đó. Thư mục được tạo tự động, vẫn có thể chọn nơi khác trong hộp lưu. File lời thoại, âm thanh và dữ liệu xử lý giữ ở vị trí hiện có; không tự di chuyển video đã xuất trước đây. Video xuất dùng đúng audio trong Bản sửa hiện tại, bao gồm thuyết minh/mức giảm âm gốc đã trộn. Nếu vừa đổi âm lượng, hãy Trộn lại âm thanh trước khi xuất. Không cần tạo lại giọng hoặc đồng ý cloud cho bước xuất.

Xuất chạy nền trên cùng task, hiện tiến độ theo thời gian FFmpeg đã xử lý; Tạm dừng giữ Bản sửa và file xuất cũ. Khi hoàn tất, trạng thái là Đã xuất video; Mở thư mục kết quả dẫn tới nơi vừa chọn. Bấm xuất lại chọn tên mới hoặc xác nhận ghi đè qua hộp lưu. File đang có chỉ bị thay sau khi MP4 mới đã xác minh; không ghi đè nguồn hoặc xuất vào workspace ứng dụng. Nếu file đích thay đổi trong khi xuất, yêu cầu chọn lại thay vì ghi đè ngoài ý muốn.

Hình H.264 được stream-copy, audio chuyển AAC 192 kb/s/48 kHz. Định dạng hình khác dùng libx264 CPU/CRF 18, giữ kích thước/FPS, không upscale. Có FFprobe kiểm tra codec/kích thước/FPS/thời lượng/dung lượng, hash và file tạm nguyên tử. Đây là xuất cơ bản Bản sửa; chưa có NVENC, phụ đề gắn cứng/mềm hoặc bộ tùy chọn bitrate/resolution. Hủy/lỗi không báo thành công hoặc xóa Bản sửa.

Provider và model dịch dùng chung cho mọi task, lưu tại `.studio/translation-provider.json`. Chọn trong **Cài đặt → Dịch thuật → Lưu cài đặt dùng chung**; task mới và task tiếp tục đều lấy cấu hình này. Key của provider đang chọn nằm trong Windows Credential Manager. Cấu hình trong SQLite là bản ghi dùng cho lần chạy/cache, không phải lựa chọn provider riêng. Không đổi dịch vụ khi có task chạy: tạm dừng trước. Đổi provider/model không tự gọi API, giữ nguồn/STT/file cache; chỉ tái sử dụng bản dịch nếu khớp cấu hình. Task hoàn tất/chờ duyệt giữ kết quả cũ. Bản cũ chỉ lưu STT được chuyển đổi theo provider/model của task dịch hoàn tất/chờ duyệt, tránh quay về OpenAI ngoài ý muốn. CLI đầu tiên dùng tham số dịch để khởi tạo nếu workspace chưa có cấu hình; các lần sau dùng dịch vụ chung. Model Gemini mặc định là `gemini-3.5-flash-lite`. **Lấy danh sách** chỉ đọc metadata, không chứng minh quota/quyền chạy dịch.

## Video nhiều lời thoại: dịch từng phần và tiếp tục

Ứng dụng lưu và hiện bản dịch ngay sau mỗi nhóm hợp lệ, không đợi dịch xong toàn bộ video. Bảng dưới video hiện số đoạn đã dịch/tổng số đoạn; đoạn chưa dịch để trống. Trong lúc chạy bảng chỉ đọc, hoàn tất mới cho sửa/duyệt. Có thể chọn task để mở kết quả khi đang chạy, lỗi hoặc đã hủy.

Cột xử lý bên phải có **Tiếp tục dịch phần còn lại** cho job lỗi/hủy/gián đoạn và **Tạm dừng · giữ kết quả** cho job đang chạy. Nút tiếp tục dùng đúng job đang xem và bỏ qua cache đã dịch; không tạo job mới. Lý do dừng hiện cùng công cụ, kể cả khi file partial chưa thay đổi. Nếu hết hạn mức (`provider_quota`/HTTP 429), cần chờ provider phục hồi; nút tiếp tục không vượt quota. Di chuột lên thông báo để xem mã lỗi kỹ thuật. Task con từ bản cũ vẫn mở/tiếp tục được.

Trong **Cài đặt → Giới hạn mỗi nhóm dịch**, mặc định 5 đoạn, 300 từ, 2000 ký tự và 4096 token đầu ra. Ký tự Hán được tính từng ký tự khi đếm từ để tránh gửi cả đoạn Trung dài không có khoảng trắng. Đây là giới hạn lời thoại/context; ứng dụng còn giới hạn riêng toàn bộ yêu cầu sau serialize. Có thể giảm còn 2–3 đoạn/100–200 từ khi provider chậm. Đoạn quá dài được chia nhỏ bên trong rồi ghép lại, giữ nguyên ID/timestamp.

Đổi giới hạn cho job mới bằng Cài đặt → Dịch thuật → Lưu cài đặt dùng chung. Cài đặt có ba nhóm Dịch thuật / Nhận diện giọng nói / Nâng cao; ký tự/token và glossary mặc định thu gọn. Với job đã lỗi/hủy: chọn job → Tác vụ khác → Cài đặt cho công việc này… → chỉnh giới hạn → **Áp dụng giới hạn** → quay lại bảng kết quả để tiếp tục. Cài đặt riêng chỉ đổi giới hạn, provider/model luôn dùng chung. Các segment/fragment đã dịch hợp lệ được bỏ qua khi đổi kích thước nhóm. Phản hồi chỉ trả một phần ID cũng được giữ lại và chỉ yêu cầu ID thiếu. Thay model/ngôn ngữ/glossary/nội dung sẽ kiểm tra lại cache theo đúng cấu hình.

File `JOB_ID.translation.partial.json` trong thư mục xuất luôn giữ kết quả đã dịch. Job bị hủy/crash/lỗi vẫn có thể tiếp tục từ cache; toàn bộ hoàn tất mới tạo `JOB_ID.translation.json` hợp lệ. Với batch cache phiên bản cũ, mở job để ứng dụng khôi phục trong nền, hoặc dùng công cụ offline:

```powershell
.\.venv\Scripts\python.exe scripts\recover_translation.py JOB_ID
```

Công cụ này không gọi API hoặc đọc API key. Job thật `1c815f3267ae4e2d8b3c6af895c68744` đã khôi phục 340/787 đoạn từ 17 batch cũ. Lỗi của job là hết quota (`provider_quota`): giảm nhóm không tăng quota; cần chờ hạn mức phục hồi rồi chủ động tiếp tục. Ứng dụng dừng khi gặp HTTP 429, không tự bật billing. Timeout của tiến trình dịch tính theo thời gian không có tiến độ, giúp job dài vẫn chạy khi các nhóm tiếp tục hoàn thành.

Đầu ra Sprint 2: `JOB_ID.transcript.json`, `JOB_ID.translation.json` nếu dịch; trong workspace có `original_audio.wav` giữ PCM gốc, `audio.wav` mono16k và checkpoint từng chunk/batch. Mặc định chia STT thành 300 giây với chồng lấn 2 giây, chọn word timestamps theo vùng sở hữu để tránh lặp từ ở ranh giới. Không tự phân biệt người nói. Audio gốc vẫn giữ trong file nguồn và workspace.

Demucs tùy chọn: cài extra `.[separation]`, chọn tách giọng và cho phép tải model. Chưa cài/chưa đồng ý sẽ báo rõ, không giả lập kết quả. Adapter dùng `htdemucs`, kiểm tra hash stem trước khi dùng lại; cần nghe thủ công vì có thể còn giọng. Đã kiểm tra import/CLI Demucs 4.1.0 trên Python 3.14.3; chưa tải trọng số hoặc nghiệm thu tách nhạc thật. PyTorch 2.15.0 hiện cài là bản CPU; chưa benchmark CUDA. Cache model nằm trong `.studio/models/demucs`.

## Tạo giọng thuyết minh AI33

1. Mở lại bằng `launch.bat` → **Cài đặt → Giọng đọc**.
2. Nhập **API key AI33** rồi bấm **Lưu key AI33**. Key này riêng với key dịch Gemini/OpenAI và chỉ được lưu trong Windows Credential Manager.
3. Bấm **Mở thư viện giọng AI33**, chọn giọng có hỗ trợ tiếng Việt trên tài khoản, sao chép **Voice ID** vào ứng dụng. ID cần lấy từ thư viện/API, không dùng tên hiển thị thay cho ID. Bấm **Lưu giọng đọc**; thao tác này chưa gọi tạo giọng. SRT cố định tốc độ 1.0, AI33 tự khớp thời gian từng câu.
4. Chọn task có **bản dịch hoàn chỉnh đã lưu** → **3. Tạo giọng từ SRT…**. Ứng dụng xuất `JOB_ID.narration.srt` UTF-8 rồi gửi nguyên nội dung SRT trong trường `text` của `/v3/text-to-speech`: tối đa một yêu cầu generation cho cả file. Kiểm tra giọng/số ký tự (bao gồm timestamp) trước khi chấp thuận credits. Theo [hướng dẫn SRT chính thức](https://openspeaker.ai/srt-to-speech), đầu vào SRT dùng hệ số 1.2× so với văn bản thường. Không tạo task local mới.
5. AI33 đặt câu ở timestamp SRT và tăng tốc câu dài; câu quá dày có thể nghe gấp, nên rút gọn lời trước khi tạo. Ứng dụng giữ nguyên timeline audio nhận về, thêm im lặng tới cuối video, trộn/chuẩn hóa và gắn vào Bản sửa. SRT chồng lấn/vượt video hoặc audio trả về sai thời lượng sẽ dừng rõ ràng. Không tăng tốc toàn file hoặc cắt phần còn lời ở cuối video; chỉ cho bỏ đuôi gần im lặng đã kiểm tra (ngưỡng sample 32/32768). Kiểm tra toàn file không thay thế đo onset âm tiết từng câu.
6. Khi audio hợp lệ, tự gắn vào **Bản sửa**. Bấm **Xem / nghe Bản sửa** hoặc **Phát**; đổi sang **Bản gốc** để đối chiếu. Kết quả: `JOB_ID.narration.srt`, `JOB_ID.timeline.wav` (giọng riêng 48 kHz mono), `JOB_ID.dubbed_audio.wav` (bản trộn 48 kHz stereo), `JOB_ID.timeline.json` (cảnh báo/QA/nguồn timing), `JOB_ID.dubbed_segments.json` và `JOB_ID.preview.mkv` (stream-copy video). Với SRT, audio là một file chung; audio_path từng segment để null, không giả làm file giọng độc lập. Không ghi đè video nguồn.

Trong **Cài đặt → Giọng đọc → Nhạc nền và âm lượng**, bật **Giữ âm thanh video**, chọn **Âm thanh gốc · nhỏ cố định**. Âm gốc được giảm cố định từ đầu tới cuối video, kể cả khoảng không có thoại; không dò giọng hoặc tăng âm trở lại. Bản trộn dùng một hệ số chuẩn hóa chung cho toàn file để tránh nâng nền ở khoảng nghỉ. Vẫn giữ timing, số sample và kiểm true peak/clipping; nếu peak giới hạn thì ưu tiên an toàn peak thay vì ép đạt -16 LUFS. Bấm **Trộn lại âm thanh · không tạo giọng** để áp dụng cho Bản sửa đã có, sau đó xuất lại nếu cần. Không gọi AI33 và không đổi file xuất cũ. Chọn **Nhạc tách (Demucs)** nếu chỉ muốn giữ nhạc; đây là chế độ riêng, có tùy chọn ducking và cần dependency/model consent. Quyền tải model không lưu cho lần mở sau.

Đã có Bản sửa? Chọn task → **Trộn lại âm thanh · không tạo giọng** để áp dụng nguồn/mức âm hiện chọn. Bước này chạy nền trên máy, dùng giọng timeline hiện có, không gọi AI33/gửi SRT/tiêu credits. Giữ nguyên task và video nguồn, tạo lại bản trộn/Bản sửa. Nếu giọng hoặc bản dịch không còn khớp, báo lỗi thay vì tự tạo giọng mới. **Sửa một câu hoặc timestamp sẽ tạo lại toàn SRT** khi chủ động tạo giọng, không tái sử dụng giọng từng câu của chế độ cũ.

**Mức giảm âm gốc** có Nhẹ (giữ 8%), Vừa (giữ 2,5%), Mạnh (giữ 0,6%); mặc định Vừa. Hệ số này nhân với **Âm lượng nền trước giảm**, rồi cả bản trộn được chuẩn hóa bằng cùng một hệ số. Ví dụ âm lượng nền 100% và Vừa đưa âm gốc vào bản trộn ở 2,5% trước chuẩn hóa, không tự tăng ở khoảng nghỉ. Chỉnh mức rồi bấm Trộn lại âm thanh để nghe thay đổi; không cần tạo lại giọng. Phụ đề/vùng mờ đang bật vẫn được giữ khi trộn lại.

Bản trộn dùng số thực trước khi đo loudness bằng FFmpeg, mục tiêu −16 LUFS và trần −1.5 dBTP. Chế độ âm gốc nhỏ cố định áp dụng một gain chung, có thể thấp hơn mục tiêu LUFS để giữ an toàn peak; các chế độ khác dùng loudnorm hai lượt. Sau xử lý kiểm tra lại true peak, số sample và clipping; không công bố artifact khi vượt −1 dBTP hoặc có sample chạm ngưỡng 16 bit. GUI chỉ hiện nhãn đã kiểm tra khi có báo cáo khớp hash. Tín hiệu không đo được sẽ báo lỗi. Nhạc Demucs có thể còn sót lời gốc, cần nghe lại trước khi xuất bản.

File `.narration.wav` liên tục tạo bằng phiên bản cũ vẫn được giữ nhưng không được coi là đã khớp timeline. Muốn có Bản sửa mới cần chọn tạo giọng từ SRT và xác nhận credits; ứng dụng không tự gửi lại khi khởi động. Không clone giọng hoặc cam kết giống kênh mẫu. Chỉ gửi nội dung SRT/Voice ID/tốc độ 1.0 tới AI33, không gửi video hay key Gemini. Luồng SRT đã kiểm thử bằng mock provider và FFmpeg thật; chưa gọi generation SRT trực tiếp hoặc nghiệm thu chất lượng tiếng Việt/onset âm tiết trên mẫu có nhãn.

Tích hợp theo [tài liệu chính thức OpenSpeaker/AI33](https://openspeaker.ai/developers): `POST https://api.openspeaker.ai/v3/text-to-speech`, header `xi-api-key`, rồi kiểm tra `GET /v1/task/{task_id}`. SRT có giới hạn 1.000.000 ký tự gồm timestamp, timeline tối đa 5 giờ (ứng dụng vẫn áp dụng giới hạn video riêng). Cache SRT tách namespace với cache văn bản/đoạn cũ. Không tự retry POST có phí hoặc tự đổi dịch vụ/nạp credits. Task cũ `tts_mode=timeline` khi bấm Tiếp tục vẫn dùng từng đoạn/checkpoint đã nhận; chỉ yêu cầu tạo giọng mới mới chuyển sang SRT.

Ứng dụng lưu một mã AI33 cho toàn SRT. **Tạm dừng** dừng chờ/tải trong ứng dụng, không đảm bảo hủy việc hoặc hoàn credits phía AI33. **Tiếp tục** dùng lại mã đã nhận. Nếu chưa biết POST trước đã được nhận hay chưa, ứng dụng chặn gửi lại: kiểm tra đúng SRT/giọng trong lịch sử AI33 rồi dùng **… → Khôi phục mã xử lý AI33…**. Sửa bản dịch vô hiệu hóa artifact SRT/TTS/preview; file cache và nguồn được giữ. Duyệt không đổi nội dung giữ Bản sửa hợp lệ. Mã của task từng câu cũ không dùng để khôi phục SRT mới.

API công khai xác nhận endpoint và payload cơ bản; OpenAPI công khai không mô tả đầy đủ response theo workflow. Đã xác minh GET thực trên task AI33: trạng thái `done`, `progress: 100`, audio tại `metadata.audio_url`; đã tải và xuất WAV từ mã đã nhận mà không gọi tạo giọng mới. Adapter nhận trạng thái trung gian như `doing`/`created`; với nhãn mới nhưng envelope task hợp lệ và progress dưới 100 thì tiếp tục chờ trong timeout, không kết luận hoàn tất. Checkpoint lưu status/progress đã làm sạch để chẩn đoán, không lưu kịch bản hoặc URL ký số trong phần trạng thái. Response hỏng/khác mã task vẫn bị từ chối. Kiểm thử tự động dùng mock mạng và FFmpeg thật; chưa nghe/đánh giá thủ công chất lượng giọng Việt hoặc nghiệm thu mọi nguồn giọng.

CLI dùng lại task hiện tại và key đã lưu qua GUI:

```powershell
# Gửi một SRT toàn bản dịch; có thể phát sinh credits nếu chưa có cache khớp
.\.venv\Scripts\python.exe main.py narrate JOB_ID --confirm-rights --cloud-consent --voice-id 'VOICE_ID_TU_AI33' --speed 1.0

# Tiếp tục mã xử lý/checkpoint đã lưu, không tạo task local mới
.\.venv\Scripts\python.exe main.py resume JOB_ID --confirm-rights
```

CLI bật nhạc dùng `narrate JOB_ID --confirm-rights --cloud-consent --keep-background --background-gain 0.25 --allow-separation-model-download`; thêm `--separation-device cpu` hoặc `auto`, `--no-ducking` nếu cần. Cờ cho phép tải chỉ áp dụng lần chạy hiện tại. Cài dependency bằng `pip install -e '.[separation]'` không tải trọng số model.

Không truyền key trong câu lệnh hoặc lưu key vào script. CLI cần extra `.[narration]` (desktop đã bao gồm keyring), FFmpeg và FFprobe.

## CLI Sprint 2

```powershell
# Model local đã có: không phát sinh phí cloud, không tự tải model
.\.venv\Scripts\python.exe main.py process 'D:\Video\mau.mp4' --confirm-rights --mode transcribe --model 'D:\Models\faster-whisper-small' --device cpu

# Thêm --allow-model-download nếu bạn đồng ý tải model từ Internet
.\.venv\Scripts\python.exe main.py process 'D:\Video\mau.mp4' --confirm-rights --mode transcribe --model small --allow-model-download

# API key đã lưu trong GUI; lệnh này có thể phát sinh phí và gửi transcript lên cloud
.\.venv\Scripts\python.exe main.py process 'D:\Video\mau.mp4' --confirm-rights --mode translate --model small --cloud-consent --provider openai --translation-model gpt-4.1-mini --target vi
```

`--language zh` cố định nguồn tiếng Trung; mặc định tự nhận diện. `--glossary FILE.json` dùng ánh xạ chuỗi sang chuỗi, ví dụ `{"怪谈":"chuyện kỳ bí"}`. `--separate-vocals` bật Demucs tùy chọn. Dùng GUI để sửa/duyệt các job CLI tạo. ID model dịch chỉ là mặc định có thể đổi; cần chọn model đang được tài khoản/provider hỗ trợ.

## Thiết lập

Khuyến nghị Python 3.11 x64, FFmpeg và FFprobe trong PATH. Máy phát triển hiện chỉ có Python 3.14.3; đã cài và kiểm tra import PySide6, faster-whisper, CTranslate2, Demucs và SDK dịch trên bản đó; chưa chứng nhận Python 3.11 hoặc inference CUDA/Demucs thật. CPU là mặc định. STT chạy trong subprocess, CUDA lỗi sẽ thử lại CPU int8 với cảnh báo.

```powershell
git clone https://github.com/trongluan23/ToolVIdeoAI.git
cd ToolVIdeoAI
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[test,desktop,speech,translation]'
.\.venv\Scripts\python.exe main.py doctor
```

Có thể chạy `scripts\setup.ps1` trên máy có Python 3.11. Trên máy hiện tại, `.venv` đã được tạo với Python 3.14.3 và cài các extras. Không cần kích hoạt venv để dùng các lệnh bên dưới. Cài package không tự tải model hoặc gọi API cloud.

## Sử dụng

```powershell
# Metadata và các định dạng nền tảng cung cấp (cần Internet)
.\.venv\Scripts\python.exe main.py analyze 'https://www.youtube.com/watch?v=VIDEO_ID' --confirm-rights

# Tải chất lượng tốt nhất yt-dlp chọn được trong các định dạng có thể truy cập
.\.venv\Scripts\python.exe main.py download 'https://www.bilibili.com/video/VIDEO_ID' --confirm-rights --output 'D:\Video xuất'

# Nhập file local, giữ nguyên byte và file gốc
.\.venv\Scripts\python.exe main.py import 'D:\Video\mẫu.mp4' --confirm-rights --output 'D:\Video xuất'

.\.venv\Scripts\python.exe main.py jobs
.\.venv\Scripts\python.exe main.py resume JOB_ID --confirm-rights
```

`--confirm-rights` là xác nhận của người chạy về quyền sử dụng. Các lệnh URL gửi yêu cầu mạng tới nền tảng/CDN; chưa gửi nội dung tới AI cloud. HTTPS và host đầu vào được allowlist chính xác: YouTube/youtu.be, Bilibili/b23.tv, Douyin/iesdouyin (hỗ trợ dán cả đoạn văn bản chia sẻ và tự chuẩn hóa link rút gọn / `modal_id`). CDN/redirect được phép đổi host nhưng phải dùng HTTPS, port 443 và địa chỉ public. URL HTTP, credentials và địa chỉ private bị từ chối. Không dùng proxy hệ thống hay remote JavaScript không tin cậy. Với Douyin/Bilibili yêu cầu phiên đăng nhập, người dùng có thể bấm **Đăng nhập…** ngay trong ứng dụng (hồ sơ QtWebEngine lưu cục bộ trong `.studio/browser-profile`, không ghi cookie vào mã nguồn/metadata) hoặc chọn file `cookies.txt` (Netscape) / trình duyệt trong **Cài đặt → Nâng cao**. Riêng Douyin được tải trực tiếp qua phiên trình duyệt `QtWebEngine` cô lập trong worker để JS của trang tự ký yêu cầu; nếu nền tảng hiện CAPTCHA thì ứng dụng dừng và yêu cầu người dùng tự xác minh trong cửa sổ **Đăng nhập…** (không vượt CAPTCHA/DRM). Nhập file local luôn sẵn sàng làm phương án dự phòng.

Nhấn **Ctrl+C** để hủy. Tiến độ JSON thật ghi ra stderr, kết quả JSON ra stdout; tiến độ tải tính theo từng luồng với byte/total nếu biết, không coi tải xong một luồng là job hoàn tất. Job ID xuất ra khi bắt đầu. SQLite lưu công đoạn/trạng thái; `progress` để null khi không có tỷ lệ tổng chính xác. Chỉ sau xác minh file xuất mới ghi `completed`/1.0.

`--workspace` phải đặt trước tên lệnh, mặc định `.studio` ở thư mục đang chạy. Chỉ một CLI được phép sử dụng cùng workspace; khóa OS tự giải phóng khi process thoát. Mỗi job có thư mục UUID riêng. Job queued/running từ lần chạy cũ chuyển sang interrupted khi mở lại. `resume` tái sử dụng checkpoint nguồn khi hash nguồn/cấu hình/nội dung khớp, nếu không sẽ nhập/tải lại; chưa tiếp tục theo byte file tải dở. Nguồn URL được nhận diện bằng hash URL, chưa có kiểm tra ETag/thay đổi nội dung từ xa.

Đầu ra tải/nhập: `OUTPUT\JOB_ID.ext` và `OUTPUT\JOB_ID.metadata.json`, chứa codec, kích thước, FPS, thời lượng, các format được chọn và SHA-256. Nguồn và metadata trung gian giữ trong workspace. Chọn tên UUID để không dùng title từ Internet làm đường dẫn. Hai luồng tải được ghép vào MKV bằng FFmpeg stream-copy; không ép MP4 hoặc upscale/encode trong bước tải. Khi có Bản sửa, nút Xuất video tạo MP4 H.264/AAC riêng như hướng dẫn phía trên.

Giới hạn mỗi lệnh: `--max-bytes` (mặc định 10 GiB), `--max-duration` (14400 giây), `--min-free-bytes` (512 MiB), `--timeout` (1800 giây cho bộ tải). FFprobe timeout 60 giây. Kiểm tra dung lượng trước và trong sao chép/tải; FFmpeg merge có thể cần thêm dung lượng tạm. Giới hạn byte tải được kiểm tra theo progress hook nên có thể vượt một phần buffer; đây không phải quota đĩa cứng của OS. Các luồng không cung cấp duration được xác minh sau tải.

## Kiểm thử

Lưu ý chất lượng STT: dấu `[không rõ lời gốc]` là kết quả bước dịch không xác định được nghĩa từ transcript, không phải lỗi API hoặc thông báo không tìm thấy audio. Nhận diện lại đã bỏ cache ở cả transcript và từng chunk. Bật OCR giúp đối chiếu thêm phụ đề Trung, nhưng cùng model/âm thanh hoặc chữ gốc sai vẫn có thể cho kết quả sai. Với tên riêng, thành ngữ và thuật ngữ tu tiên, vẫn cần kiểm tra các đoạn được đánh dấu trước khi tạo giọng. Không nên chỉ xóa dấu cảnh báo mà giữ nguyên câu sai.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts\smoke.py
.\.venv\Scripts\python.exe scripts\gui_smoke.py
.\.venv\Scripts\python.exe scripts\sprint3_qa.py
```

Kiểm thử gần nhất ngày 04/12/2026: **206 passed in 70.58s**; compileall, smoke CLI và Qt offscreen/QProcess thành công. Test media giữ SHA-256, 320×180 và 25 FPS; test merger kiểm tra hash packet video để phát hiện encode lại. Mock STT/cloud chỉ trong test, không có provider giả trong ứng dụng. Đã chạy STT large-v3-turbo CPU thật và Gemini thật trên hai video Trung theo chấp thuận, sau đó sửa các lỗi đã đối chiếu; kết quả và giới hạn mô tả ở phần đầu. Chưa đo CER tiếng Trung/điểm dịch trên tập có nhãn. Chi tiết lệnh/kết quả ở `PROGRESS.md`.

Pytest dùng video màu và sóng sine tự tạo bằng FFmpeg, không tải video bên thứ ba. Mock chỉ dùng trong kiểm thử lỗi mạng/provider và nhánh Demucs; CLI thật dùng yt-dlp và FFprobe thật. Smoke lưu media và báo cáo ở `.studio\smoke`. QA Sprint 3 lưu tại `.studio/sprint3-qa/latest.json` và thư mục report được trỏ tới: mẫu 6 giây/3 đoạn, kiểm tra offset, tempo, ducking, loudness, clipping và packet video. Đây là đo fixture tổng hợp, chưa chứng minh sai lệch âm tiết AI33 ≤300 ms hoặc chất lượng tách nhạc trên video thực. Chi tiết hồi quy Sprint 3 ở `PROGRESS.md`.

## Giới hạn nghiệm thu

Live test Douyin ngày 09/12/2026 qua phiên trình duyệt trong app (`workers/douyin_browser.py`) đã phân tích và tải thành công video từ link rút gọn `v.douyin.com` (1280×720 H.264/AAC, vượt qua FFprobe và `verify_quality` mà không re-encode). Nếu Douyin bật xác minh CAPTCHA, người dùng cần tự xác minh trong cửa sổ **Đăng nhập…** rồi lưu phiên. Live download end-to-end cho Bilibili/YouTube chưa chạy kiểm thử định kỳ trong đợt cập nhật gần nhất; nhập file local luôn là phương án dự phòng. URL sai/không khả dụng được kiểm thử bằng validation và lỗi adapter. Chưa hỗ trợ playlist/livestream, chọn format thủ công hoặc bộ cài đặt installer. Có phụ đề Việt gắn cứng trong vùng tự chọn; chưa hoàn tất mọi chế độ phụ đề/render. Timeline TTS/trộn/preview có kiểm thử fixture; chưa nghiệm thu chất lượng tiếng Việt và Demucs trên tập mẫu đại diện. API networking nội bộ yt-dlp được khóa tại **2026.11.23**; nâng phiên bản cần chạy lại kiểm thử redirect/DNS/downloader.

Giao diện và adapter Sprint 2 đã có mã chạy và kiểm thử; nghiệm thu chất lượng AI vẫn cần model/mẫu có nhãn, key và chấp thuận chi phí riêng. SDK đã đối chiếu [OpenAI structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs), [Gemini structured outputs](https://ai.google.dev/gemini-api/docs/structured-output), [faster-whisper](https://github.com/SYSTRAN/faster-whisper). Chưa công bố đạt mục tiêu CER ≤10% hoặc điểm dịch ≥4/5.

Thiết kế định dạng và progress hook đối chiếu [tài liệu chính thức yt-dlp](https://github.com/yt-dlp/yt-dlp#embedding-yt-dlp). Dùng FFmpeg cài trên máy; bản hiện tại có GPL, cần rà soát giấy phép Qt/FFmpeg/model/provider trước phân phối ở Sprint 6.

## Đóng gói bản cài đặt Windows

Người dùng cuối chỉ cần chạy `AIVideoStudio-Setup-<phiên bản>.exe`; không cần Python hay FFmpeg và không cần quyền quản trị. Dữ liệu nằm ở `%LOCALAPPDATA%\AI Video Studio\data`, video xuất mặc định ở `Videos\AI Video Studio`. API key không đi kèm bộ cài, phải nhập trên từng máy. Model STT/Demucs được tải riêng khi người dùng cho phép.

Build lại (cần `.venv` đủ các extras và extra `build`, FFmpeg trong PATH, Inno Setup 6):

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

Script chạy PyInstaller, gom giấy phép, chạy `packaging/smoke_packaged.py` với PATH chỉ có Windows rồi tạo bộ cài trong `dist\`. Thư mục `.studio` không được đóng gói.

## Chạy và đóng gói trên macOS

Mã nguồn chạy được trên macOS 12 trở lên (Apple Silicon hoặc Intel). Khác biệt so với Windows:

- Dữ liệu của bản đóng gói nằm ở `~/Library/Application Support/AI Video Studio/data`, video xuất mặc định vào `~/Movies/AI Video Studio`.
- Phông mặc định là Arial thay cho Segoe UI (dự án tạo trên Windows dùng Segoe UI sẽ tự chuyển sang Arial). Phông được tìm trong `/System/Library/Fonts`, `/Library/Fonts`, `~/Library/Fonts`.
- Không có NVENC: xuất video dùng bộ mã hóa phần cứng Apple (VideoToolbox), tự lùi về CPU libx264 nếu lỗi. Demucs chạy trên GPU Apple (MPS) khi chọn thiết bị auto/cuda. Nhận diện lời thoại chạy CPU với toàn bộ nhân hiệu năng.
- VieNeu TTS chạy bằng CPU (ONNX, không cần torch); model khoảng 1 GB tải lần đầu khi được cho phép.
- API key lưu trong Keychain qua `keyring`.
- Thanh menu macOS (Tệp, Sửa, Xem, Cửa sổ) cho phím tắt Cmd: N dự án mới, O mở file, S lưu bản dịch, F tìm lời thoại, 1–5 chuyển màn hình, `,` cài đặt, C/V/X/A/Z, M, H, W, Q, Control+Cmd+F toàn màn hình. Bản đóng gói kèm `HUONG_DAN.txt` riêng cho Mac (`packaging/HUONG_DAN_MAC.txt`).

Chạy từ mã nguồn trên Mac:

```bash
brew install python@3.11 ffmpeg-full
export PATH="$(brew --prefix ffmpeg-full)/bin:$PATH"   # ffmpeg thường của Homebrew không có libass để chèn phụ đề
bash scripts/setup.sh
.venv/bin/python main.py gui
```

Đóng gói `.app`: `bash scripts/setup.sh --build` rồi `bash packaging/build_macos.sh`. Kết quả là `dist/AIVideoStudio.app` và file zip, ký ad-hoc, **chưa notarize**: lần đầu mở cần chuột phải → Open (hoặc `xattr -dr com.apple.quarantine AIVideoStudio.app`).

Kiểm thử bản macOS từ máy Windows: workflow `.github/workflows/macos.yml` chạy toàn bộ pytest và build + smoke test `.app` trên máy macOS thật của GitHub Actions, rồi đính kèm file .dmg vào lượt chạy. Không dùng máy ảo macOS trên PC không phải của Apple vì vi phạm giấy phép macOS và thường không ổn định.
