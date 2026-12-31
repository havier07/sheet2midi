# Sheet2Midi · OPT-1 ngày 01/01/2027

## Kiểm tra Noir trên Windows

Hai bản `tests/fixtures/Noir.pdf` và `tmp_samples/Noir.pdf` trùng SHA-256. Mỗi trang chỉ vẽ một ảnh 2.100 × 3.069 px, không có chữ PDF hay đường vector. Từ điển tài nguyên có ba XObject nên giữ nguyên điều kiện an toàn và dựng ảnh bằng PDFium. Cả ba trang đi qua nhánh scan. HOMR CPU trong `.venv-homr` nhận lần lượt 12, 12 và 4 khuông, trả 17 + 18 + 6 ô sau 63,87, 66,69 và 50,73 giây.

| Đối chiếu với `tmp_out/s4c-check` | Trước | Sau |
| --- | --- | --- |
| M1 | Không có metronome hoặc sound tempo | MusicXML có `quarter`, `per-minute=88` và `sound tempo="88"`. MEI và SVG Verovio hiện ♩ = 88. Cả hai MIDI có 681.818 µs/phách đen ở tick 0 |
| M18 và M36 | Mỗi ô lặp hai khóa, hóa biểu và 4/4 | Không còn khối `attributes` ở hai ô. Vẫn có đổi khóa khuông 2 sang Sol ở M40 và trở lại Fa ở M41 |
| Mực ở phần thân chữ 音乐 | 1.552, 1.559 và 1.518 pixel xám dưới 200 | Cả ba vùng còn 0 pixel dưới 200. Dòng kẻ qua chữ trang 1 liên tục, cùng mức xám với đoạn bên trái. Đã xem lại nét nối trang 2 và đầu nốt trang 3 |
| M10 tay trái | 8 nốt có cao độ | 8 nốt cùng cao độ và trường độ. Không tái hiện được nốt ma trong XML cũ. Không xóa nốt suy đoán |
| Kiểm toán trường độ | 14 cảnh báo ở 7 ô | Vẫn còn 14 cảnh báo ở M4, M8, M10, M22, M32, M34, M38. M10 có 11/2 phách đen trên nhịp 4/4. Chưa có bản chép chuẩn độc lập |

Đã đối chiếu vị trí ô, khuông, bè, cao độ và trường độ của từng nốt HOMR trên cả ba trang với bản cũ. Mã cuối dựng lại đúng từng pixel Gray8 đã đưa vào HOMR. Ghép và biên dịch lại từ XML thô của lượt chạy mới. Đọc lại `clean.mxl` đạt XSD 4.0, 41 ô, 859 ID khớp, 807 sự kiện, PPQN 960, sai lệch khứ hồi tối đa 6,67 × 10⁻¹² ms. Kết quả cục bộ ở [tmp_out/opt1/compiled](tmp_out/opt1/compiled/), ảnh và XML thô ở `tmp_out/opt1/p1` đến `p3`. Các tệp này được Git bỏ qua.

## Thực hiện và giới hạn

- PDF vector sạch dựng trực tiếp ở kích thước làm việc trên khổ lớn, lấy mẫu ngang để đo khuông và dùng ngưỡng cố định cho mặt nạ định tuyến. Giữ 300 DPI cho API triage mặc định và 400 DPI cho vùng lỗi CMap. PDF có ảnh lẫn chữ vẫn dùng ngưỡng cục bộ. UVDoc, khử bóng và dò nghiêng vốn đã được bỏ qua trên vector.
- Trên PDF có chữ, ẩn đối tượng watermark trong bộ nhớ trước khi dựng ảnh. Trên PDF scan, dùng ảnh tích phân tìm cụm mực, xác nhận bằng OCR CJK cục bộ, nội suy nền theo cột và khôi phục dòng kẻ dựa vào hai bên. Dùng hình dạng nét chạm mép trên để bảo vệ đầu nốt và beam. Người dùng giữ nguyên tệp nguồn. Bộ lọc nhận diện các nhãn `音乐`, `音樂`, `watermark` và chữ ở lề, chưa kiểm chứng mọi phông hoặc watermark tùy ý.
- Tìm cặp nét dấu bằng khi OCR mất dấu, phân tích đầu nốt, thân, cờ và chấm dôi phía trái. Khi không rõ, dùng nốt đen. Neo theo hệ và độ rộng ô nhịp. Nếu thiếu độ rộng, chia đều các ô trong hệ. Dùng phép quy đổi `Fraction` của compiler cho sound. Loại khai báo trùng sau khi ghép và biểu quyết hóa biểu. Giữ khai báo kế thừa ẩn khi thiếu dữ liệu ở dấu lặp hoặc khi chuyển phạm vi từng khuông. Đổi phiên bản khóa cache job PDF, ảnh và upload trực tiếp để tránh trả kết quả cũ.

## Đo hiệu năng

So với mã ở HEAD trước OPT-1, cùng máy và tệp, đo bằng `perf_counter`. Cột sau lấy trung vị từng trang trong 7 lượt, tính cả mở, dựng PDF và CV. Không tính engine và ghi PNG.

| Mẫu vector | Trước, ms/trang | Sau, ms/trang | Số khuông trước và sau |
| --- | --- | --- | --- |
| Für Elise | 1.244,55 / 1.104,80 / 1.162,66 | 46,08 / 38,40 / 30,40 | 12 / 14 / 10 |
| Crush | 1.005,34 / 722,42 | 33,18 / 16,82 | 16 / 4 |

Riêng đo khuông, chuẩn hóa và tạo mặt nạ sau dựng ảnh mất 5,80–17,15 ms. Khi tính cả PDFium, lượt đầu trang 1 là 52,30 và 51,37 ms. Lượt chậm nhất trong 7 lần đo là 74,43 ms. **Chưa bảo đảm dưới 50 ms ở mọi lượt**. Mốc này chỉ áp dụng cho vector sạch.

