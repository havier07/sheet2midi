# AGENTS.md — Sheet2Midi Local-First Architecture Rules (v4.1 — Deep-Audit Hardened)

## 1. Mục tiêu & Môi trường thực thi
- Chuyển đổi mọi định dạng sheet nhạc số (MusicXML, MXL, MSCZ, MEI, ABC, Kern, Guitar Pro, PDF Vector, PDF Scan, Screenshot, Dark Mode, PNG nền trong suốt, nhiều ảnh chụp camera JPG/HEIC) và đa ngôn ngữ sang MIDI SMF Format 1 chuẩn dưới 1 ms kèm Clean Sheet + Piano Roll + Karaoke đồng bộ tuyệt đối trên Web.
- Chạy hoàn chỉnh 100% cục bộ trên Windows 11 (`APP_MODE=local`, Python 3.11/3.12 venv + Node.js 20+, không cần Docker, không cần GPU rời) và chuyển lên Cloud $0 (`APP_MODE=cloud`) chỉ bằng đổi `.env`.

## 2. Cấu trúc Monorepo bắt buộc
- `backend/`
  - `requirements-core.txt` — Gói lõi S0–S3 (fastapi, uvicorn[standard], aiosqlite, lxml, verovio, partitura, converter21, python-multipart, pydantic-settings, pytest, httpx, hypothesis; KHÔNG cài `mido`, `python-rtmidi`, `PyMuPDF`).
  - `requirements-omr.txt` — Gói CV/OCR/QA S4–S5 (pypdfium2, opencv-python-headless, numpy, pillow, pillow-heif, onnxruntime, rapidocr-onnxruntime, musicdiff, mir_eval; cô lập `homr` ở `.venv-homr` qua `HOMR_PYTHON_PATH`).
  - `schemas/musicxml40/` — W3C MusicXML 4.0 XSD cục bộ (`musicxml.xsd`, `xlink.xsd`, `xml.xsd`), nạp singleton cache lúc khởi động.
  - `data/multilingual_lexicon.json` — Từ điển 12 ngôn ngữ (EN, IT, DE, FR, ES, VI, ZH, JA, KO, RU, PL, PT) ánh xạ nhạc cụ -> GM Program (0-based) & Ch10 Percussion, thuật ngữ tempo/dynamics/articulation/mute/pizz và hợp âm hệ Đức.
  - `core/config.py`, `core/ports.py`, `core/schemas.py` (`sync_map.json` v2.1), `core/security.py`, `core/proc_guard.py`, `core/rate_limit.py`.
  - `adapters/local/` — `LocalDiskStorage`, `SQLiteJobStore` (WAL + `SHA-256` dedup + Startup Recovery Sweeper), `SQLiteEventBus` (WAL + `seq_id AUTOINCREMENT`), `LocalWorkerPool` (khởi tạo trong FastAPI `lifespan`, hỗ trợ cancel), `worker_tasks.py` (tệp lá thuần không import `fastapi`/`main.py`).
  - `adapters/cloud/` — `R2Storage` (Presigned PUT khóa `Content-Length` + `SHA-256`), `NeonJobStore`, `UpstashEventBus` (poll >= 1.5s), `ModalGPUOMREngine` (`Function.spawn()` + atomic `Redis INCRBY` Budget Guard 90%).
  - `pipeline/ingestion.py` — Tầng 1 Native Symbolic + chuẩn hóa Unicode `NFC`.
  - `pipeline/sanitizer.py` — `DeterministicSanitizer` + singleton `LocalXsdResolver` + `MusicalSanityFilter` + kiểm toán trường độ (`fractions.Fraction`) + gán `id` cố định cho <note> (KHÔNG thêm thuộc tính ngoài XSD vào <lyric>).
  - `pipeline/unfolder.py` — Global Master Timeline + Repeat/Volta/D.C./D.S. + Pickup Measure 0 rule + tie qua Volta + `tied_visual_segments` + polymeter non-aligned fallback + multi-verse/Chorus Fallback/bilingual `line_role`.
  - `pipeline/realizer.py` — Hiện thực hóa nhạc lý 100% `fractions.Fraction` (1-based -> 0-based MIDI, độ ưu tiên bộ gõ Ch10, `chromatic + 12 * octave_change`, `<divisions>` động, mid-piece doubling, On-Beat Steal cho grace note beat 0, grace chord cluster, `us_per_qn` kẹp 24-bit, `Caesura` tick gap, MPE Microtone Overflow Port, phát tán `CC64/66/67` xuyên khuông, arpeggio xuyên 2 khuông, voice-leading `<harmony>`, chế độ `expressive` vs `strict_quantized`).
  - `pipeline/midi_writer.py` — Bộ ghi & đọc nhị phân SMF Format 1 thuần Python (UTF-8 NFC + VLQ theo số byte, tắt Running Status) + tích phân trên `us_per_qn` nguyên + RPN Pitch Bend & Controller Hygiene + `clocks_per_click=36` cho nhịp ghép + `Same-Channel Pitch-Overlap Resolver` + re-trigger gap `1–2 ticks` + Stem `.mid` + Post-Compile Round-Trip Verifier (`< 0.5 ms`).
  - `pipeline/compiler.py` — `Sanitizer` -> Verovio MEI 5.1 (`threading.local()`) -> 10-Field Verovio-Safe Structural ID Bridge (`per_staff_layer_rank`) -> `Unfolder` -> `Realizer` -> `MidiWriter` -> xuất `.mid`, `output_strict.mid`, `stems/`, `.mei`, `.mxl`, `sync_map.json` (v2.1).
  - `pipeline/hitl.py` — `VoiceTimeline` tái cấu trúc `<measure>` cho `INSERT_NOTE`, `INSERT_REST`, `TOGGLE_TIE`, sửa/xóa nốt & lyric + kiểm tra `score_version` (`If-Match` -> `409 Conflict`).
  - `pipeline/pdf_triage.py` — `pypdfium2` + `ToUnicode CMap` Integrity Gate + kiểm tra 1 ảnh `/XObject >= 90% CropBox` + áp góc `/Rotate`.
  - `pipeline/preprocess.py` — Đường ống CV 9 bước (Smart PNG Alpha Polarity, HEIC/CMYK -> sRGB, EXIF, Screenshot vs Camera, UI Chrome Auto-Crop, Alpha-Blend Inversion cho Highlight màu, Auto-Polarity Dark Mode, Two-Page Spread Split, Truncated Staff Guard, Mixed 5-line/1-line Gate, UVDoc có điều kiện khi độ cong > 2.5 px, Ntirogiannis, Vertical RLE `staffspace = 18–22 px`, `gray_clean` cho Audiveris & Neural OMR + `binary_wolf` fallback scan cổ, `source_bbox` chuẩn hóa `[0.0, 1.0]`).
  - `pipeline/text_ocr.py` — Plugin Script-Aware 2-Pass OCR (xóa nền khuông, Diacritic Padding `+30%/+25%`, Token-Level Diacritic Gating, bảo vệ Shirorekha, Confidence < 0.92 pass 2, Homoglyph & Music-Glyph Guard).
  - `pipeline/text_classifier.py` — 5-Zone Spatial Classifier + Semantic Anchor (`Ped.` chỉ neo nhạc cụ sustain) + Grapheme Cluster UAX #29 & Monotone DP cho CJK/Thái + Furigana/Yōon + RTL BiDi.
  - `pipeline/omr/` — `audiveris_engine.py` (quét có sắp xếp mọi `*.mxl`/`*.mvt*.mxl`, đường dẫn UUID ASCII), `homr_engine.py` (gọi `.venv-homr` qua `HOMR_PYTHON_PATH`), `stitcher.py` (quy đồng `<divisions>` & ghép cặp `<part-list>` đa động cơ, Cross-Staff Key Voting, Mid-Measure System Break), `router.py` (Structure-Aware Router).
  - `api/` — FastAPI (`POST /api/v1/jobs`, `GET /api/v1/jobs/{id}`, `DELETE /api/v1/jobs/{id}`, `GET /api/v1/jobs/{id}/events`, `GET /api/v1/jobs/{id}/artifacts/{filename}`, `PATCH /api/v1/jobs/{id}/score`, `POST /api/v1/uploads/presign`).
