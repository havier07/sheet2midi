# Sheet2Midi · S4B

**Đạt gate OCR S4B local ngày 29/12/2026** trên Windows, Python 3.11.9 và ONNX Runtime CPU. Phạm vi lần này là OCR hai lượt và ghép văn bản vào bản nhạc. [PLAN.md](PLAN.md) còn gọi phần này là S4C. Chưa nối Audiveris, HOMR hoặc đổi đường xử lý PDF/ảnh trong API.

## Sửa E104 khi mở MusicXML

- `safe_parse_xml` tước đúng một header PUBLIC Recordare trước khi nạp lxml. Loại tài liệu, tên DTD trên `www.musicxml.org/dtds/` và thẻ gốc phải khớp partwise hoặc timewise. Chặn SYSTEM, ENTITY, tập khai báo nội bộ, DTD lặp và URL lạ. Vẫn tắt tải DTD, phân giải thực thể và truy cập mạng. Tệp trực tiếp, MXL và kết quả MuseScore qua cùng một bộ kiểm tra.
- Đã thử header 3.1, timewise, UTF-8 BOM, UTF-16 và UTF-32 có BOM, và tệp 4.0 xuất thật từ music21. Kiểm thử tích hợp MuseScore dùng đầu ra mô phỏng.

## Dùng OCR cục bộ

- Sau khi cài `backend/requirements-omr.txt`, chạy `.venv/Scripts/python.exe scripts/prepare_ocr_models.py` một lần khi có mạng. Script kiểm tra SHA-256 của 10 tệp PP-OCRv5 và VietOCR, tổng khoảng 147 MB trong `models/ocr/` được Git bỏ qua. Đã chuẩn bị đủ tệp trên máy này. Worker và pytest không tải mạng. Các ca dựng chữ dùng Arial và Microsoft YaHei của Windows.
- `ScriptAwareOCR().read_page(page)` nhận `RestoredPage` của S4A. Giữ chữ PDF hợp lệ, dùng ảnh 400 DPI cho vùng lỗi CMap và tự dò chữ bằng DBNet khi không có lớp chữ. Có thể truyền danh sách `TextRegion` theo thứ tự trái, trên, phải, dưới trong [0, 1] của preview. Khung đệm trên 30%, dưới 25% chỉ dùng khi đọc ảnh. Có thể chỉ định hệ chữ hoặc để bộ định tuyến đối chiếu chữ Unicode và điểm của các mô hình cục bộ. Dưới 0,92 mới đọc lượt hai với CLAHE. Nếu lượt hai mất dấu hoặc trả rỗng, giữ lại từ có dấu hoặc kết quả lượt đầu.
- `fuse_page(page, parts, notes)` trong `backend.pipeline.text_classifier` trả danh sách `Annotation`. Khóa của `parts` là chỉ số khuông từ 0. Dùng `PartInfo` cho mã bè, sustain, bộ gõ và hệ thống, `NoteAnchor` cho ID và hộp đầu nốt, `tuplet_boxes` cho vùng chùm liên. Khi thiếu đích sustain phía trên, `Ped.` không có neo và mang `text_warning`. Ký hiệu động lực xác định qua SMuFL, ký tự nhạc Unicode hoặc `music_glyph=True`. Chữ p, f, mf thiếu bằng chứng có cờ kiểm tra.
- Lời lưu NFC theo thứ tự logic. `direction` và `display_text` phục vụ trình hiển thị BiDi. Phân lớp theo hàng, giữ Furigana, Yōon, syllabic và extend, ghép cụm chữ CJK/Thái với nốt theo thứ tự ngang. Vị trí từng cụm trong một hộp OCR được ước tính bằng chia đều. Kết quả là chú thích có neo cho bước OMR, chưa xuất MusicXML từ ảnh.

## Kiểm tra S4B

| Lệnh hoặc phép thử | Kết quả |
| --- | --- |
| `.venv/Scripts/pytest.exe tests/test_s4b_ocr_fusion.py --tb=short` | **34/34 qua trong 6,12 giây**. Mô hình ONNX tự chọn và đọc đúng ảnh “Nguyễn”, “Thực”, “diễm”, “tự”, “春天”, “مرحبا”. Có kiểm tra DBNet, 5 vùng, neo pedal, chùm liên, dấu và RTL |
| `.venv/Scripts/pytest.exe -q --tb=short` | **306/306 qua trong 51,28 giây**, không bỏ qua ca nào. Có một cảnh báo Starlette về TestClient dùng httpx |
| `.venv/Scripts/python.exe -m backend.pipeline.cli` với `tmp_out/s4b/real-music21.musicxml` và `tests/golden/g06.musicxml` | 1 và 7 sự kiện, cùng PPQN 960, sai lệch khứ hồi 0 ms |
| `npm.cmd run build` trong frontend | TypeScript và Vite thành công, 2.276 module, Vite 6,62 giây |
| `python -m pip check`, `python scripts/check_env.py`, `python scripts/prepare_ocr_models.py` trong .venv | Không có phụ thuộc hỏng. APP_MODE=local. 10/10 tệp khớp SHA-256 |

- Ảnh thật `tmp_samples/PDFhavePinkHighlight.png` qua S4A có 16 khuông, preview 2.331 × 3.167 px. Bộ lọc bỏ 11 vùng lớn nằm trên khuông trong số 96 vùng tự dò. OCR CPU xử lý 85 vùng trong 45,76 giây khi đang chạy cả pytest. Có 52 vùng chạy lượt hai và 47 vùng có `text_warning`. Kết quả lưu ở `tmp_out/s4b/highlight-ocr.json`, 85 token và 67 chú thích đều đạt NFC và có tọa độ hợp lệ. Chưa có bản chép tay đối chiếu để đo tỷ lệ nhận đúng trên ảnh này. Khi thiếu mốc OMR, nét nhạc vẫn có thể bị đọc thành chữ.
- Tesseract 5.4 trên máy có eng và osd. Đã chạy CLI qua proc_guard với ảnh “Allegro”. Các ngôn ngữ khác cần traineddata tương ứng nếu phải dùng Tesseract dự phòng. Đã sửa lỗi gọi Tesseract khi lượt hai của mô hình tiếng Hàn trả rỗng và giữ nguyên kết quả lượt đầu có cảnh báo.
- Ruff qua trên cả 5 tệp Python mới. Khi quét thêm 3 tệp cũ của S1A còn 7 cảnh báo về thứ tự import, mã hóa UTF-8, bắt Exception, cách tạo danh sách và nối chuỗi. Giữ nguyên các đoạn ngoài phạm vi sửa E104.