Trên vùng Gray8 1.800 × 2.719 px, tính trung bình và độ lệch chuẩn bằng `integral2` mất khoảng 166 ms so với 80 ms bằng `boxFilter` và `sqrBoxFilter`. Chọn bộ lọc hộp cho Niblack, Sauvola và Wolf. So với mã cũ, trung vị 5 lượt đo khuông giảm từ 50,02 xuống 10,74 ms, khử nền từ 220,80 xuống 127,37 ms và Sauvola từ 164,02 xuống 70,08 ms. Ảnh khử nền khác 11 trên 4.894.200 pixel, mặt nạ Sauvola giống từng pixel. Giữ Sauvola mặc định cho ảnh scan và tên trường `binary_wolf`. Có hàm Wolf riêng cho scan cũ.

## Kiểm thử OPT-1

- `.venv/Scripts/pytest.exe tests/test_opt1_noir_fixes.py -q --tb=short` qua 18/18 trong 8,09 giây, gồm ảnh scan thật, PDF vector tổng hợp, giao điểm dòng kẻ, hình thái glyph, tempo nhiều hệ, đổi khóa và phép tính Wolf.
- `.venv/Scripts/pytest.exe -q --tb=short` qua **425/425 trong 98,27 giây**, gồm đủ 407 ca cũ và 18 ca OPT-1. Không bỏ qua ca nào. `git diff --check` qua.
- `.venv/Scripts/pytest.exe -q tests/qa_benchmark.py --tb=short` qua 14/14 trong 11,69 giây.
- `.venv/Scripts/python.exe -m backend.pipeline.cli tests/golden/g06.musicxml --out tmp_out/opt1/g06` xuất 7 sự kiện, PPQN 960, sai lệch 0 ms. `npm.cmd --prefix frontend run build` qua TypeScript và Vite 6.4.6, bước Vite mất 22,64 giây.
- Ruff trên các mô-đun pipeline đã sửa và test mới còn SIM102 tại `_dark_screen.trim` có sẵn từ HEAD, ngoài phạm vi OPT-1.

# Sheet2Midi · S5B ngày 30/12/2026

**Đạt các gate kiểm thử cục bộ của S5B.** Giữ nguyên `.env` hiện có. Chưa triển khai dịch vụ công khai, chưa gọi GPU trả phí và chưa chạy container Linux.

## Kiểm chứng

| Lệnh hoặc phép thử | Kết quả |
| --- | --- |
| `.venv/Scripts/pytest.exe tests/test_s5b_cloud_adapters.py -q --tb=short` | 19/19 qua trong 5,04 giây. Kiểm tra chữ ký của cả bốn Protocol đồng bộ trong `backend/core/ports.py`, ký thật bằng botocore với khóa giả, kiểm tra kích thước và hash, Redis REST giả lập thực thi Lua, tranh chấp ngân sách, đổi tháng, ngắt GPU, hủy, chuyển CPU, ABC từ Legato, kết nối lại asyncpg và vòng đời local → cloud → local |
| `.venv/Scripts/pytest.exe -q --tb=short` | 407/407 qua trong 119,50 giây, gồm 10 golden, 10 adversarial và Hypothesis |
| `.venv/Scripts/pytest.exe -q tests/qa_benchmark.py --tb=short` | 14/14 qua trong 7,98 giây, dùng dữ liệu đối chiếu ngoại tuyến |
| `.venv/Scripts/python.exe -m backend.pipeline.cli tests/golden/g06.musicxml --out tmp_out/s5b/g06` | 7 sự kiện, PPQN 960, sai lệch khứ hồi tối đa 0 ms |
| `npm.cmd --prefix frontend run build` | TypeScript strict và Vite 6.4.6 qua, 2.280 module trong 14,81 giây ở bước Vite. `frontend/dist/` có 521 tệp, 12 mẫu, tệp lớn nhất 8.223.102 byte, không có SF2, .env hoặc source map |
| Bản sao sạch, `npm ci` và `CF_PAGES=1 npm run build` với URL thử | Dựng lại sandbox trong môi trường Python chỉ có phụ thuộc của frontend. Vite 12,59 giây. Đã kiểm tra URL API trong JS, tên miền trong HTML và robots, kích thước và số tệp. Chạy trên Windows với Node 26 và Python 3.11, chưa chạy trên hạ tầng Pages |
| `node --test tests/player.test.mjs tests/s3.sdk.mjs tests/s5b.sdk.mjs` trong frontend | 12/12 qua. SDK gửi đúng thứ tự trang, không chuyển khóa API sang S3. Có cảnh báo localStorage ngoài trình duyệt |
| PostgreSQL 17.12 tạm trên loopback | 20 yêu cầu trùng chạy đồng thời chỉ tạo 1 job. Đã kiểm tra phục hồi job đang chạy. Hai lần chạy trọn luồng FastAPI với worker Windows spawn, Postgres thật và S3/Redis REST giả lập qua HTTPS đều qua PUT, 7 sự kiện SSE, cache, tải MIDI, PATCH lên bản 2 và 409 với bản cũ. Đã dừng PostgreSQL |
| Docker Compose độc lập v5.8.1 | `config -q` qua với cả local và cloud. Máy không có Docker Engine hoặc WSL, chưa build/chạy image, chưa chứng thực ARM64 hay kiểm tra JVM bên trong container |
| Kiểm tra khác | `pip check`, `scripts/check_env.py` ở local, Ruff trên `backend/adapters/cloud` và test S5B, `git diff --check` đều qua. Import được cả hai định nghĩa ứng dụng Modal |

Bộ duyệt tự động đã chặn lệnh dọn đệ quy các môi trường thử. Khoảng 595 MiB còn trong `tmp_out/` (các thư mục `s5b-static`, `s5b-pages`, `s5b-pg`, `s5b-ssl`, tệp `s5b-compose.exe` và `check_s5b.py`). Git và bản build đều loại các tệp này. PostgreSQL tạm đã tắt.

## Đổi chế độ