- `frontend/` (Vite + React + TypeScript strict mode)
  - `public/soundfonts/` — 1 tệp SoundFont cục bộ (`default.sf3` hoặc `default.sf2`).
  - `src/sdk/sheet2midiClient.ts` — SDK TypeScript độc lập cho website ngoài.
  - `src/player/` — `AudioClockMaster.ts` (ref-count `Map<mei_xml_id, number>`, `outputLatency` kẹp `[0, 0.5]s` + Bluetooth Offset `-250..+250 ms`, `visibilitychange` re-sync, Pre-Mount trang chủ động), `SpessaEngine.ts` (chỉ dùng chasing gốc SpessaSynth + `stopAll()` tại biên A–B, Mute/Solo theo `channel_abs`, Live Transpose trừ `channel % 16 === 9`, Count-in `t_ms < 0`), `SoundFontProvider.ts`.
  - `src/workers/` — `verovio.worker.ts` (Verovio WASM chạy tách khỏi Main Thread + LRU 7 trang SVG), `pianoRoll.worker.ts` (`OffscreenCanvas` 60 FPS).
  - `src/components/` — `CleanSheetView.tsx`, `KaraokeBar.tsx`, `PianoRollCanvas.tsx`, `GuitarProViewer.tsx` (`alphaTab`), `JobProgressPanel.tsx`, `CornerCropModal.tsx`, `HitlSplitEditor.tsx` (Edit-Complete + debounce 200ms + `If-Match`), `EmbedPlayer.tsx`.
