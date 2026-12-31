# Sheet2Midi · OPT-2 · 01/01/2027

[Nhật ký nguyên văn S0–S5B](docs/history/status_archive_s0_s5b.md)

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

## Còn mở

- **OPT-2** · M8, M10, M34, M38 từ 11/2 xuống 9/2. M22, M32 vẫn 9/2. Tay phải có 9/2 phách ký hiệu, tay trái có 4 phách và vào trễ 1/2. Bỏ hết khoảng trễ làm hai nốt D4 đồng âm ở M10 phát hai lần. Cả 8 đầu nốt tay trái có mực. Cần bản đối chiếu trước khi sửa thêm.
- **OPT-3–OPT-5** · PLAN chưa phân lịch riêng. Còn thiếu bản chép chuẩn Noir để đo đúng sai từng nốt, tọa độ tin cậy khi engine thiếu `imgpos` và kiểm chứng watermark trên nhiều phông. PDF vector chưa ổn định dưới 50 ms/trang.