- Local dùng lại SQLite WAL, đĩa và worker spawn. Để chạy cloud, cài thêm `.venv/Scripts/python.exe -m pip install -r backend/requirements-cloud.txt` sau core và OMR. Để chạy bộ test, dùng `backend/requirements-cloud-test.txt` thay cho gói cloud đơn lẻ. File này thêm fakeredis và Lua.
- Điền nhóm S5B trong [.env.example](.env.example) vào `.env` riêng. Cần `API_KEY`, `NEON_DATABASE_URL` dạng PostgreSQL DSN có TLS, `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN`, `R2_ENDPOINT_URL`, `R2_REGION`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`. Với R2, dùng endpoint S3 của tài khoản và region `auto`. Với B2, dùng endpoint S3 và region của bucket. Dùng bucket riêng, cho phép đọc, ghi, liệt kê và xóa trong phạm vi ứng dụng.
- Đặt `APP_MODE=cloud`, khởi động lại API và kiểm tra `GET /api/health`. Đổi lại `APP_MODE=local` và khởi động lại để dùng dữ liệu cũ. Hai chế độ có kho dữ liệu riêng. Mỗi cơ sở dữ liệu dùng **một tiến trình API điều phối**. Khi khởi động, bộ phục hồi đánh dấu job queued/running còn sót là failed. Neon dùng pool asyncpg và thử kết nối lại một lần trước COMMIT. Trạng thái và sự kiện cuối được ghi cùng giao dịch. Redis Streams giữ lịch sử, chu kỳ đọc SSE cloud tối thiểu 1,5 giây. Nếu Redis mất kết nối, SSE có thể thiếu bước trung gian nhưng vẫn lấy được trạng thái cuối từ Neon.
- Dọn tệp quá TTL khi khởi động. Nên cấu hình vòng đời cho prefix `sheet2midi/` trên bucket nếu chạy liên tục, kể cả phiên bản cũ trên kho có versioning. Đặt `WEBHOOK_SECRET` khi bật callback.

## Tải trực tiếp

- Với HTTPS và Web Crypto, giao diện tự dùng đường trực tiếp ở cloud khi tổng dung lượng từ **4 MiB**. SDK ngoài dùng `submitJob(files, {directUpload:true})`. Giới hạn mặc định 25 MiB cho tổng đầu vào vẫn áp dụng. Bucket cần CORS cho origin giao diện, phương thức PUT và hai header `Content-Type`, `x-amz-meta-sha256`.
- Gửi `POST /api/v1/uploads/presign` kèm khóa API và JSON gồm `content_length` theo byte cùng `sha256` dạng 64 ký tự hex thường. Dùng PUT với `url`, `headers` trả về và File gốc. Trình duyệt tự đặt Content-Length. URL hiệu lực 900 giây. Gửi multipart `POST /api/v1/jobs` chỉ chứa `upload_key` lặp theo thứ tự trang, `filename` và các tùy chọn cần thiết.
- SigV4 ký độ dài và metadata SHA-256. [R2 có giới hạn với SHA-256 toàn đối tượng](https://developers.cloudflare.com/r2/api/s3/api/). Kho có thể chấp nhận dữ liệu sai hash. API kiểm tra HEAD, worker tải dữ liệu từ kho và so lại số byte cùng SHA-256 trước khi nhận dạng hoặc biên dịch job mới. Sai khớp trả E106. Không truyền nội dung tệp qua FastAPI trong bước tải trực tiếp. Worker vẫn dùng RAM để xử lý. Cache trực tiếp dựa trên digest đã khai báo và tùy chọn, tách riêng với cache multipart.

## GPU và chi phí

- HOMR T4 dùng `modal deploy backend/adapters/cloud/modal_worker.py`. Đặt `MODAL_TOKEN_ID`, `MODAL_TOKEN_SECRET` cho backend. Giữ `MODAL_APP=sheet2midi`, `MODAL_FUNCTION=homr_t4`, `MODAL_GPU=T4`. Nếu thiếu thông tin Modal, cloud dùng Audiveris CPU.
- Tùy chọn [Legato 2](https://huggingface.co/guang-yang/legato-2) dùng `modal deploy backend/adapters/cloud/legato_worker.py`, `MODAL_APP=sheet2midi-legato`, `MODAL_FUNCTION=legato_l4`, `MODAL_GPU=L4`. Ảnh Docker cho hàm Modal tách riêng. Worker chuyển ABC qua converter21 và kiểm tra MusicXML. Các trang phức tạp hoặc có khuông một dòng vẫn đi qua Audiveris.
- Trước `Function.spawn()`, Lua kiểm tra và đặt trước tối đa 30 giây bằng `INCRBY` trên hai bộ đếm theo tháng UTC. Nếu lượt mới chạm 90% của 120.000 giây hoặc 30 USD (27 USD), hoặc Redis lỗi, báo E501 và chuyển CPU. Thành công hoàn lại phần chưa dùng theo thời gian chờ thực đo làm tròn lên giây. Khi timeout hoặc không rõ kết quả, giữ nguyên phần đặt trước. Đơn giá dự phòng 250 và 350 micro-USD/giây có thể chỉnh theo [bảng giá Modal](https://modal.com/pricing). Đây là ước tính của ứng dụng, không đảm bảo hóa đơn bằng 0. Chưa đo thời gian T4/L4 thực hoặc xác nhận mốc 5 giây/trang.

## Docker và Cloudflare Pages

- Tại gốc repo chạy `docker compose up --build -d` với Docker Compose hỗ trợ `env_file.required`. Mở `http://127.0.0.1:8080`. Nginx proxy API và SSE, API không công bố cổng riêng, có healthcheck và volume `sheet-data`. Image dùng Java 25, dựng Audiveris 5.11.0 từ mã nguồn, cô lập HOMR CPU và tải trọng số khi build. Thư mục `models/` được gắn chỉ đọc. Trên VPS đặt TLS reverse proxy trước cổng 8080. Không đưa khóa vào lệnh build frontend.
- Pages dùng root `frontend`, lệnh `npm run build`, đầu ra `dist`. Đặt `VITE_SITE_URL` và `VITE_API_URL` là hai origin HTTPS, thêm origin Pages vào `CORS_ORIGINS` của API. Nếu cùng origin, bỏ trống URL API. Vite dọn dist trước khi ghi và dùng SF3 của alphaTab kèm giấy phép để đáp ứng [giới hạn 25 MiB mỗi tệp](https://developers.cloudflare.com/pages/platform/limits/). Cần giữ thư mục backend và tests/golden trong checkout để dựng mẫu từ đầu. Chưa kiểm tra tài khoản R2/B2, Neon, Upstash hoặc Modal thật.

# Sheet2Midi · S5A ngày 30/12/2026

## Sửa nhanh trên web

- Sau khi nhập tệp, chọn **Sửa** trên thanh công cụ. Bấm nốt hoặc dấu lặng để chọn. ↑ và ↓ dịch từng bán cung, ← và → chuyển sự kiện. Phím 1–7 lần lượt chọn nốt tròn, trắng, đen, móc đơn, kép, ba, bốn. Chọn trường độ chèn rồi bấm **+ Nốt** hoặc **+ Lặng** để chèn sau nhóm đang chọn. Nút **Nối nốt** bật hoặc tắt nối với cao độ tương ứng của nhóm kế tiếp trong cùng bè. Bấm âm tiết để chọn lời và sửa trực tiếp. Xóa hết chữ để bỏ dòng lời của nốt.
- Ảnh và PDF dùng `preview.png`, `preview-2.png`… sau xử lý chiều ảnh của S4A. Tọa độ trái, trên, phải, dưới nằm trong [0, 1]. Khi bấm ô cảnh báo nhịp hoặc chữ cảnh báo, khung đỏ tự cuộn và phóng to. Ưu tiên hộp chữ OCR trùng nội dung, sau đó dùng vùng ô nhịp. Khi thiếu tọa độ đầu nốt, giao diện ghi rõ vị trí ước tính theo khuông và độ rộng ô. Tệp ký âm không có ảnh nguồn chỉ hiện Clean Sheet.
- `JobProgressPanel` chỉ hiện thời gian thực với chặng đã kết thúc. Chặng chờ hiện “khoảng …”, chặng chạy hiện “Đã … · Còn khoảng …” hoặc “đang hoàn tất...” khi vượt dự kiến.

## Giao thức và lưu phiên bản

- `PATCH /api/v1/jobs/{job_id}/score` nhận mảng 1–128 thao tác. Gửi `If-Match` bằng `score_version` hiện tại trong `sync_map.json`. Dùng khóa API nếu máy chủ yêu cầu. Thiếu phiên bản hoặc phiên bản cũ trả HTTP 409, mã E404. Nạp lại phiên bản mới trước khi sửa tiếp. Các job trước S5A cần nhập lại để có dữ liệu biên tập.
- Lấy `note_id` từ `timeline.json → editor`, bao gồm dấu lặng, hợp âm và nốt nối. Mọi ID trong một yêu cầu thuộc cùng phiên bản. Sau khi lưu, đọc lại ID vì chèn hoặc xóa có thể đổi thứ tự. `pitch` là cao độ MIDI viết, 0–127. `duration_q` dùng số nguyên hoặc chuỗi phân số theo đơn vị nốt đen. API chấp nhận `position` là `before` hoặc `after` cho thao tác chèn, mặc định `after`.

```json
[
  {"op":"UPDATE_PITCH","note_id":"n_P1_m0_s1_v1_0000","pitch":61},
  {"op":"UPDATE_LYRIC","note_id":"n_P1_m0_s1_v1_0000","verse":"1","text":"Tôi"}
]
```

- `VoiceTimeline` bỏ phần bù do lần kiểm toán trước sinh ra, giữ trường độ hữu tỉ và hiệu chỉnh backup khi độ dài bè thay đổi. Sau Sanitizer, XSD và biên dịch, máy chủ công bố cả thư mục phiên bản qua SQLite. Kết quả gồm MEI, MIDI expressive/strict, stem, MXL, timeline và sync_map 2.1. Lỗi giữa chừng giữ bản đã công bố. Sau lần chỉnh đầu, tải lại tệp gốc tạo job riêng. API trả trực tiếp MEI, MIDI base64, timeline và sync của phiên bản mới.
- Web dùng bản sao MEI tạm để hiển thị cao độ, trường độ và lời trong 200 ms gom thao tác. SpessaSynth phát thử nốt qua AudioWorklet hiện có. Khi lưu xong, trình phát dùng MIDI và dữ liệu đồng bộ đã kiểm định. Khi bị từ chối, bản xem trước bị hủy và có thông báo.

## Đánh giá kép

- `.venv/Scripts/pytest.exe tests/qa_benchmark.py` qua **14/14 trong 10,56 giây**. Dùng `-s` để in số liệu từng mẫu. `musicdiff` 5.2 so bản chuẩn với MusicXML đọc lại từ MXL. `mir_eval` 0.8.2 so cao độ và thời điểm bắt đầu của nốt đọc từ MIDI, không chấm thời điểm nhả. F1 dùng phím MIDI, không đo pitch bend. Có kiểm tra độ nhạy với sai cao độ, lệch 25 ms và ô bị thiếu một phách trước khi bù lặng.

| Nhóm | OMR-NED | F1 ±10 ms | F1 ±50 ms | Cảnh báo nhịp |
| --- | ---: | ---: | ---: | ---: |
| 8 golden ngoài g06, g07 | 0 | 100% | 100% | 0 |
| g06 | 0,095238 | 100% | 100% | 0 |
| g07 | 0,031250 | 100% | 100% | 0 |
| HOMR steps và skips | 0 | 100% | 100% | 0 |

- 10 golden dùng 80 sự kiện đối chiếu từ sandbox trước S5A trong `tests/golden/playback.json`. Hai bài tập gốc ở `tests/omr` có ảnh dựng bằng Verovio và Chrome, MusicXML chuẩn và kết quả HOMR CPU cô lập đã lưu. Benchmark đọc lại kết quả để chạy ngoại tuyến. Không suy rộng tỷ lệ này sang các tệp người dùng trong `tmp_samples` vì chưa có bản chép chuẩn độc lập.

## Kiểm chứng

- `.venv/Scripts/pytest.exe -q --tb=short` qua **388/388 trong 95,06 giây**. Bộ hồi quy có 10 golden, 10 ca đối kháng mới, Hypothesis, kiểm tra hai PATCH tranh chấp, hoàn tác yêu cầu lỗi, hợp âm, backup và hai trang OCR. Ca kiểm tra tọa độ chữ riêng dùng token OCR giả lập, không chạy nhận dạng chữ thật.
- `npm.cmd --prefix frontend run build` qua TypeScript strict và Vite 6.4.6, 2.279 module trong 15,46 giây ở bước Vite. `node --test tests/player.test.mjs tests/s3.sdk.mjs` trong frontend qua 11/11. `.venv/Scripts/python.exe -m backend.pipeline.cli tests/golden/g06.musicxml --out tmp_out/s5a/g06` xuất 7 sự kiện, PPQN 960, sai lệch khứ hồi 0 ms.
- Chrome với bản build và API riêng. `node tests/s4c.browser.mjs` qua các kiểm tra tải về, menu di động, đồng hồ, sao chép lỗi E311. SSE mô phỏng cho hai chặng hoàn tất chỉ hiện `3s` và `35s`, chặng chờ hiện `khoảng 15s` và chặng chạy đếm ngược.
- `node tests/s5a.browser.mjs` trong frontend với `S5A_URL`, `S5A_KEY` và `S5A_OMR=1` trỏ về API thử phục vụ cả frontend. Qua cả 7 thao tác, kiểm tra tải lại MIDI, phát sau khi thoát, nối nốt, khung ảnh và cuộn theo cảnh báo trên `steps.png` qua HOMR thật. Chủ động rút ngắn nốt và nhập chữ chứa U+FFFD để tạo hai cảnh báo. Dùng SF2 dự phòng vì máy không có SF3.
- Lần chạy riêng cuối với `g07`, từ phím ↑ đến tín hiệu AnalyserNode là **20,2 ms**, đến dấu thăng trên SVG Verovio là **123,1 ms**. Chín PATCH trên `g07` và `steps.png` mất 118–390 ms mỗi lần, chưa cộng thời gian gom 200 ms. Đã đối chiếu MIDI qua sync và kiểm tra cao độ cùng dấu thăng của bản MEI máy chủ. Không đo tại loa hoặc tai nghe.
- Mốc dưới 500 ms đạt cho phản hồi sửa cao độ trên các lần chạy riêng, không đảm bảo mọi lần lưu. Trước khi thêm xem thử, phản hồi hình từng vượt 1 giây. Khi vừa chạy toàn bộ pytest vừa chạy Chrome, ghi nhận 192,2 ms cho tiếng, 584,6 ms cho hình và PATCH lên tới 2.584 ms. Chưa đo bản nhạc dài nhiều trang trên web. Mỗi lần lưu vẫn biên dịch cả bản và lưu một thư mục riêng theo phiên bản trong thời hạn lưu artifact.

# Sheet2Midi · Phục hồi từng trang, MIDI và bản in ngày 30/12/2026

## Thay đổi đang dùng

- Worker local giữ một lượt OMR cho cả job, giải phóng ảnh sau từng trang. Router gọi Audiveris từng ảnh trong thư mục riêng. E311/E312 kích hoạt một lần thử lại bằng ảnh Lanczos nhỏ hơn, lấy 80% kích thước thông thường, mục tiêu 240 DPI, không giảm khoảng dòng xuống dưới 6 px. JVM dùng hai CPU và Serial GC khi thử lại. Tắt khuông một dòng với trang chỉ có khuông năm dòng. Nếu lần hai không thành công, HOMR xử lý riêng trang đó. SSE ghi bước phục hồi và số trang. Hủy job không đi qua nhánh thử lại. Khóa cache OMR đã tăng phiên bản.
- Ảnh tối được cân tương phản sau đảo màu, cắt dải điều hướng có khoảng trắng phân cách và bảo vệ vùng khuông. Với các cặp khuông lặp lại có khoảng cách phân biệt được, router đối chiếu dấu xuống hệ. Nếu thiếu, nhận dạng lại theo từng dải từ trên xuống và ghép với dấu xuống hệ rõ ràng. Không suy diễn nốt bị mất. Số hệ và số ID không đo độ chính xác cao độ hay tiết tấu.
- Tệp MIDI dùng chữ ký MThd, hỗ trợ SMF 0/1 có PPQN, kể cả running status khi đọc. Bộ nhập làm tròn riêng mốc bắt đầu và kết thúc theo lưới 1/32 bằng Fraction, chia bè chồng lấn, nhóm hợp âm, nối nốt qua vạch nhịp và tách piano solo tại C4 khi có nốt ở cả hai phía. Không tái tạo nguyên trạng pedal, pitch bend, lời, biểu cảm hay liên âm ngoài lưới. SMF 2 và SMPTE không được hỗ trợ.
- Bảng tiến trình hiển thị “khoảng 49s”, “đang hoàn tất...” khi quá hạn. Máy chủ giữ mốc dự kiến qua mỗi heartbeat. Thanh tua, âm lượng, Bluetooth, tay kéo Piano Roll và menu dùng cùng màu nhấn, có chế độ giảm chuyển động.
- Chọn **Tải về → .pdf (Bản in Clean Sheet)**, cho phép cửa sổ bật lên và chọn **Lưu dưới dạng PDF**. Worker riêng dàn lại toàn bộ MEI cho A4, giữ SVG vector và tên cửa sổ NFC. Tên tệp cuối cùng do trình duyệt và hộp thoại in quyết định.
- Trong `frontend`, chạy `npm run brand` để tạo ICO, PNG và ảnh chia sẻ từ SVG bằng Chrome cục bộ, có thể đặt `CHROME_PATH`. Chưa có tên miền công khai. Mặc định sitemap và robots trỏ tới `http://localhost:5173`. Đặt `VITE_SITE_URL` bằng URL gốc HTTPS khi build bản công khai để sinh URL tuyệt đối cho canonical, Open Graph, Twitter, JSON-LD, robots và sitemap. Chưa triển khai web ra Internet.

## Kiểm chứng

- `Flower_Dance_DJ_Okawari.pdf` chạy API và SSE trong 786,50 giây, trạng thái `completed_with_warnings`. Trang 1 thành công ở lần Audiveris tiết kiệm RAM. Trang 2–6 dùng Audiveris. Trang 7 chuyển sang HOMR sau lần thử lại. Kết quả 99 ô, 2.205 nốt có cao độ, 2.223/2.223 ID và 2.311 sự kiện phát. Đọc lại MIDI sai lệch tối đa 0 ms. Cả hai mẫu đều qua XSD 4.0 và kiểm tra độc lập từ `clean.mxl`, `output.mei`, `output.mid` và `sync_map.json`.
- `FurElise_darkmode.png` chạy API và SSE trong 38,66 giây, trạng thái `completed_with_warnings`. Đủ 12 khuông, 6 hệ với lần lượt 38, 48, 36, 54, 67 và 79 nốt có cao độ. MusicXML và MEI giữ 36 phần tử ô nhịp. Đếm 33 nếu bỏ qua ô lấy đà số 0 và hai ô có kết thứ hai. Có 363/363 ID khớp, 434 sự kiện phát, sai lệch đọc lại MIDI tối đa 6,67 × 10⁻¹² ms. Verovio cảnh báo kiểu vạch nhịp heavy-light.
- Chrome chạy `tests/print.browser.mjs` và đối chiếu thứ tự ID ô nhịp trong SVG với MEI. Dữ liệu Dark Mode có đủ 36/36 ô trên 2 trang in, Flower Dance có 99/99 ô trên 9 trang in và bài tập dài có 160/160 ô trên 9 trang in. Hai mẫu OMR được đưa vào vị trí bài tập dài để kiểm tra phân trang. Tên tiếng Việt kiểm tra trong cửa sổ in là “Bài tập 160 ô nhịp”. PDF A4 không chứa ảnh raster.
- `pytest -q --tb=short` qua 374/374 ca trong 87,28 giây. Sáu ca mới kiểm tra tải .mid/.midi qua API tới MEI và MIDI, trống, đầu vào lỗi, thử lại và dự phòng theo trang, hủy, khôi phục thiếu hệ, cắt thanh điều hướng và thời gian vượt dự kiến.
- `npm run brand` thành công. Đã kiểm tra ICO 16/32/48, PNG 180/192/512, ảnh Open Graph 1200 × 630, manifest và JSON-LD.
- `npm run build` qua TypeScript strict và Vite 6.4.6, 2.277 module, Vite mất 8,71 giây. Kiểm tra plugin với URL giả lập xác nhận canonical, OG, robots, sitemap và JSON-LD đổi sang URL công khai khi đặt biến môi trường.
- `node --test tests/player.test.mjs tests/s3.sdk.mjs` qua 11/11. Chrome chạy `tests/s4c.browser.mjs` với API thật và SSE giả lập cho lỗi E311. Đã sửa truy cập thanh tua sau khi thay bản nhạc và đóng AudioContext hai lần khi thử lại. Lần chạy cuối qua menu di động, tải tệp tiếng Việt, đếm ngược, quá hạn, thử lại và sao chép chẩn đoán.
- Hai job mẫu chạy trước phần tinh chỉnh cuối về giải phóng tham chiếu trang, giữ ước tính gốc và kiểm tra khôi phục khi thiếu hệ. Đã kiểm tra các nhánh này bằng hồi quy và đọc lại kết quả mẫu. PowerShell ghi cảnh báo Verovio trên stderr thành NativeCommandError ở lệnh chạy mẫu. Xác minh riêng từ SSE, XSD, MEI và MIDI trả mã 0.

## Báo cáo S4C trước nâng cấp ngày 30/12/2026

## Vận hành

- Giữ đường xử lý thực tế trong `_mei_bridge.py`, `omr/router.py`, `omr/stitcher.py` và `adapters/local/worker*.py`. Bản hiển thị dùng dấu lặng ẩn cho forward có bè, loại khoảng trống dàn trang dư và giữ nốt hoa mỹ phát tiếng. Cầu nối ưu tiên đủ 10 trường. Chỉ nhánh OMR được ghép gần trong cùng part, khuông, ô, loại nốt và cao độ, sai khác tối đa 1/4 phách đen. Chỉ dùng mỗi ID MEI một lần và ghi `omr_bridge_nearest` trong `sync_map.json` nếu có ghép gần.
- Ảnh chụp màn hình nhỏ đi qua Audiveris dùng khoảng dòng 18 px. Ảnh đảo màu dùng bicubic. PDF vector dựng ở 300 DPI, vùng OCR lỗi CMap ở 400 DPI. HSV và phép đảo alpha khôi phục nét dưới màu hồng, vàng. Mẫu SMuFL Bravura cục bộ kiểm tra khóa, chuỗi dấu thăng và cặp số 4 trên các khuông có đủ bằng chứng. Chỉ hậu xử lý đầu nốt trên đầu ra Audiveris, giữ đầu nốt bộ gõ và harmonic. Nhãn và tempo đầu trang dùng S4B.
- Mỗi tiến trình API local giữ một semaphore OMR dùng chung cho các tab. Thời hạn mặc định mỗi lần gọi engine là `90 + 30 × số trang` giây. Cấu hình CPU khác giá trị mặc định 180 ghi đè thời hạn này. Hủy hoặc timeout không chạy lại. Một mã thoát bất thường được thử lại đúng một lần với thư mục UUID mới. JVM dùng `-Xms64m -Xmx1536m -XX:MaxMetaspaceSize=512m`. Khi RAM khả dụng dưới 2 GiB, giới hạn JVM ở hai CPU và dùng Serial GC.
- SSE ghi thời gian khi chuyển bước và mỗi 5 giây trong lúc chạy OMR. Màn hình nội suy thời gian giữa hai sự kiện, ghi thời gian thực từng chặng và từng trang. CPU đo một lần mỗi worker, RAM lấy lại mỗi job. EMA có trọng số 25% cho lần đo mới thành công, ghi nguyên tử vào `DATA_DIR/eta_calibration.json`. Thời gian tính từ lúc worker bắt đầu, không tính thời gian chờ hàng đợi.
- SSE, trạng thái job và `artifacts/diagnostic.json` của job lỗi dùng cùng thông tin chẩn đoán. E402 tách sai số lượng và lỗi định danh. E311 có engine, trang và thời hạn. E312 có mã thoát và tối đa năm dòng stderr cuối. Bảng tiến trình có gợi ý và nút sao chép JSON.
- `GET /api/v1/jobs/{job_id}/export/{format}` lấy kết quả đã công bố mới nhất. `midi` là bản quantized, `expressive-midi` là bản trình phát, `musicxml` đọc từ `clean.mxl`, còn `mxl` và `mei` dùng trực tiếp tệp biên dịch. `mscz` chỉ có khi `MUSESCORE_CLI_PATH` trỏ tới tệp thực thi và được chuyển đổi khi tải. Menu thêm SVG trang hiện tại từ Verovio Worker. Tên tải UTF-8 NFC qua RFC 5987. Đã kiểm tra thay đổi phiên bản bằng biên dịch lại vào cùng job. Trình sửa HITL và route PATCH đầy đủ vẫn thuộc S5A.

## Kiểm chứng bản vá

Các số đếm ID gồm nốt và dấu lặng sau sanitizer. Chúng đo khả năng đồng bộ khi phát. Chưa có bản chép chuẩn để đánh giá tỷ lệ OMR đúng từng nốt.

| Tệp kiểm tra trực tiếp qua API và SSE | Trang, engine | Bè × ô | ID khớp | Sự kiện phát | Thời gian chạy | Riêng nhận dạng, theo trang |
| --- | --- | --- | --- | --- | --- | --- |
| `PDFhavePinkHighlight.png` | 1, Audiveris | 3 × 18 | 261/261 | 256 | 108,25 s | 93,27 s |
| `Crush_2_-_W_n_-_Tez,_Titie.pdf` | 2, Audiveris | 3 × 21 | 356/356 | 502 | 176,92 s | 86,98 và 66,89 s |
| `FurElise_darkmode.png` | 1, Audiveris | 1 × 36 | 363/363 | 434 | 60,78 s | 52,06 s |
| `Noir.pdf` | 3, HOMR | 1 × 41 | 859/859 | 807 | 170,53 s | 52,20, 67,28 và 32,05 s |

- Bốn job đều `completed_with_warnings` do kiểm toán trường độ. Cả bốn MusicXML đều đạt XSD 4.0. Kiểm tra lại từ `clean.mxl` cho đúng 1.839 ánh xạ trong `sync_map.json`, tất cả đều có trang, không tái sử dụng ID hoặc dùng ghép gần. Sai lệch lớn nhất khi đọc lại MIDI là `6,67 × 10⁻¹² ms`. Verovio có báo kiểu vạch nhịp `heavy-light` chưa hỗ trợ trên các bản Audiveris.
- Ảnh hồng và PDF đều ra Mộc cầm Marimba hai khuông, Tiếng vỗ tay và Concert Bass Drum, 115 BPM, 4/4 trên cả ba bè. Số nốt có cao độ hoặc bộ gõ lần lượt là 136/28/46 và 189/36/89. Không còn bè rỗng, khóa Fa giả trên khuông trên ở ô 5 hoặc đầu x/hình thoi giả ở Marimba. Phép đo ảnh và Audiveris trên PDF gốc đều cho **4 dấu thăng**. Giữ kết quả này theo nguồn. Có kiểm thử riêng các mẫu 0, 3 và 4 dấu thăng.
- Trước khi phóng ảnh, 28.425 pixel đen trung tính giữ nguyên, cả 2.479 pixel mực phủ hồng về mức đen 0 và 24.650 pixel nền hồng hai mức về trắng 255. Mẫu tổng hợp có phủ hồng và vàng khôi phục cả xám đậm với sai số tối đa 1 mức. [Ảnh vùng đầu khuông sau xử lý](tmp_out/s4c-check/PDFhavePinkHighlight1/header.png).
- Khi máy thiếu RAM, lần thử vượt 120 giây đã trả đúng `E311_OMR_TIMEOUT` và tạo `diagnostic.json`. Sau khi điều chỉnh giới hạn CPU và GC của JVM, ảnh hồng chạy xong ngay cả khi còn khoảng 0,5 GiB RAM khả dụng. Tệp tạm của lần thử đầu bị Windows giữ log trước bản vá. Bộ duyệt tự động chặn thao tác xóa khoảng 0,9 MB theo chính sách tại `C:\Users\Le Hoang Dung\AppData\Local\Temp\s2m\d6ef11484664416799dda4995e9af18e`. Đã thêm kiểm thử dọn lại khi log bị khóa.

### Lệnh kiểm chứng

- `.venv/Scripts/python.exe -m backend.pipeline.cli tests/golden/g06.musicxml --out tmp_out/s4c-check/g06` xuất 7 sự kiện, PPQN 960, sai lệch 0 ms.
- `cd frontend` rồi `npm.cmd run build` đạt TypeScript strict và Vite, 2.276 mô-đun. `node --test tests/player.test.mjs tests/s3.sdk.mjs` đạt 11/11. Node có cảnh báo thử nghiệm về localStorage khi chạy ngoài trình duyệt.
- `node tests/s4c.browser.mjs` với `S4C_URL` và `S4C_KEY` trỏ tới API cục bộ dùng thư mục thử riêng và phục vụ bản build. Chrome đã tải đủ sáu tệp có tên tiếng Việt, kiểm tra dữ liệu thực của hai bản MIDI, MXL, MusicXML, MEI, SVG. Đã thử menu 390 px, đồng hồ ở tab thứ hai, kết nối lại SSE và sao chép chẩn đoán E311 bằng sự kiện mô phỏng. Máy chưa cấu hình MuseScore CLI. Kiểm thử MSCZ dùng CLI giả lập, kiểm tra cả trường hợp ẩn định dạng.
- `pip check` và Ruff trên các mô-đun S4C đều đạt. Micro-benchmark CPU mất khoảng 25 ms và tái dùng kết quả trong cùng worker.

# Sheet2Midi · Lịch sử S4C trước bản vá

**Đạt gate OMR S4C ngày 29/12/2026** trên Windows, Python 3.11.9, Audiveris 5.11.0 và HOMR 1.0.0 chạy CPU. Tên giai đoạn theo yêu cầu hiện tại. [PLAN.md](PLAN.md) vẫn ghi OMR là S4B.

## Chạy và ghép trang

- Worker local đã nối nhánh PDF và ảnh của `POST /api/v1/jobs` với S4A, hai bộ nhận dạng và bước ghép MusicXML trước sanitizer. Với nhiều ảnh, gửi `files[]` theo thứ tự đọc. Trong Python, dùng `OMRRouter().recognize_pages(job_id, pages)` từ `backend.pipeline.omr.router`. Đầu vào là các `RestoredPage` theo thứ tự, đầu ra là MusicXML partwise UTF-8 NFC. Có thể ghép trực tiếp các bản MusicXML dạng bytes bằng `stitch_pages(pages)`.
- S4A đo khuông cho cả trang. Router tách hệ khi khoảng trống giữa hai khuông rộng ít nhất 7 khoảng dòng và tổng số hàng trắng đạt ít nhất một khoảng dòng. Vạch nối xuyên khoảng trống giữ các khuông cùng hệ. Nếu còn mơ hồ, router tính các khuông cùng hệ. Hệ trên hai khuông hoặc bất kỳ khuông một dòng nào dùng Audiveris. Một hoặc hai khuông năm dòng mỗi hệ dùng HOMR. Cả hai nhận PNG xám từ `gray_clean`.
- Đặt `AUDIVERIS_CLI_PATH` trỏ tới Audiveris 5.11. CLI dùng thư mục UUID ASCII, tắt `indentations`, bật `oneLineStaves`, giới hạn JVM riêng cho tiến trình con bằng `-Xmx2G -XX:MaxMetaspaceSize=512m`. Quét đệ quy tất cả MXL theo thứ tự số của movement, kiểm tra ZIP và XML, bỏ đường dẫn TEMP khỏi metadata. Bộ lọc cho phép thêm đúng phiên bản 4.0.3 trong header PUBLIC Recordare của ProxyMusic, vẫn chặn ENTITY, SYSTEM và URL lạ.
- Cấu hình `HOMR_PYTHON_PATH` trỏ tới `.venv-homr/Scripts/python.exe`. Trên máy này đã kiểm SHA-256 và chuẩn bị sáu mô hình CPU trong môi trường riêng. Có thể chuẩn bị trước trên máy mới với HOMR 1.0.0 bằng `.venv-homr/Scripts/python.exe -m homr.main --gpu no --no-title --init`. Khi xử lý job, gọi trực tiếp hàm nhận dạng, không tải mô hình. Nếu bỏ trống biến, tiến trình gọi cần có HOMR và các thư viện tương thích. Khi chạy trong tiến trình, chỉ kiểm tra hủy và thời hạn sau khi hàm nhận dạng trả về. Chế độ cô lập dùng `proc_guard` để dừng cả cây tiến trình, mặc định 180 giây mỗi trang.
- Ghép part theo tên, ID rồi thứ tự. Quy đồng divisions bằng BCNN và Fraction, giữ đúng tham chiếu nhạc cụ và bộ gõ, khóa nhạc từng khuông, hóa biểu, số chỉ nhịp, tempo, tie và repeat. Chỉ gộp hai mảnh khi khớp đủ nhịp ở mọi bè và không có vạch chặn. Giữ riêng các movement. Khi biểu quyết hóa biểu, bỏ qua bè chuyển giọng và khóa bộ gõ. Nếu hòa phiếu, ưu tiên hóa biểu trước đó khi thuộc nhóm dẫn đầu.

## Kiểm tra S4C

| Lệnh hoặc phép thử | Kết quả |
| --- | --- |
| `.venv/Scripts/pytest.exe tests/test_s4c_omr_integration.py` | **31/31 qua trong 2,64 giây**. Dùng ảnh khuông dựng cục bộ, XML và ZIP thật. Mô phỏng biên gọi engine để kiểm tra cả tệp thường và mvt1, mvt2, mvt10, lỗi, timeout và hủy |
| `.venv/Scripts/pytest.exe -q --tb=short` | **337/337 qua trong 53,11 giây**, không bỏ qua. Một cảnh báo Starlette về TestClient dùng httpx |
| Hai ảnh liên tiếp qua TestClient, worker spawn và HOMR cô lập thật | COMPLETED trong 22,77 giây. MIDI, MXL, MEI và sync_map đều trả HTTP 200. 14 ô, 120 nốt và dấu lặng khớp MEI, 137 sự kiện MIDI sau lặp. CLI đọc lại MXL, PPQN 960, sai lệch tối đa 6,67 × 10⁻¹³ ms |
| HOMR trong tiến trình và qua Python riêng trên cùng ảnh hai khuông | Khớp 57/57 nốt và dấu lặng ở 7 ô về cao độ, trường độ, bè và khuông. Thử trong tiến trình bằng Python của .venv-homr có thêm đường dẫn thư viện lõi cho lần chạy này |
| Audiveris thật trên `tmp_samples/PDFhavePinkHighlight.png` | S4A đo 16 khuông. CLI nhận dạng trong khoảng 85 giây, xuất 6 part × 18 ô, 268 nốt và dấu lặng. Đã sửa tham chiếu bộ gõ chéo part và đồng bộ backup với dấu lặng trọn ô. Biên dịch 114 sự kiện, PPQN 3360, sai lệch tối đa 2,86 × 10⁻¹² ms |
| Ghép đầu ra thật Audiveris và HOMR | 21 ô, 174 nốt và dấu lặng, qua sanitizer, XSD 4.0 và unfolder |
| CLI g06, `npm.cmd run build` trong frontend, Ruff trên OMR và test S4C, `pip check`, `scripts/check_env.py` | g06 có 7 sự kiện và sai lệch 0 ms. TypeScript và Vite qua với 2.276 module, Vite 13,15 giây. Ruff qua, phụ thuộc hợp lệ, APP_MODE=local |

Các phép đo thời gian MIDI kiểm tra độ đồng bộ sau biên dịch. Chưa có bản chép tay để đo độ chính xác nhận dạng. Ảnh highlight còn 27 cảnh báo trường độ và Verovio báo không hỗ trợ kiểu vạch `heavy-light`. Mẫu hai ảnh có một dấu luyến thiếu đầu ghép. Ca nhiều movement dùng đầu ra CLI mô phỏng. Chưa ghép các chú thích OCR S4B vào XML. Tệp dùng để kiểm tra nằm trong `tmp_out/s4c/` và được Git bỏ qua.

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