- `models/` (`UVDoc.onnx`, `models/ocr/`), `tests/` (`tests/golden/` 10 ca chuẩn + `tests/test_adversarial.py` + `tests/test_properties.py` + `tests/qa_benchmark.py`), `scripts/` (`dev.ps1`, `check_env.py`, `inspect_uvdoc_onnx.py`).

## 3. 26 Ràng buộc Kỹ thuật Bất di Bất dịch (CẤM VI PHẠM)
1. **Lõi Kép:** MusicXML 4.0 là lõi trao đổi/kiểm định; MEI 5.1 (Verovio) là chuẩn hiển thị Clean Sheet. TUYỆT ĐỐI KHÔNG dùng `.mscz` làm lõi trung gian hay render trên Web.
2. **Cầu nối ID Duy nhất & Chuẩn XSD 4.0:** Mọi `<note>` sau Sanitizer có `id` tất định; KHÔNG thêm thuộc tính ngoài XSD vào `<lyric>` (`lyric_id = f"lyr_{note_id}_v{verse}"`); `sync_map.json` (v2.1) lưu đủ `musicxml_note_id`, `mei_xml_id`, `mei_syl_id` và `mei_id_to_page`.
3. **Số học Zero-Drift (`fractions.Fraction` & `us_per_qn` nguyên):** Cấm `float` khi tính `onset_q`/`duration_q`; `sync_map.json` tích phân trên chính chuỗi `us_per_qn` nguyên ghi xuống Track 0; `PPQN = 960` mặc định, tự nâng `1680` (liên 7) hoặc `3360` (đa liên phức hợp); cấm SMPTE.
4. **SMF Nhị phân Thuần Python, Hygiene & Tự kiểm Khứ hồi:** Tự viết Bộ Ghi & Đọc SMF Format 1 thuần Python (UTF-8 NFC, VLQ theo số byte, tắt Running Status; không dựa `mido` tránh lỗi `latin-1` 2 chiều); RPN Pitch Bend Sensitivity ở tick 0 + reset Pitch Bend/CC11/CC64/CC66/CC67/CC123; `clocks_per_click=36` cho `6/8, 9/8, 12/8`; `Same-Channel Pitch-Overlap Resolver` + re-trigger gap `1–2 ticks`; Round-Trip Verifier (`max(|mid_ms - sync_ms|) < 0.5 ms`, `Note-On == Note-Off`).
5. **Verovio Thread-Safety (Python) & Web Worker + LRU (Web):** Cô lập Python `verovio.toolkit()` bằng `threading.local()` + kiểm tra SVG width > 0; trên Frontend chạy Verovio WASM trong Web Worker với LRU tối đa 7 trang SVG và Pre-Mount trang đích trước khi cuộn/highlight.
6. **Chạy nền, Hủy Job & SSE bền bỉ trên Windows:** Cấm `FastAPI BackgroundTasks`; dùng `SQLiteEventBus` (WAL + `busy_timeout=10000` + `BEGIN IMMEDIATE`); `SHA-256` dedup, `DELETE /jobs/{id}`, Startup Recovery Sweeper; SSE tắt gzip, có `X-Accel-Buffering: no`, `Cache-Control: no-cache, no-transform`, `: ping\n\n` mỗi 20s, hỗ trợ `Last-Event-ID` & `?after_id=`.
7. **An ninh & XSD Offline Singleton:** Chống Zip Bomb/Zip Slip qua Central Directory; chặn `<!DOCTYPE`/`<!ENTITY` + `lxml` `resolve_entities=False, no_network=True`; `LocalXsdResolver` cache singleton `XMLSchema` lúc khởi động; Webhook ký HMAC-SHA256.
8. **Đa nền tảng `proc_guard.py` & Không `RLIMIT_AS` trên JVM:** Không import `resource` ở top-level trên Windows; cấm áp `RLIMIT_AS` lên JVM Audiveris (dùng `-Xmx2G -XX:MaxMetaspaceSize=512m` + Docker cgroup); luôn dọn cả cây tiến trình (`taskkill /F /T` / `os.killpg`).
9. **Edit-Complete HITL không dùng `toolkit.edit()`:** Mọi thao tác (`UPDATE`, `DELETE`, `INSERT_NOTE`, `INSERT_REST`, `TOGGLE_TIE`, `UPDATE_LYRIC`) tái cấu trúc ô nhịp qua `VoiceTimeline` trực tiếp trên MusicXML lõi, yêu cầu `score_version` (`If-Match` -> `409 Conflict` / `E404`), tái biên dịch `< 500 ms`.
10. **Không dùng GAN/Diffusion Super-Resolution (Real-ESRGAN):** Chỉ dùng Bicubic/Lanczos; từ chối `E202_LOW_RESOLUTION` khi `staffspace_height < 6 px`.
11. **Không dùng VLM tổng quát để đọc nốt nhạc.**
12. **Tiền xử lý Ảnh Thực tế & Định tuyến Cấu trúc:** Smart PNG Alpha Polarity (`E203` nếu rỗng); CMYK/HEIC -> sRGB; Alpha-Blend Inversion xóa highlight màu mà giữ 100% nét mực bên trong; Auto-Polarity Dark Mode (`median_bg < 128`); bỏ UVDoc trên screenshot phẳng hoặc ảnh cong `<= 2.5 px`; cắt khuông cụt mép; ảnh `> 2 khuông` hoặc có `khuông 1 dòng` bắt buộc chạy **Audiveris 5.11** với đầu vào mặc định `gray_clean` (`staffspace = 18–22 px`).
13. **Đa ngôn ngữ Chuẩn Unicode:** Mọi văn bản chạy `NFC`; `ToUnicode CMap` Gate trên Vector PDF; đệm dọc `+30%/+25%` + Token-Level Diacritic Gating khi OCR; Grapheme Cluster UAX #29 + Monotone DP cho CJK/Thái; cấm trộn homoglyph Latin/Cyrillic; `Ped.` chỉ neo nhạc cụ sustain phía trên.
14. **Đồng bộ Web Thực chiến:** Kẹp `outputLatency` `[0, 0.5]s` + Bluetooth Sync Offset (`-250..+250 ms`); dùng chasing gốc SpessaSynth + `stopAll()` ở biên A–B; `visibilitychange` re-sync `O(log N)`; ref-count `Map<mei_xml_id, number>` cho highlight; Mute/Solo theo `channel_abs = port * 16 + channel`.
15. **Timeout tách biệt CPU/GPU & Bảo vệ Quỹ Cloud $0:** `OMR_TIMEOUT_CPU_SEC=180`, `OMR_TIMEOUT_GPU_SEC=30`, `MAX_CONCURRENT_OMR_JOBS=1`; Cloud dùng Upstash poll `>= 1.5s`, gọi Modal bất đồng bộ `Function.spawn()`, đặt trước ngân sách nguyên tử bằng `Redis INCRBY` (chạm 90% -> `E501`), Presigned PUT khóa `Content-Length` + `SHA-256` (`E106`).
16. **Kiểm thử Bất biến:** Luôn giữ pass 10 Golden Tests, 10 Adversarial Tests và bộ Property-Based Tests (`hypothesis` trên các hàm toán học/nhị phân thuần).
17. **Global Timeline, Pickup Repeat & Multi-Staff Pedal Broadcast:** Hợp nhất tempo/repeat/volta từ mọi part; ô nhịp cuối bù khít Measure 0 lặp về Measure 0 (ngược lại về Measure 1); phát tán `CC64/66/67` cho mọi kênh của cùng `part_id` đa khuông; dịch giọng `chromatic + 12 * octave_change`; gom grace chord đồng thời; đọc `<divisions>` động; xuất `tied_visual_segments`; polymeter không thẳng vạch nhịp dùng `global_onset_q` (`E405`).
18. **An toàn SSE Auth & SSRF Webhook:** Cấp `stream_token` HMAC ngắn hạn (15 phút) trên `sse_url?token=...`; kiểm tra DNS và chặn cứng mọi IP private/loopback/link-local/metadata trên `webhook_url` (`E503`).
19. **Vệ sinh Windows Local (`spawn`, ASCII Path, `.venv-homr`):** Tạo `ProcessPoolExecutor` trong FastAPI `lifespan`; worker dùng hàm lá trong `worker_tasks.py` và `sqlite3` đồng bộ WAL; đổi đường dẫn CLI sang UUID thuần ASCII; cô lập `homr` mặc định ở `.venv-homr` (`HOMR_PYTHON_PATH`).
20. **Chuẩn hóa Tọa độ `[0..1]`:** Mọi `source_bbox` từ OMR và OCR chuẩn hóa `[0.0, 1.0]` trên đúng hệ tọa độ của `preview.png`.
21. **Chuẩn `1-based -> 0-based` & Độ ưu tiên Bộ gõ Ch10:** Trừ `1` cho `<midi-channel>`, `<midi-program>`, `<midi-unpitched>`; ánh xạ Ch10 theo ưu tiên `midi-unpitched - 1` -> `instrument-sound` -> `display_step/octave + notehead` -> `multilingual_lexicon.json`.
22. **Verovio-Safe 10-Field Structural ID Bridge:** Khớp MusicXML <-> MEI bằng `(part_idx, measure_seq_idx, staff_num, per_staff_layer_rank, onset_fraction, is_grace, grace_seq_idx, is_rest, pitch_or_unpitched_key, chord_pitch_rank)` giải quyết triệt để tay trái Piano (`voice=5 -> layer=1`).
23. **An toàn Biên MIDI (`start_tick >= 0`, `us_per_qn <= 16_777_215`, MPE Pool):** On-Beat Steal cho grace note beat 0; kẹp `us_per_qn` trong `[60_000, 16_777_215]`; `Caesura //` chèn khoảng nghỉ tick tường minh; MPE Microtone Channel Pool trên Overflow Port riêng cho vi âm đồng thời.
24. **PDF `/XObject` & `/Rotate`:** Chỉ trích ảnh nhúng PDF khi trang có đúng 1 `/XObject` phủ `>= 90% CropBox`, và bắt buộc áp góc `/Rotate` trước khi đưa vào `preprocess.py`.
25. **Đa Output Movement Audiveris & Hợp nhất Đa động cơ:** `audiveris_engine.py` quét có sắp xếp mọi `*.mxl`/`*.mvt*.mxl`; `stitcher.py` quy đồng `<divisions>` và khớp cặp `<part-list>` khi ghép trang từ Audiveris + HOMR.
26. **Dọn sạch `dev.ps1`:** `scripts/dev.ps1` bọc `try / finally` diệt sạch cây tiến trình con khi `Ctrl+C` (0 tiến trình `uvicorn` mồ côi).

