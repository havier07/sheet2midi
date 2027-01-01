# Sheet2Midi · OPT-3 · 01/01/2027

[Nhật ký nguyên văn S0–S5B](docs/history/status_archive_s0_s5b.md)

## OPT-3 · Kết quả trên Noir

Ba trang mới mất **120,70 giây**, giảm **23,07 giây (16,0%)** so với 143,77 giây khi dùng tiến trình lạnh từng trang. Cả ba XML thô khớp từng byte với OPT-2. MusicXML sạch, MIDI expressive và MIDI strict đều có SHA-256 trùng giữa hai lượt. Giữ **12 cảnh báo tại 6 ô** vì ở cả sáu ô, các ký hiệu tay phải cộng lại thành 9/2 phách trong nhịp 4/4.

Máy Windows 11 · Core i5-1135G7 (4 nhân, 8 luồng) · Iris Xe · 7,68 GiB RAM khả dụng cho HĐH, ban đầu còn khoảng 0,6–0,8 GiB trống. HOMR chạy ONNX Runtime 1.32.0 CPU, không có PyTorch trong venv. Chạy `.venv\Scripts\python.exe scripts/profile_noir.py` để so sánh hai tiến trình mới. `--mode before` dùng HOMR lạnh từng trang và CV tuần tự, `--mode after` dùng daemon và chuẩn bị trước một trang. Các kết quả [trước](tmp_out/opt3/profile/before/report.json), [sau](tmp_out/opt3/profile/after/report.json) và [log](tmp_out/opt3/profile.log) chỉ lưu cục bộ.

| Thời gian thực trên Noir, giây | Trước | Sau |
| --- | ---: | ---: |
| PDF triage, lấy ảnh và xoay | 0,399 | 0,631 |
| Tiền xử lý ảnh | 6,775 | 10,107 |
| HOMR, trang 1 | 44,014 | 44,173 |
| HOMR, trang 2 | 55,754 | 46,034 |
| HOMR, trang 3 | 27,704 | 15,530 |
| **HOMR, ba trang** | **127,472** | **105,737** |
| CV verifier | 0,574 | 0,884 |
| OCR, ngữ cảnh và sửa nhịp | 5,916 | 8,877 |
| Ghép trang | 0,089 | 0,098 |
| Sanitizer | 0,277 | 0,308 |
| Compiler, gồm kiểm tra khứ hồi | 2,259 | 1,170 |
| **Tổng từ PDF đến hiện vật đã kiểm tra** | **143,774** | **120,702** |

Thời gian từng chặng là tổng công việc, có chồng lấp. Trang sau được render và xử lý trong RAM khi trang trước đang nhận diện. PDFium dùng một luồng và khóa cho từng lượt đọc. CV dùng một luồng khi RAM trống dưới 2 GiB, tối đa hai luồng khi đủ RAM. Đã bỏ sao chép stream nén không dùng trong chế độ OMR. OCR và CV riêng lẻ chậm hơn trong lượt đo này. Compiler chỉ nhận XML sau ghép, nên không đổi mã biên dịch và không quy chênh lệch ở bước này cho tối ưu. Tải máy biến thiên đáng kể. Lượt đo riêng trước khi sửa mã mất 154,21 giây, trong đó 133,86 giây cho HOMR.

### Phân rã HOMR, giây mỗi trang

| Lượt | Import Python | Nạp phiên và weights | SegNet | Biên ký hiệu | Dò khuông | Quan hệ khuông | Encoder | Decoder | Khác |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Trước 1 | 5,289 | 0,938 | 7,526 | 0,390 | 0,669 | 0,036 | 5,539 | 13,251 | 10,38 |
| Trước 2 | 2,161 | 1,190 | 9,027 | 0,719 | 1,195 | 0,052 | 5,601 | 19,843 | 15,97 |
| Trước 3 | 3,197 | 0,995 | 8,521 | 0,139 | 0,366 | 0,012 | 1,787 | 5,949 | 6,74 |
| Sau 1 | 2,596 | 1,029 | 6,921 | 0,215 | 0,634 | 0,027 | 5,262 | 16,185 | 11,30 |
| Sau 2 | 0 | 0 | 7,937 | 0,351 | 1,153 | 0,079 | 4,978 | 18,165 | 13,37 |
| Sau 3 | 0 | 0 | 6,462 | 0,073 | 0,191 | 0,018 | 1,423 | 3,723 | 3,64 |

