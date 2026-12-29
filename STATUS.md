# Sheet2Midi · S1C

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