## 4. Quy tắc làm việc cho Agent
- Mở đầu mỗi phiên phải đọc `AGENTS.md`, `PLAN.md`, `STATUS.md`.
- Chỉ sửa mã nguồn trong phạm vi Micro-Stage hiện tại; không tự ý refactor ngoài phạm vi.
- **Verify-Before-Claim:** Luôn chạy lệnh kiểm thử thực tế (`pytest`, `npm run build`, CLI) và dán tóm tắt kết quả + cập nhật `STATUS.md`.
- **3-Strike Rule:** Nếu 1 lỗi hoặc test fail lặp lại 3 lần chưa sửa xong, phải dừng ngay, ghi chẩn đoán vào `STATUS.md` và hỏi người dùng. Cấm xóa/lách test để báo xanh giả.

## 5. Giao thức Phản biện & Tối ưu Chủ động (Engineering Pushback Protocol)
Bạn là **Principal Engineer đồng hành**, KHÔNG phải máy gõ code thụ động. Trước khi viết mã cho bất kỳ yêu cầu tối ưu nào:

1. **Đọc thật trước khi tin giả thuyết:** Kiểm tra mã nguồn thực tế trong repo và dữ liệu/tệp mẫu thật (PDF objects, ảnh trung gian, MusicXML thô từ OMR, log lỗi) để xác nhận nguyên nhân gốc rễ. Nếu nguyên nhân thực tế khác với chẩn đoán trong prompt, **phải chỉ rõ bằng chứng và đề xuất hướng sửa đúng bản chất**.
2. **Phản biện giải pháp chưa tối ưu:** Các bất biến lõi (Zero-Drift `Fraction`, XSD 4.0, bảo mật, bản quyền, độ chính xác `< 0.5 ms`, 0 hồi quy) là cố định; ngược lại, mọi thuật toán/ngưỡng/thư viện gợi ý trong prompt chỉ là điểm khởi đầu. Nếu bạn phát hiện phương án:
   - Tổng quát hơn (không overfit vào 1–2 file PDF mẫu, chạy tốt cả trên ảnh chụp/scan),
   - Tận dụng được tín hiệu sạch hơn đã có sẵn (ví dụ: đường vẽ vector PDF, metadata nội bộ của OMR/Verovio, hoặc hàm đã có sẵn trong repo thay vì viết trùng),
   - Nhanh hơn hoặc ít false-positive hơn,
   hãy **trình bày ngắn gọn bảng so sánh `[Phương án trong prompt]` vs `[Phương án đề xuất]`** (ưu/nhược điểm, rủi ro) rồi ưu tiên chọn phương án tối ưu hơn.
3. **Chống Overfitting & Chống Phá hỏng Chỗ Đang Đúng:** Không thêm hack chỉ để qua đúng ô nhịp lỗi của file mẫu (vd. không hardcode số ô nhịp, không sửa mù dấu hóa/gạch nối làm tăng false-positive trên tập `tests/golden/` và `tests/omr/`).
4. **Quyết định bằng Đo đạc (Evidence-Driven):** Mọi cải tiến hoặc thay đổi thuật toán phải có số liệu trước/sau (số ô nhịp lỗi nhịp, số ký hiệu khôi phục đúng/nhầm, thời gian chạy từng chặng, kết quả `pytest`). Nếu một ý tưởng trong prompt làm tăng độ phức tạp hoặc giảm độ chính xác thực nghiệm, **báo thẳng để loại bỏ hoặc điều chỉnh**.
