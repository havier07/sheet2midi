# Sheet2Midi · OPT-4 · 01/01/2027

[Nhật ký S0–S5B](docs/history/status_archive_s0_s5b.md) · [OPT-1–3](docs/history/status_archive_opt1_opt3.md)

## Cảm Ơn Người Đã Thức Cùng Tôi và Waiting For Love

Windows local, CPU. 9 trang vector PDFKit, 176 ô. Trang 1/3/5 có 32/59/41 đối tượng path, không có chữ trích được. Đo trước trên ba trang, sau đó chạy HOMR thật cả 9 trang và 3 trang Noir. Cột trước dùng kết quả trước sửa của trang 1/3/5 và XML HOMR thô của 6 trang còn lại, ghép lại khi tắt phần khôi phục OPT-4. Khi chạy lại phần sau OMR, đối chiếu từng pixel của ảnh dựng lại với đầu vào đã lưu. [Log nhận diện](tmp_out/opt4/read.log) · [Đối chiếu](tmp_out/opt4/comparison.json) · [Hiện vật](tmp_out/opt4/full/compiled/).

| Chỉ tiêu | Trước | OPT-4 |
|---|---|---|
| Trang 5, 25 ô | Audiveris 67,60 s | HOMR 36,92 s, cả bản 9/9 HOMR |
| Tay trái M87–98 sau sanitizer | 0 đầu chùm, 69/92 nốt chính có beam | 23 đầu chùm, 92/92, 23 chùm trong MEI |
| Trang 5, staccato / accent | 18 / 25 | 0 / 25, PDF có 25 dấu > |
| Pedal | 29 nhấn / 32 nhả, chỉ ở trang 5 | 195/195 cặp, 390 CC64 đúng thứ tự và reset cuối cả hai MIDI |
| Hairpin | 0 | 9/9 tại M5, 18, 26, 42, 51, 83, 116, 124, 148 |
| Dải cresc. | 0 | 2/2, M74–75 có (cresc.) nối hệ và M163–164 |
| Hướng arpeggio | 0, M27 có dấu trơn trên một nốt | 12/12 hướng lên, M27–32 và M133–138 |
| Tempo, tiêu đề | OPT-1 đã đọc J = 120, đặt ở M2, tiêu đề trống | M1, 500000 µs/quarter ở tick 0, đúng tiêu đề NFC và dòng Phùng Khánh Linh và Avicii |
| Attributes đầu trang | Còn staff-details tại M87 | Không lặp tại 8/8 ranh giới |
| Biên dịch | — | XSD 4.0 đạt, 2801/2801 ID, 2667 sự kiện, PPQN 960, sai lệch tối đa 3,33 × 10⁻¹¹ ms |

**Nguyên nhân** · Hai khoảng trống trang 5 chỉ còn 18 và 6 hàng trắng so với ngưỡng 20. Các vạch xuyên khuông xác nhận 6 cặp độc lập. Router giữ HOMR theo tài liệu khi còn bằng chứng cặp, giữ Audiveris cho hệ lớn và khuông một dòng. Trên XML Audiveris, beam có cả trên thành viên hợp âm, mất đầu chùm khi lọc. Đếm đường vẽ gốc độc lập cho thấy cả 12 chóp mũi tên cùng hình dạng. CV dùng gray_clean và tọa độ imgpos, giữ nguyên khi thiếu căn cứ. Đồng bộ theo phân số và divisions. [Đường vẽ](tmp_out/opt4/paths.json) · [Báo cáo](tmp_out/opt4/full/report.json).

**Đo riêng CV ký hiệu** · Một luồng OpenCV, trung vị 3 lần ấm từng trang rồi lấy trung vị các trang, thêm 254,94 ms/trang và 173,36 ms/trang Noir. Lần đầu 1,22 s gồm nạp OCR. [Số đo](tmp_out/opt4/cv_times.json). Nhận diện 9 trang và lưu ảnh, XML thô mất 348,30 s. Thời gian pytest có chồng lấp với nghiệm thu.

**Giới hạn** · Verovio bỏ qua 10 tie có cùng điểm đầu và cuối, ở M23, 24, 85, 89, 91, 93, 97 và 176 (3 dấu). Trùng vị trí với bản đối chứng. [Log](tmp_out/opt4/audit.log). Không khẳng định chính xác từng nốt hoặc mọi phách nhả pedal khi thiếu bản chép chuẩn.

## Noir

[Ba trang scan](tmp_out/opt4/noir/report.json) · 0 pedal, hairpin, arpeggio và dashes. SHA-256 MusicXML sạch và hai MIDI khớp OPT-3. Giữ ♩ = 88, 23/23 grace slash, M4 mỗi tay 4 phách và 4 chùm, M31 hai nhóm ba hợp âm, 2 ngoặc và 2 số. 859/859 ID, 807 sự kiện, sai lệch 6,67 × 10⁻¹² ms. Còn 12 cảnh báo trường độ tại M8, 10, 22, 32, 34, 38 như trước.

**Crush 2** · Kiểm tra định tuyến trên PDF thật. Cả hai trang (16 và 4 khuông, có khuông 1 dòng) đều chọn Audiveris.

## Kiểm thử

| Lệnh | Kết quả |
|---|---|
| pytest tests/test_opt4_cv_symbols.py -q | [33/33](tmp_out/opt4/target-final.log), 12,10 s |
| pytest -q --tb=short | [504/504 · 267,18 s](tmp_out/opt4/pytest-final.log) |
| pytest tests/qa_benchmark.py -q | [14/14](tmp_out/opt4/qa.log), 15,31 s |
| npm.cmd --prefix frontend run build | [TypeScript và Vite đạt](tmp_out/opt4/build.log), Vite 32,58 s |
| CLI g06.musicxml | 7 sự kiện, PPQN 960, 0 ms |