# Sheet2Midi · S4A

**Đạt gate S4A local ngày 29/12/2026** trên Windows, Python 3.11.9, Node.js 26.14.0 và ONNX Runtime CPU. Đã chạy cả 5 tệp trong `tmp_samples/` và giữ nguyên bản gốc.

## S4A · Khôi phục nét ở mép tối của ảnh chụp laptop

- Đã chạy lại `PDFhavePinkHighLight_chupNghieng_tuManHinhLaptop.jpg`. Ảnh trước sửa ở `tmp_out/s4a/contrast-check/before.png`, ảnh mới ở `tmp_out/s4a/photo/binary_wolf.png`. Cả hai cùng kích thước 2.113 × 2.947 px. Giữ nguyên phép nắn và cắt, nhận đủ 16 khuông với khoảng dòng 20 px.
- Nhánh camera chia ảnh cho nền ước lượng bằng phép đóng hình thái và làm mượt Gaussian. Kết hợp kết quả Ntirogiannis với CLAHE `clipLimit=2.0`, giảm mức tăng tương phản ở vùng sáng và vùng có vân màn hình. Ảnh nhị phân dùng Sauvola `R=128`, `k=0.18`, cửa sổ lẻ xấp xỉ 2,5 lần khoảng dòng, tương ứng 51 px trên mẫu. Giữ tên `binary_wolf.png` để tương thích. `layout.json` ghi thuật toán thực tế.
- Đã kiểm tra trực quan và đo tỷ lệ điểm đen trên cùng vùng ảnh. Tiêu đề tăng từ 7,66% lên 27,64%, vùng khóa và hóa biểu đầu tiên từ 0,27% lên 31,69%, vùng highlight từ 3,06% lên 21,92%. Trong 75% bên phải, 99,20% điểm đen cũ vẫn đen. Chữ nhỏ ở góc trên trái còn hơi nhòe theo ảnh nguồn. Đây là phép đo ảnh, chưa đánh giá độ chính xác OCR hoặc OMR.
- Đã thêm kiểm thử cho từng vùng của ảnh thật và tính độc lập của ngưỡng khi thay đổi độ tương phản ở xa. `.venv/Scripts/pytest.exe tests/test_s4a_preprocess.py` qua **30/30** trong 24,31 giây. `.venv/Scripts/pytest.exe -q --tb=short` qua **261/261** trong 72,42 giây, còn một cảnh báo Starlette về httpx. CLI g06 xuất 7 sự kiện, PPQN 960, sai lệch 0 ms. `npm.cmd run build` trong frontend qua với 2.276 module, Vite mất 12,98 giây.

## Kết quả xác minh S4A ban đầu

| Lệnh | Kết quả |
| --- | --- |
| `.venv/Scripts/pytest.exe tests/test_s4a_preprocess.py` | **29/29 qua trong 18,68 giây**, không bỏ qua ca nào |
| `.venv/Scripts/pytest.exe -q --tb=short` | **260/260 qua trong 46,35 giây**. Còn một cảnh báo Starlette về TestClient dùng httpx |
| `.venv/Scripts/python.exe scripts/inspect_uvdoc_onnx.py` | CPU nhận `image` và trả `fetch_name_0` dạng float32 NCHW. Ảnh thử 1 × 3 × 256 × 192 giữ nguyên kích thước, giá trị trong [0, 1] |
| `.venv/Scripts/python.exe -m backend.pipeline.cli tests/golden/g06.musicxml --out tmp_out/s4a-g06` | 7 sự kiện, PPQN 960, sai lệch MIDI–JSON lớn nhất 0 ms |
| `npm.cmd run build` trong frontend | TypeScript strict và Vite qua với 2.276 module. Vite mất 6,90 giây |
| `python -m pip check` và `python scripts/check_env.py` trong .venv | Không có phụ thuộc hỏng, Partitura đọc được MusicXML, APP_MODE=local |

## Dữ liệu và phép đo

- PDF vector thật gồm 3 trang nét vẽ, không có hộp chữ. PDFium dựng Gray8 300 DPI, mỗi trang 12.405 × 17.534 px. Lần lượt phát hiện 12, 14 và 10 khuông năm dòng. Với PDF kiểm thử riêng, đã kiểm tra NFC, SMuFL, PUA ngoài dải lõi, U+FFFD, cờ lỗi CMap, tọa độ ở bốn góc xoay và vùng chuyển OCR 400 DPI. PDF scan kiểm thử giữ nguyên byte JPEG, từ chối trích trực tiếp khi thiếu độ phủ 90%, thừa XObject hoặc có nét vector.
- PNG nền tối có 12 khuông năm dòng. PNG highlight và ảnh chụp có 8 khuông năm dòng cùng 8 khuông một dòng mỗi ảnh. Các trang đã chuẩn hóa có khoảng dòng xấp xỉ 20 px. Hai PNG gốc đều đục. Ca alpha dùng bản sao trong bộ nhớ của PNG RGBA, có thêm điểm trong suốt và bán trong suốt. Ca mờ dùng bản sao làm mờ của PNG nền tối. Ảnh ngẫu nhiên bị từ chối.
- Trên ảnh chụp laptop, phân vị 85 của góc nghiêng tuyệt đối các đoạn dài giảm từ 8,41° xuống 0,35°. Sau nắn phối cảnh, độ cong 0,28 px nên bỏ qua UVDoc. Đã chạy UVDoc thật trên biến thể uốn cong và tạo bóng từ mẫu nền tối. Độ cong ban đầu 10,22 px, đầu ra mô hình còn 3,92 px. Nhánh dự phòng theo độ lệch dòng khuông giữ đủ 12 khuông và cho kết quả cuối 1,09 px. Trong `layout.json`, `uvdoc_used` cho biết có chạy mô hình, `dewarp_method` cho biết phương pháp được giữ lại.
- Đã lưu và đọc lại các ảnh trong `tmp_out/s4a/` gồm `dark`, `pink`, `photo`, `curved`, `vector-1` đến `vector-3` và `cmap-check`. Mỗi `preview.png` khớp từng pixel với `gray_clean`.