SegNet dự đoán chung khuông và ký hiệu. Hai cột kế là hàm CV của HOMR. Khác gồm tạo tiến trình, PNG, ghép tile, chuẩn bị transformer, nhận số, hậu xử lý và I/O. Chạy riêng Python với `-I -c pass` rồi thoát mất 0,0603 giây (trung vị 5 lần). Chi phí import và tạo phiên lạnh đo được 3,35–6,23 giây/trang. Hai trang sau dùng lại toàn bộ phiên.

| Thử nghiệm thực tế | Kết luận |
| --- | --- |
| Hai lần nhận diện trang 3, bỏ cache kết quả | CPU 60,69 giây. DirectML 1.24.4 trên SegNet mất 90,68 giây. Riêng SegNet DirectML mất 40,93 giây lần đầu và 3,71 giây khi ấm. Giữ CPU. Chỉ thử DirectML trong `tmp_out/opt3/dml`, không thay venv. |
| Hai tiến trình cùng đọc hai bản trang 3, batch 1 | Hoàn tất trong 50,07 giây, XML trùng, RAM trống có lúc chỉ 182 MiB. Chọn một daemon CPU/worker, SegNet batch 2, tối đa 4 luồng ONNX, tắt spinning. |
| Gửi lại ảnh trang 3 giống từng byte, ngoài tổng | 15,530 → 0,0877 giây (177,1×). LRU trong RAM giữ tối đa 3 kết quả, mỗi XML tối đa 1 MiB. Mốc 3× chỉ áp dụng cho ảnh trùng. Hai lần suy luận CPU cùng trang không dùng cache mất 31,64 và 27,59 giây trong phép thử riêng. |
| Vòng đời | Pipe riêng, khóa theo request, hủy qua `proc_guard`, dọn cây tiến trình khi lỗi. Thử lại một lần khi crash/OOM. Timeout trả E311, yêu cầu kế tiếp tạo tiến trình mới. Dừng khi nhàn rỗi 300 giây hoặc khi đóng ứng dụng. |

### Chẩn đoán sáu ô và phạm vi tự sửa

Đã đo vạch nhịp và đối chiếu 13 dấu lặng trên `gray_clean` bằng mẫu Bravura (hệ số tương quan 0,795–0,827). Thử cắt cả hệ gồm khóa và hóa biểu, phóng 1,15× rồi nhận diện lại bằng HOMR. Cả sáu ô đều khớp chuỗi nốt, dấu lặng và trường độ sau quy đồng divisions. **80,92 giây, 0/6 ứng viên đưa được tay phải về 4 phách**. Đây là bằng chứng từ scan và hai lượt OMR. Chưa có bản chép chuẩn độc lập để khẳng định ý đồ người khắc nhạc.

| Ô | Dấu lặng xác nhận trên ảnh | `forward` tay phải trong XML thô | Phách tay phải sau OPT-2 và sau đọc lại |
| --- | --- | --- | --- |
| M8, M38 | Đen và đơn | 1 phách giữa chùm ba, đã bỏ | 9/2 |
| M10 | Hai lặng đơn | 1 phách giữa chùm ba, đã bỏ | 9/2, giữ hai lần đồng âm D4 giữa hai tay |
| M22 | Một lặng đơn | Không có | 9/2, giữ grace và nối qua M23 |
| M32 | Hai lặng đơn và một lặng đen | Không có | 9/2 |
| M34 | Đen, đơn, đen | 1 phách giữa hai dấu lặng, đã bỏ | 9/2 |

Không ô nào trong sáu ô chỉ sai do `forward`. Tay trái có 4 phách ký hiệu và khoảng vào trễ 1/2. Bỏ mọi khoảng trễ trong bản sao vẫn còn 6 cảnh báo tay phải và làm mất đồng thời ở M10. Giữ nguyên nốt và cảnh báo.