## Cách dùng và phạm vi

- Cài các gói S4 trong `backend/requirements-omr.txt`. PDFium 5.16.1 xử lý trang và văn bản. Đã thêm `pypdf` để kiểm tra từ điển tài nguyên và toán tử gọi ảnh trước khi trích luồng gốc. Cần có 5 tệp mẫu và `models/UVDoc.onnx` cục bộ để chạy đủ gate. Git bỏ qua các tệp này.
- `backend.pipeline.pdf_triage.triage_pdf(source)` trả từng trang theo thứ tự. `backend.pipeline.preprocess.preprocess_pdf(source)` và `preprocess_image(source, manual_corners=...)` trả các trang đã phục hồi. Bốn góc tính theo ảnh sau EXIF, bắt đầu từ trên trái theo chiều kim đồng hồ, dạng cặp tọa độ hoặc điểm `{x, y}` theo pixel hay chuẩn hóa. Gọi `page.save(directory)` với một thư mục cho mỗi trang để lưu `preview.png`, `binary_wolf.png`, `layout.json` và các vùng OCR nếu có. `source_bbox` theo thứ tự trái, trên, phải, dưới trong [0, 1] của đúng ảnh preview.
- `PreprocessError` dùng E104 cho ảnh mờ, E105 khi không tìm được khuông, E202 khi chu kỳ dòng đo bằng RLE dưới 6 px và E203 khi ảnh rỗng. Giữ nguyên nghĩa E104 của XML và E105 của giới hạn trang trong API hiện hữu. Với trang chỉ có khuông một dòng, `staffspace` là `None` vì không có khoảng dòng để đo.
- S4A chuẩn bị dữ liệu cho Audiveris/HOMR và OCR. Worker API vẫn trả E303 cho PDF/ảnh cho đến khi nối engine ở S4B. Các vùng OCR được tách sẵn cho S4C. Chưa kiểm thử nhận dạng nốt hoặc lời từ ảnh thành MIDI.

# Sheet2Midi · S3

**Đạt gate S3 local trên Windows ngày 29/12/2026.** Chạy `scripts/dev.ps1`, mở http://localhost:5173 và chọn nút Nhập bản nhạc ở cạnh danh sách bài. Có thể thả trực tiếp tệp vào cửa sổ, sắp trang rồi bấm Chuyển đổi. Khi hoàn tất, trình phát mở bản nhạc và tự phát nếu trình duyệt đã cho phép âm thanh.

## Kết quả xác minh

| Lệnh | Kết quả |
| --- | --- |
| `.venv/Scripts/pytest.exe tests/test_s3_api_sse.py -q --tb=short` | 8/8 qua trong 7,16 giây. Đã thử g06 đóng MXL tên tiếng Việt, token đúng job, 7 sự kiện, hai loại cursor, cache, xung đột khóa, ETag 304, tải artifact và stem, chặn vượt thư mục, hủy, SSRF, HMAC, retry, hạn mức và phục hồi |
| `.venv/Scripts/pytest.exe -q --tb=short` | 231/231 qua trong 22,33 giây. Có cảnh báo Starlette về TestClient dùng httpx |
| `.venv/Scripts/python.exe -m backend.pipeline.cli tests/golden/g06.musicxml --out tmp_out/s3-g06` | 7 sự kiện MIDI, PPQN 960, sai lệch lớn nhất 0 ms |
| `npm.cmd run build` trong frontend | TypeScript strict và Vite qua, 2.276 module, Vite 10,05 giây |
| `node --test tests/player.test.mjs tests/s3.sdk.mjs` | 10/10 qua. Giả lập 3 lần đứt SSE, đọc bù, polling ETag và 304, If-Match và DELETE. Node cảnh báo localStorage |
| `node tests/s3.browser.mjs` sau CLI và khởi động dev | Chrome thật chạy headless, gọi API qua proxy Vite. Đã kéo bốn ảnh từ 1–2–3–4 thành 2–3–1–4, tải Bản nhạc g06.mxl, thấy log 0–15–35–55–70–85–100%, tự phát, thanh thời gian chạy và nốt SVG sáng. Kiểm tra log bằng MutationObserver để giữ kết quả khi hộp thoại tự đóng |
| `npm.cmd run test:s2b` | Qua. Embed phát, dừng, tua, đổi bài. Roll đạt 60,00 FPS với g04, 60,01 với g06 và 60,04 với 13.440 sự kiện |

Header dùng `position:relative` và `z-index:1000`. Piano Roll tạo lớp riêng ở 0. Chrome 1280 × 720 và 390 × 640 xác nhận điểm nằm trong phần menu giao Rehearsal Bar và điểm cách đáy menu 5 px đều nhận thao tác trên menu sau khi kéo Roll lên.

## Vận hành và phạm vi

- `backend.api.main:app` và `backend.main:app` dùng chung ứng dụng. Một tiến trình API khởi tạo pool spawn trong lifespan, phục hồi queued/running thành failed và dọn cache thiếu artifact sau TTL. SQLite ghi trạng thái và sự kiện cùng giao dịch. Hủy có hiệu lực ngay trong DB, worker dừng ở ranh giới chặng và bỏ đầu ra nếu bị hủy khi biên dịch. MuseScore dùng proc_guard trong worker. DELETE sau khi kết thúc giữ kết quả.
- API nhận multipart `file` hoặc `files[]`, tùy chọn JSON, Idempotency-Key và webhook_url. Hash bao gồm thứ tự, độ dài từng trang và tùy chọn. Token SSE giới hạn theo job trong 900 giây, khóa ký ngẫu nhiên đổi sau khi khởi động lại. Mặc định RATE_LIMIT_BURST=40, RATE_LIMIT_PER_MINUTE=120. Đặt API_KEY khi cần xác thực. Cấu hình WEBHOOK_SECRET trước khi dùng callback. Kết nối ghim IP đã duyệt, giữ tên TLS, không chuyển hướng, ký HMAC-SHA256 trên body, thử lại tối đa 3 lần. Kiểm thử thay kết nối HTTP bằng mô phỏng, chưa gửi ra dịch vụ ngoài.
- Worker biên dịch MusicXML đã kiểm định một lần và xuất thêm timeline.json để bảo toàn ô trống, lượt lặp, khoảng nghỉ, mốc tập và tên stem. Trình phát dùng AudioContext mở từ thao tác Chuyển đổi. Đã kiểm tra trạng thái phát và hình ảnh, chưa đo loa thật.
- PDF và ảnh giữ thứ tự cùng manual_corners tới hook S4, trả E303 khi chưa có engine. Guitar Pro vẫn dùng alphaTab ở trình duyệt. MuseScore cần CLI cục bộ. SDK có patchScore gửi If-Match, backend HITL thuộc S5A. Phần dưới ghi lại lịch sử các giai đoạn trước.

# Sheet2Midi · S2B

**Đạt gate S2B trên sandbox Windows ngày 29/12/2026.** Theo yêu cầu hiện tại, S2B gồm Piano Roll, mốc tập, Guitar Pro, chế độ nhúng và âm lượng tổng. [PLAN.md](PLAN.md) vẫn dùng cách chia cũ. Không sửa backend, schema 2.1 hoặc tệp golden.

## Kết quả S2B

**Chỉnh menu Bản nhạc ngày 29/12/2026.** Header và menu dùng z-index 50, lớp thả tệp dùng 60. Danh sách có nền đặc, viền, bóng và cuộn dọc tối đa 60vh. `npm.cmd run build` qua. Chrome ở 1280 × 720 và 390 × 640 xác nhận menu nhận thao tác trên cả Rehearsal Bar và Piano Roll khi kéo khung lên cao, cuộn được và chọn được bài cuối.

| Kiểm tra | Kết quả |
| --- | --- |
| `npm.cmd run build` trong `frontend` | TypeScript strict và Vite 6.4.6 qua, 2.274 module, mã thoát 0. Lần cuối Vite mất 9,03 giây |
| `npm.cmd run test:player` | 9/9 qua, gồm cây khoảng 12.001 nốt, thời điểm nhảy, kênh tuyệt đối và cập nhật khung hình. Node 26.14.0 cảnh báo CLI không có localStorage |
| `npm.cmd run test:s2b` sau build | Qua với Chrome headless và Playwright, không có lỗi console hoặc ngoại lệ trang. Đã kiểm tra kéo chia khung, ẩn/hiện, zoom, Solo Ch10, bấm nốt trên cả hai khung, kéo tua, nhảy Chorus, đổi lời g03 và Canvas 2D dự phòng |
| `.\.venv\Scripts\pytest.exe --tb=short` | 223/223 qua trong 12,93 giây |
| `.\.venv\Scripts\python.exe -m backend.pipeline.cli tests/golden/g04.musicxml --out tmp_out/s2b-g04` và tương tự cho g06 | 3 và 7 sự kiện, PPQN 960, sai lệch khứ hồi MIDI–JSON đều 0 ms |
| Máy chủ Vite dev | Worker chạy, alphaTab phát tệp GP, mở `/embed?job_id=g06`, 0 lỗi và 0 cảnh báo console. Kiểm tra bố cục ở các chiều rộng 320–1.440 px |

### Piano Roll và âm thanh

- Chrome 1280 × 800, đo bằng thông báo sau mỗi lần worker vẽ trong khoảng 2,35 giây sau khởi động. Lần cuối g04 **60,02 FPS**, g06 **59,96 FPS**, mẫu tải **13.440 sự kiện 60,04 FPS**. g06 chỉ dài 1 giây nên chạy ở 0,25×. Mẫu tải nhân 7 luồng sự kiện và ô nhịp của bài 160 ô, giữ MIDI gốc làm đồng hồ. Đây là phép đo kết xuất trên máy thử. Một lần chạy đầu g06 đạt 45,54 FPS. Hai lần chạy đầy đủ cuối đều gần 60 FPS.
- `AudioClockMaster` phát thời gian đã bù trễ cho Roll. Worker dùng cây khoảng theo phím, lọc theo kênh tuyệt đối, chỉ giữ khung mới nhất khi bận. Cuộn hoặc kéo bàn phím để dịch vùng cao độ. Bấm thanh nốt, nốt trên giấy hoặc lời để tới đầu âm. Kéo trên Roll hoặc thanh thời gian để tua liên tục. Kiểm thử đối chiếu thanh thời gian trong 1 ms và ID nốt sáng.
- Mốc thật lấy từ `<rehearsal>` theo từng lượt ô nhịp trong `timeline.json`. Bài tập có Intro, A, Chorus và B. Đã nhảy Chorus đầu tới 21.818,176 ms. g04 và g06 mỗi bài có một ô và không ghi dấu tập nên dùng thời điểm bắt đầu nốt. Với nhiều ô thiếu dấu, dùng số ô.
- SpessaSynth và máy đếm nhịp qua GainNode 1,8 → DynamicsCompressorNode (−3 dB, 20:1) → AnalyserNode → loa. Đã kiểm tra giá trị mặc định 180% và hai đầu 0%/250% qua Web Audio. WAV vẫn xuất bản gốc. Chưa đo tín hiệu tại loa hay tai nghe Bluetooth thật.

### Guitar Pro và iframe