Sau CV và bộ giải tuplet, audit trên bản sao. Tối đa 6 ô cảnh báo/trang, tối đa 30 giây chung trong thời hạn trang. Chỉ đọc lại hệ khi đúng một khoảng trống vô danh nằm giữa hai nốt giải thích toàn bộ sai số và các đầu nốt khớp một-một với ảnh. Đòi hỏi cùng số ô, cao độ, bè, hợp âm, loại nốt, tỷ lệ tuplet và trường độ hữu tỉ, sai số cuối bằng 0 ở mọi bè. Chỉ chuyển thay đổi con trỏ và điều chỉnh backup, giữ XML gốc của tất cả nốt. Không có tọa độ, thiếu nhịp đầu trang hoặc kết quả mơ hồ thì giữ cảnh báo.

**Kiểm tra Noir** · XSD 4.0 đạt, 859/859 ID khớp, 807 sự kiện, PPQN 960, sai lệch tối đa 6,67 × 10⁻¹² ms. ♩ = 88, 23/23 grace có slash, 62 chùm ba trong MEI. M4 đủ 4 phách cả hai tay, 4 chùm. M31 có hai nhóm ba hợp âm và hai cặp ngoặc/số 3 trong SVG. M18 và M36 đều không có attributes lặp.

### Kiểm thử OPT-3

| Lệnh | Kết quả |
| --- | --- |
| `pytest tests/test_opt3_self_healing_perf.py -q` | 26/26 · 8,92 giây |
| `pytest -q --tb=short` | [471/471](tmp_out/opt3/full-final.log) · 106,46 giây, gồm 445 ca cũ |
| `pytest tests/qa_benchmark.py -q` | [14/14](tmp_out/opt3/qa-final.log) · 5,93 giây |
| `python -m backend.pipeline.cli tests/golden/g06.musicxml --out tmp_out/opt3/g06` | 7 sự kiện, PPQN 960, 0 ms |
| `npm.cmd --prefix frontend run build` | [TypeScript và Vite đạt](tmp_out/opt3/build.log) · 9,63 giây ở bước Vite |

Lượt đầu 469/471. Hai ca mô phỏng lỗi Audiveris đã chạy HOMR thật vì pipe đi ngoài `proc_guard.run_guarded`. Đã đưa pipe vào cùng đường quản lý timeout và hủy, nhóm kiểm tra lại đạt 31/31 trước khi chạy toàn bộ. Không thay đổi kiểm thử cũ. Test thời gian dùng tiến trình Python thật và bộ nhận diện giả lập cho CI. Profiler đo riêng lượt lặp với mô hình thật. Đối chiếu trực tiếp OPT-2 xác nhận ba XML thô, XML trong MXL, tập ID MusicXML và cả hai tệp MIDI khớp.

## Trạng thái sau OPT-1 và OPT-2

Windows, chế độ local. [Noir.pdf](tests/fixtures/Noir.pdf) gồm 3 trang scan, mỗi trang vẽ một ảnh, không có lớp chữ hoặc đường vector.
HOMR CPU nhận 12 / 12 / 4 khuông, tương ứng 17 / 18 / 6 ô.
Ảnh và XML thô của lượt chạy OPT-2 trùng từng byte với OPT-1.
Giữ tempo 88, xử lý watermark và loại khai báo thừa đầu trang của OPT-1.

| Kiểm tra Noir | OPT-1 | OPT-2 |
| --- | --- | --- |
| Cảnh báo trường độ | 14 ở 7 ô | 12 ở 6 ô |
| M4, hai bè | 14/3 | 4 phách, 4 chùm ba ở tay phải |
| M31, MEI và SVG | 0 chùm trong MEI | 2 nhóm × 3 hợp âm đen, 2 ngoặc và 2 số 3 |
| Grace có `slash="yes"` | 0/23 | 23/23, MEI `unacc`, không có tie trên grace |
| Độ dài grace MIDI | 119–120 tick | 59–60 tick |
| ID khớp / sự kiện MIDI | 859/859 · 807 | 859/859 · 807 |
| XSD 4.0 / PPQN / sai lệch tối đa | Đạt · 960 · 6,67 × 10⁻¹² ms | Đạt · 960 · 6,67 × 10⁻¹² ms |
| HOMR CPU, giây/trang | 63,87 / 66,69 / 50,73 | 62,76 / 62,71 / 30,37 |