- Kéo thả hoặc chọn tệp bằng nút Guitar Pro. alphaTab 1.10.0 và AlphaSynth dùng mô-đun, font và SoundFont cục bộ từ gói npm, giữ credit và MPL-2.0. Đã mở SVG và phát các bài tập tự tạo ở cả năm đuôi, không có yêu cầu tải tệp lên. Test mặc định tạo `.gp` bằng Gp7Exporter. Lần kiểm tra này còn đặt `GP_FIXTURES=../tmp_out/s2b-tools` để đọc `test.gp3`, `test.gp4`, `test.gp5` do PyGuitarPro tạo và `test.gpx` dạng BCFS chứa GPIF. Các tệp thử bổ sung không đưa vào Git.
- Mở `/embed?job_id=g04` hoặc dùng `<iframe src="http://localhost:5173/embed?job_id=g04" allow="autoplay"></iframe>`. Trang cha gửi qua `iframe.contentWindow.postMessage(message, playerOrigin)` với đúng origin của trình phát. Nếu trình duyệt chặn tự phát, cần tương tác người dùng. Chỉ nhận từ `window.parent` đúng origin lấy từ referrer hoặc tham số `parent_origin` khi trang cha ẩn referrer.
- Chờ `ready` rồi gửi `{type:'play'}`, `{type:'pause'}`, `{type:'seek', ms:12345}` hoặc `{type:'loadJob', job_id:'g06'}`. Phản hồi có `source:'sheet2midi'`, `type`, `job_id`. Sự kiện `progress` gửi khi thay đổi, tối đa khoảng 10 lần/giây, gồm `ms`, `duration_ms`, `playing`. Có `waiting` khi thiếu ID và `error` kèm `message`. Đã thử trang cha khác cổng 4174 → 4173 và từ chối ID chứa đường dẫn.
- Các mã sandbox dùng tệp cục bộ. ID khác đọc `sync_map.json`, `output.mei`, `output.mid` từ `/api/v1/jobs/{id}/artifacts/`. Backend chưa có route job nên đã kiểm tra nhánh này bằng phản hồi mô phỏng. Khi thiếu timeline phụ, ô nhịp suy ra từ sync_map và MEI, có thể thiếu ô trống hoặc khoảng ngắt caesura trong lưới. Thời điểm nốt vẫn theo sync_map.

## Mốc S2A

**Đạt gate S2A trong sandbox ngày 29/12/2026.** Phạm vi theo yêu cầu hiện tại là Clean Sheet, AudioWorklet, đồng hồ và Karaoke. [PLAN.md](PLAN.md) vẫn dùng thứ tự cũ. Không thay đổi mã backend, schema 2.1 hoặc mẫu golden.

## Kiểm tra S2A

| Lệnh hoặc phép đo | Kết quả |
| --- | --- |
| `npm.cmd run build` trong frontend | TypeScript strict và Vite 6.4.6 thành công, mã thoát 0. 2.270 module, Vite 4,47 giây. JS chính 263,87 KB và phần âm thanh nạp theo nhu cầu 457,97 KB trước gzip |
| `node --test tests/player.test.mjs` trong frontend, Node 26.14.0 | 6/6 qua, bao gồm ID trùng, hai nốt đồng âm dùng chung Note-On, tie, repeat, bù trễ, nhịp 6/8, caesura và so sánh duyệt tuần tự với tra cứu sau tua. Node báo môi trường CLI không có localStorage |
| `.\.venv\Scripts\pytest.exe --tb=short` | 223/223 qua trong 89,39 giây |
| `.\.venv\Scripts\python.exe -m backend.pipeline.cli tests/golden/g06.musicxml --out tmp_out/s2a-cli-g06` | 7 sự kiện, PPQN 960, sai lệch khứ hồi 0 ms |
| Playwright MCP trên `http://localhost:5173/` | Hai lần mở, Console cuối phiên 0 lỗi, 0 cảnh báo. Đã kiểm tra giao diện desktop và khung hẹp, đã dừng dev server, cổng 5173 không còn listener |

### Kết quả trên trình duyệt

- `g03` đếm vào từ thời gian âm, lần lượt sáng hai đoạn nối ở mỗi lượt. Cả SVG và Karaoke chuyển “Một” sang “Hai” rồi về “Một” khi lặp A–B.
- Mã mẫu trong repo khác ví dụ trong yêu cầu. `g04` là sáo 6/8 đổi tempo, click nốt thứ hai chuyển sang khoảng 20,82 giây. `g05` có 18 bè, kiểm tra đủ 18 nốt sáng, 18 kênh Mixer và Solo ở cổng 2. `g06` có dây vi âm và trống. Khi tăng một bán cung, AudioWorklet nhận keyShift trên kênh tuyệt đối 0, 16, 17, 18, 19. Kênh 9 (Ch10) không nhận lệnh đổi tông.
- `g07` có tín hiệu audio tại cả bốn lần lấy mẫu khoảng 169, 669, 1.149, 1.635 ms. Chữ đang sáng trên SVG và Karaoke khớp tiếng Việt, CJK, Ả Rập và Do Thái. Đã sửa lỗi chồng chữ và cắt chuỗi 48 ký tự bằng căn lại dòng và đo chữ sau khi Noto tải xong. Tệp WAV tải thử có 705.736 byte, có dữ liệu âm thanh.
- Mẫu 160 ô nhịp được dàn thành 5 trang ở một kích thước desktop. Khi tua đầu, cuối và giữa, DOM có lần lượt 2, 2 và 3 SVG. Ở lần đo sau khi chỉnh placeholder, chiều cao vùng cuộn không đổi khi tua xa. Giấy chiếm khoảng 79,4% khung desktop thử nghiệm khi đóng Karaoke. Worker giữ tối đa 7 SVG.
- Đo tín hiệu Web Audio qua AnalyserNode và đối chiếu DOM cùng lệnh AudioWorklet. Chưa đo độ trễ âm học tại loa hoặc tai nghe Bluetooth thật. Sai lệch 0 ms của CLI chỉ áp dụng cho MIDI và JSON.

## Chạy sandbox

Từ thư mục gốc, dùng môi trường Python S1C đã cài và Node.js 20+ cho ứng dụng. Kiểm thử trực tiếp tệp TypeScript bằng Node cần bản hỗ trợ chạy TypeScript như Node 26 đã dùng ở trên.

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