- **M31** có sẵn 6 lần phát × 8/12 phách, đủ 4. HOMR lặp dấu tuplet trên từng thành viên hợp âm. Bộ lọc cũ giữ đầu và cuối trên hai thành viên khác nhau. Nay gom dấu về nốt chính trước khi ghép cặp.
- **M4** phách 2 có ba nốt móc đơn, một beam. HOMR đóng chùm ở nốt thứ hai, bỏ tỷ lệ 3:2 ở nốt cuối và thêm `forward`. Đã sửa đủ 3 × 1/3. SVG chỉ có một gạch ở phách này.
- **M5, M9, M19, M21, M25, M33, M35, M39, M40** thiếu slash từ XML thô. CV đo nét chéo trên ảnh đã làm sạch. MIDI dùng 1/16 phách cho grace có gạch, vẫn giới hạn phần lấy từ nốt chính.
- **M11, M22, M23** đã có lần lượt 2, 1, 1 grace. M11 và M23 đủ 4 phách. Không hạ cấp hoặc xóa nốt nào trên Noir.

| Ô cảnh báo OPT-1 | Phách ký hiệu tay phải | Chẩn đoán từ HOMR và ảnh |
| --- | --- | --- |
| M4 | 25/6 → 4 | Sai điểm đóng chùm, thêm 1/2 phách trống. Không có beam cấp 2 trong XML thô. |
| M8, M38 | 9/2 | Chùm 3 còn đủ. Khoảng trống 1 phách chen giữa chùm, có cả lặng đen và lặng đơn. |
| M10 | 9/2 | Tay trái 4 + 2/3 + 5/6 = 11/2. Mật độ mực tại 8 đầu nốt đã định vị lại đạt 89,75–94,75%. |
| M22 | 9/2 | Đã có nốt nhỏ trước chùm ba. Giữ các hợp âm có nối sang M23. |
| M32 | 9/2 | Hai lặng đơn liên tiếp có dấu in. Chùm ba và grace đều có sẵn. |
| M34 | 9/2 | Thừa 1 phách trống giữa hai dấu lặng. Chùm ba và grace đều có sẵn. |

[Kết quả biên dịch](tmp_out/opt2/compiled/) và [kiểm toán](tmp_out/opt2/audit.json) chỉ lưu cục bộ.

## Benchmark và kiểm thử

| Phép đo | Kết quả |
| --- | --- |
| `pytest tests/test_opt2_tuplet_and_cv_verifier.py` | 20/20 · 6,72 s |
| `pytest -q --tb=short` | 445/445 · 118,14 s, gồm 425 ca cũ |
| `pytest tests/qa_benchmark.py` | 14/14 · 8,30 s |
| CLI `tests/golden/g06.musicxml` | 7 sự kiện · PPQN 960 · 0 ms |
| `npm.cmd --prefix frontend run build` | TypeScript và Vite đạt · 15,44 s ở bước Vite |
| CV mới trên Noir, ms/trang | 190,94 / 376,62 / 172,60 trong lúc chạy pytest |
| So sánh hai cách xử lý khoảng trống | Xóa hết làm còn 6 cảnh báo nhưng tăng lên 809 sự kiện. Giữ trễ tương đối còn 12 cảnh báo, 807 sự kiện. |
| Vector OPT-1, trung vị 7 lượt, ms/trang | Für Elise 46,08 / 38,40 / 30,40 · Crush 33,18 / 16,82 |

## Còn mở tại thời điểm kết thúc OPT-2

- **OPT-2** · M8, M10, M34, M38 từ 11/2 xuống 9/2. M22, M32 vẫn 9/2. Tay phải có 9/2 phách ký hiệu, tay trái có 4 phách và vào trễ 1/2. Bỏ hết khoảng trễ làm hai nốt D4 đồng âm ở M10 phát hai lần. Cả 8 đầu nốt tay trái có mực. Cần bản đối chiếu trước khi sửa thêm.
- **OPT-3–OPT-5** · PLAN chưa phân lịch riêng. Còn thiếu bản chép chuẩn Noir để đo đúng sai từng nốt, tọa độ tin cậy khi engine thiếu `imgpos` và kiểm chứng watermark trên nhiều phông. PDF vector chưa ổn định dưới 50 ms/trang.