- `predev` và `prebuild` dùng `scripts/prepare.mjs` để tạo bộ dữ liệu cục bộ khi cần. `npm.cmd run sandbox` biên dịch lại toàn bộ sau thay đổi compiler. Thư mục sinh `public/sandbox/` được bỏ qua trong Git. Ngoài 10 golden có hai bài tập piano tổng hợp 32 và 160 ô nhịp. File `timeline.json` bổ sung thứ tự ô theo lượt, các khoảng ngắt, tên stem và chỉ số nhịp từ Track 0 vì sync_map 2.1 chưa có những trường này.
- Ưu tiên `public/soundfonts/default.sf3`, dự phòng `default.sf2` có sẵn trên máy và cache IndexedDB. SF2 được Git bỏ qua, bản clone mới cần SoundFont cục bộ riêng. Cloud mới có giao diện tải theo GM program. WAV xuất bản expressive gốc qua OfflineAudioContext riêng, không áp dụng các thay đổi nghe thử. Menu tải có cả bản strict và từng stem.
- S1C đã chọn lời theo lượt. Khi thiếu ranh giới câu, Karaoke nhóm theo khoảng nghỉ, dấu câu, lượt và độ dài. Furigana, tầng lời bổ sung và cảnh báo theo ID phụ thuộc dữ liệu nguồn. Các golden hiện tại chưa có đủ dữ liệu để kiểm tra trực quan hết các nhánh này.
- Đồng hồ duyệt hai con trỏ cho từng luồng, chỉ xử lý mốc đi qua. Tua và quay lại tab dùng cây khoảng, chi phí O(log N + K) với K là số phần tử cần tô sáng. Thời gian khởi tạo Verovio phụ thuộc máy. Sandbox tái sử dụng một worker khi đổi bản.

## Mốc S1C

**Đạt gate S1C ngày 29/12/2026** trên Windows, Python 3.11.9 trong `.venv`, Verovio 6.5.0 và Node.js 26.14.0. Phạm vi theo yêu cầu lần này gồm cầu nối MEI, bộ ghi và đọc SMF 1, compiler, CLI, 10 mẫu chuẩn và kiểm thử thuộc tính. [PLAN.md](PLAN.md) vẫn dùng cách chia giai đoạn ban đầu.

## Kết quả xác minh S1C

| Kiểm tra | Kết quả |
| --- | --- |
| `.\.venv\Scripts\pytest.exe tests/test_s1c_compiler_golden.py tests/test_properties.py --tb=short` | 35/35 qua trong 9,92 giây, gồm 10 mẫu chuẩn, 6 ca tích hợp bổ sung và 19 ca thuộc tính hoặc nhị phân |
| `.\.venv\Scripts\pytest.exe --tb=short` | 223/223 qua trong 23,84 giây, gồm 188 ca cũ. Không bỏ qua ca nào |
| Kiểm tra độc lập 10 mẫu đã xuất | 78/78 nốt và dấu lặng khớp song ánh. Đã đọc lại 80 cặp Note-On/Off của bản expressive, 6 dòng lời, 10 bản strict và 29 stem. Sai lệch lớn nhất giữa MIDI và JSON sau khi lưu là khoảng 1,67 × 10⁻¹³ ms, dưới 0,5 ms |
| Kiểm định tài liệu | 10/10 MEI qua [Relax NG MEI 5.1](https://music-encoding.org/schema/5.1/mei-all.rng), 10/10 MusicXML trong MXL qua XSD 4.0 cục bộ |
| Chạy CLI trên `g01`, `g04`, `g06` | Đủ 6 nhóm đầu ra, tương ứng 5, 3, 7 sự kiện và 1, 1, 3 stem. Cả ba có sai lệch 0 ms. Kết quả CLI giống từng byte với lần biên dịch lại bằng Python |
| `python -m pip check`, `python scripts/check_env.py`, `npm.cmd run build` trong frontend | Không xung đột phụ thuộc, `APP_MODE=local`, TypeScript strict và Vite 6.4.6 thành công với 28 module |

## Chạy S1C

```powershell
.\.venv\Scripts\python.exe tests/golden/generate_golden.py
.\.venv\Scripts\python.exe -m backend.pipeline.cli tests/golden/g01.musicxml --out ./tmp_out/g01
.\.venv\Scripts\python.exe -m backend.pipeline.cli tests/golden/g04.musicxml --out ./tmp_out/g04
.\.venv\Scripts\python.exe -m backend.pipeline.cli tests/golden/g06.musicxml --out ./tmp_out/g06
```

- `DeterministicMidiCompiler().compile(source, out_dir)` nhận đường dẫn, bytes hoặc chuỗi XML. Mỗi thư mục kết quả có `output.mid`, `output_strict.mid`, `stems/track_NNN.mid`, `output.mei`, `clean.mxl` và `sync_map.json` v2.1. Stem giữ Track 0 của bản expressive cùng một track phát. Đầu ra tách theo part và cổng MIDI, với track riêng cho phần đệm hợp âm.
- `sync_map.json` đồng bộ với `output.mid`. `events` là các nốt MIDI thực phát, `notes` giữ thông tin cấu trúc để tô sáng, `lyrics` giữ lời đã chọn theo lượt. Nhiều nốt đồng âm cùng kênh có thể dùng chung một lần phát. Bảng ID bao gồm cả dấu lặng, nốt nối, các âm tiết và trang. Thời gian dùng `Fraction` đến khi chuyển mili giây sang số JSON.
- Verovio 6.5.0 cục bộ xuất MEI 6.0-dev. Cầu nối dùng bản sao MusicXML bỏ ID nguồn, chuẩn hóa divisions và tên bè, khớp 10 trường độc lập rồi kiểm tra trang và chiều rộng SVG trên MEI 5.1 đã chuẩn hóa. Đã thử hai luồng và bản 496 nốt trên hai trang. File Relax NG trong `tmp_out/mei-5.1.rng` chỉ dùng để kiểm định bổ sung trong phiên này. Compiler và pytest chạy cục bộ, không tải schema.
- Với `g07`, Verovio cảnh báo thiếu glyph và xử lý RTL theo chiều trái sang phải khi dựng SVG. Chuỗi tiếng Việt, CJK và RTL vẫn nguyên vẹn trong MIDI UTF-8 NFC và MEI. Chưa kiểm tra trình bày trên trình phát web hay phát thử trong DAW bên ngoài.

## Mốc S1B

**Đạt gate S1B ngày 29/12/2026** trên Windows, Python 3.11.9 trong `.venv` và Node.js 26.14.0. Phạm vi S1B theo yêu cầu lần này gồm từ điển 12 ngôn ngữ, khai triển timeline và hiện thực hóa ký âm. [PLAN.md](PLAN.md) vẫn đặt cầu nối MEI ở S1B và chia hai phần xử lý nhạc sang S1C và S2A. Cầu nối MEI 10 trường và bộ ghi SMF chưa được triển khai ở bước này.

## Kết quả xác minh S1B

| Kiểm tra | Kết quả |
| --- | --- |
| `.\.venv\Scripts\pytest.exe tests/test_s1b_realizer.py --tb=short` | 68/68 qua trong 4,00 giây, gồm kiểm thử thuộc tính với Hypothesis |
| `.\.venv\Scripts\pytest.exe --tb=short` | 188/188 qua trong 16,76 giây, gồm 78 ca S0, 42 ca S1A và 68 ca S1B. Không bỏ qua ca nào |
| Mẫu tổng hợp qua sanitizer, unfolder và realizer, 120 ô nhịp 4/4, mỗi ô 28 nốt dài 1/7 phách đen, BPM = 64 + (chỉ số ô mod 80) | 3.360 nốt, PPQN 1.680, tick cuối 806.400. Sai lệch ở cuối bản là 0 µs so với tổng độc lập trên tempo nguyên. Phép đo thực hiện trước khi ghi SMF |
| `python -m pip check` và `python scripts/check_env.py` | Không xung đột phụ thuộc, Partitura đọc được MusicXML, `APP_MODE=local` |
| `npm.cmd run build` trong frontend | TypeScript strict và Vite 6.4.6 thành công, 28 module |

## Cách dùng và giới hạn S1B

```python
from backend.pipeline.sanitizer import DeterministicSanitizer
from backend.pipeline.unfolder import ScoreUnfolder
from backend.pipeline.realizer import CompilerConfig, ScoreRealizer

clean = DeterministicSanitizer().sanitize(xml)
timeline = ScoreUnfolder().unfold(clean)
expressive = ScoreRealizer().realize(timeline)
strict = ScoreRealizer(CompilerConfig(mode="strict_quantized")).realize(timeline)
```

- Từ điển có đủ 128 mã chương trình GM, 47 nốt bộ gõ 35–81 và các bí danh trong 12 ngôn ngữ. Danh mục chuẩn dùng tiếng Anh. Các bảng địa phương chứa các tên thường gặp. Tra cứu chuẩn hóa NFC, chữ hoa thường và dấu chấm trong viết tắt.
- `timeline.measures` lưu thứ tự phát. `measure_duration_q` và `local_scale` dùng khóa `(part_id, measure_seq_idx)` với chỉ số ô từ 0. Các part có cùng số ô và không có `non-controlling="yes"` được coi là thẳng vạch, với part đầu làm chuẩn. Trường hợp còn lại dùng hợp các vạch theo thời gian tuyệt đối và báo `E405_NON_ALIGNED_POLYMETER`. Bộ khai triển chặn số lần lặp vượt 1.024 và đường phát vượt 100.000 trạng thái.
- Sanitizer giữ đầu tie không có đích dưới dạng `tied type="let-ring"` và để unfolder ghép tie sau khi đi qua volta. `timeline.events` giữ cả nốt tiếp nối và nốt lặng. `timeline.notes` gom chuỗi tie. Truyền hai ánh xạ `mei_ids` và `mei_syl_ids` vào `unfold` khi có cầu nối. Hiện tại ID nốt MusicXML được dùng làm ID hiển thị dự phòng. ID âm tiết MEI chưa ánh xạ có giá trị `None`.
- `Performance` chứa nốt, tempo, nhịp, CC, đổi chương trình, pitch bend, khoảng caesura và cảnh báo. Vị trí nhạc và thời gian mili giây dùng `Fraction`. Các đoạn `tied_visual_segments` tích phân theo tick và tempo nguyên. Chế độ strict giữ tempo ghi rõ, dịch giọng, nốt hoa mỹ và pedal, bỏ diễn giải tốc độ, swing, rải hợp âm, hoa văn và co ngắn do articulation.
- Mặc định `written_octaves=True` áp dịch quãng tám vào cao độ ghi. Với nguồn đã mã hóa quãng tám phát trong `pitch`, đặt `written_octaves=False` để tránh dịch lần hai theo [quy ước octave-shift của MusicXML 4.0](https://www.w3.org/2021/06/musicxml40/musicxml-reference/elements/octave-shift/). Dịch giọng bằng `transpose` vẫn có hiệu lực. Khoảng nghỉ caesura mặc định bằng 1/2 phách đen.
- Cổng vi âm nằm ngay sau cổng cơ sở cao nhất. Dùng tối đa 15 kênh, bỏ qua kênh 9. Khi hết kênh, các nốt có cùng nguồn, bank, chương trình và bend có thể dùng chung kênh. Nếu không còn kênh tương thích, realizer báo lỗi rõ ràng.

## Kết quả xác minh S1A

| Kiểm tra | Kết quả |
| --- | --- |
| `.\.venv\Scripts\pytest.exe tests/test_s1a_sanitizer.py` | 42/42 qua trong 3,67 giây |
| `.\.venv\Scripts\pytest.exe` | 120/120 qua trong 8,44 giây, gồm 78 ca S0 và 42 ca S1A, không bỏ qua ca nào |
| `get_musicxml40_schema()` đo bằng `perf_counter_ns` trong tiến trình mới | Lần đầu 29,0348 ms, lần hai 0,0104 ms, cùng một đối tượng. Kiểm thử cache vẫn qua khi thư mục XSD được trỏ sang đường dẫn không tồn tại sau khởi động |
| Kiểm tra bổ sung với 240 mẫu nhiều bè sinh cục bộ, seed 22 | XML giống từng byte khi chuẩn hóa lần hai trên cả 240 mẫu. Đã thêm ca hồi quy về tách bè, thứ tự dấu hóa và nhận diện ô lấy đà |
| `python -m pip check` và `python scripts/check_env.py` | Không xung đột phụ thuộc, Partitura đọc MusicXML, `APP_MODE=local` |
| `npm.cmd run build` trong frontend | TypeScript strict và Vite 6.4.6 thành công, 28 module |

## Cách dùng và phạm vi S1A

- `backend.pipeline.ingestion.ingest(source)` nhận `bytes` hoặc `pathlib.Path`, trả về MusicXML partwise UTF-8 NFC hoặc `StructuredError`. Đã chạy trực tiếp MusicXML, MXL, MEI qua Verovio 6.5.0 trên hai luồng, ABC và Kern qua converter21 4.0.1. Đã cố định music21 9.9.2 trong môi trường và requirements vì bộ đọc metadata ABC gọi API không còn trong music21 10.5.3.
- Chưa có MuseScore CLI trên máy và chưa cấu hình `MUSESCORE_CLI_PATH`. Đã kiểm tra lỗi E303 có hướng dẫn và mô phỏng `run_guarded` cho cả MSCZ và MSCX để kiểm tra đối số, thư mục ASCII, đọc đầu ra và dọn tệp. Chưa chạy xuất MusicXML bằng MuseScore thật.
- `DeterministicSanitizer().sanitize(xml)` trả về bytes đã kiểm định. Ba tệp `musicxml.xsd`, `xml.xsd` và `xlink.xsd` dùng [bộ W3C MusicXML v4.0](https://github.com/w3c/musicxml/tree/v4.0/schema) thay cho bản nháp 4.1. FastAPI nạp schema khi khởi động, mỗi tiến trình dùng một bản trong bộ nhớ.
- Tạo một sanitizer cho mỗi job. Chỉ số ô và chỉ số nốt theo khuông và bè bắt đầu từ 0. Đọc `lyric_ids`, `cue_note_ids`, `ossia_staves`, `ossia_note_ids`, `rhythm_warning` và `sanitization_log` ngay sau lần chạy. Không thêm thuộc tính tùy biến vào XML. S1A đánh dấu các nốt cần loại khỏi phát nhạc để giai đoạn hiện thực hóa MIDI sử dụng.
- Kiểm toán bằng `Fraction` mặc định nhịp 4/4 và divisions 1 nếu chưa có khai báo. Ô thiếu phách được bù lặng ẩn. Ô thừa phách giữ nguyên nốt và dùng `backup` khi con trỏ vượt cuối ô. Cả hai được ghi cảnh báo. Với ô lấy đà không có dấu hiệu rõ ràng, chỉ suy diễn khi các bè ở ô đầu cùng ngắn và các bè tương ứng ở ô kế đủ nhịp.
- `backend/data/multilingual_lexicon.json` cung cấp từ điển khởi đầu cho 12 ngôn ngữ, chương trình GM và kênh bộ gõ đếm từ 0, thuật ngữ biểu diễn và tên nốt hệ Đức.

## Kết quả S0 ngày 29/12/2026

| Kiểm tra | Kết quả |
| --- | --- |
| `python -m pip install -r backend/requirements-core.txt` và `python -m pip check` | Cài thành công, không thiếu hay xung đột phụ thuộc |
| `python scripts/check_env.py` | 12 gói lõi nhập được, Partitura đọc được MusicXML, không có mido, python-rtmidi, PyMuPDF hay homr |
| `pytest tests/test_s0_scaffold.py` | 78/78 qua trong 8,98 giây, không bỏ qua ca nào |
| `npm run build` trong frontend | TypeScript strict và Vite 6.4.6 thành công, 28 module |
| `npm audit` trong frontend | 0 cảnh báo lỗ hổng tại thời điểm kiểm tra |
| `scripts/dev.ps1` | `/api/health` trả `ok` ở 8000 và qua proxy 5173. Sau Ctrl+C, cả 4 PID đã thoát, không còn cổng lắng nghe |

Đã kiểm tra định dạng đầu vào, giới hạn ZIP, Zip Slip, XML Billion Laughs, DNS hỗn hợp, HMAC, hạn token SSE 900 giây, 20 mã lỗi và phân số trong SyncMap v2.1. Kiểm thử SQLite bao gồm tranh chấp khi tạo job, ghi liên tiến trình bằng spawn, đọc bù after_id và phục hồi khi khởi động. Kiểm thử CLI bao gồm timeout, hủy theo job_id và trường hợp tiến trình cha thoát sớm.

## Cài mới trên Windows

Chạy từ thư mục gốc bằng PowerShell. Khi nâng cấp từ S0, cài lại `backend/requirements-core.txt` trong môi trường hiện có để nhận đúng phiên bản music21.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe scripts/build_partitura.py
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-core.txt
.\.venv\Scripts\python.exe -m pip check
Push-Location frontend
try {
    npm.cmd ci
    npm.cmd run build
} finally {
    Pop-Location
}
.\.venv\Scripts\python.exe scripts/check_env.py
.\.venv\Scripts\pytest.exe
.\scripts\dev.ps1
```

Partitura 1.9.1 gốc phụ thuộc trực tiếp vào mido và nạp mô-đun MIDI khi import. Script kiểm tra SHA-256 mã nguồn trước khi dựng `partitura==1.9.1+s2m1` trong `.wheels/`. Bản này tắt các hàm đọc và ghi MIDI của Partitura. Cần dựng lại wheel trước khi cài trên bản clone mới. `backend/prohibited.txt` chặn cài bắc cầu các gói bị cấm.

## Phạm vi ứng dụng

- Cấu hình mặc định chạy local. Có thể sao chép `.env.example` thành `.env` để tùy chỉnh. Không sử dụng khóa rỗng cho các hàm ký.
- Khi khởi động, một API cục bộ duy nhất đánh dấu job queued/running còn sót là failed, xóa liên kết cache của chúng để cho phép thử lại và dọn artifact quá TTL. Tệp SQLite nằm ngoài thư mục artifact.
- Giao diện S0 hiển thị trạng thái API. Luồng nhập, chuẩn hóa và biên dịch đến S1C dùng được trong Python và qua CLI. Worker pool, SSE qua HTTP, trình phát web, OMR và cloud thuộc các bước sau. Chưa cài môi trường OMR. Chưa chạy thử nhánh Linux hay Python 3.12.
