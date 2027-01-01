# Sheet2Midi · OPT-5 · 01/01/2027

[Nhật ký S0–S5B](docs/history/status_archive_s0_s5b.md) · [OPT-1–3](docs/history/status_archive_opt1_opt3.md) · [Đối chứng OPT-4](tmp_out/opt4/comparison.json) · [Đối chiếu OPT-5](tmp_out/opt5/comparison.json)

## Cảm Ơn Người Đã Thức Cùng Tôi và Waiting For Love

[HOMR CPU](tmp_out/opt5/read.log) nhận dạng lại 9 trang trong 385,41 s. XML thô trùng từng byte với OPT-4. [Ghép và biên dịch](tmp_out/opt5/finish-final.log) từ XML mới, kiểm tra từng pixel gray_clean với ảnh đã lưu. [Báo cáo](tmp_out/opt5/full/report.json) · [MIDI và MEI](tmp_out/opt5/full/compiled/) · [SVG](tmp_out/opt5/full/svg/).

| Chỉ tiêu | OPT-4 | OPT-5 |
|---|---|---|
| Cảnh báo trường độ trên 176 ô | 0 | 0 |
| Ngoặc có số 3 ở 8 ô, cả hai tay | 16/16 | 16/16 |
| Ngoặc CV nhận độc lập | 4/16 | 16/16 |
| Khôi phục khi xóa tỷ lệ và dấu nhóm trên bản sao | 12/16 | 16/16 |
| Tie tự nối trong MEI | 10 | 0 |
| Cặp đầu cuối tie khớp sync_map | 68/88 | 88/88, SVG vẽ đủ |
| M176 | 4 phách mỗi tay, 3 tie tự nối | 4 phách mỗi tay, 6/6 tie đúng |

**Chẩn đoán** · M49, 50, 57, 58, 122, 123, 130, 131 đã có 3:2 và thẻ tuplet lặp trên thành viên hợp âm, OPT-4 đã gom về nốt chính. [Đường vẽ PDF](tmp_out/opt5/vector.json) xác nhận 16 ngoặc và một beam ở M176. CV đo dốc và hướng móc riêng cho từng khuông. Chỉ sửa liên ba khi hai tay đồng thuận duy nhất về vị trí và đủ 4 phách theo Fraction. M176 gốc giữ hai móc đơn. Mô phỏng hai móc kép trên cùng ảnh sửa được 7/2 → 4 khi có một gạch liên tục giữa hai thân nốt. [Đo trước/sau](tmp_out/opt5/cv_comparison.json).

Số ô cân bằng ở bản sao tăng từ 4/8 lên 8/8. Trung vị verify_page khi đo lại cùng ảnh, 3 lượt ấm mỗi trang, 1 luồng OpenCV, từ 137,28 lên 138,05 ms/trang và từ 173,73 lên 173,75 ms/trang Noir.

**Dấu nối** · HOMR ghi tied theo thứ tự start rồi stop trên 10 nốt giữa chuỗi. Đóng trước khi mở ở cả tie và tied, dọn slur trùng đúng hai đầu, giữ hướng nhất quán. M34 và M140 vòm trên, M42 và M148 hai vòm đối hướng đúng ảnh nguồn. [Kiểm tra](tmp_out/opt5/audit-final.log).

**Bảo toàn** · 0/8 ranh giới lặp attributes, 195/195 pedal, 390 CC64 và reset, 9/9 hairpin, 2/2 spanner, 12/12 arpeggio lên. Trang 5 giữ 23 chùm tay trái, 25 accent và 0 staccato. XSD 4.0 đạt, 2801/2801 ID, PPQN 960, 2667 Note-On/Off mỗi loại, sai lệch tối đa 3,33 × 10⁻¹¹ ms. Hai MIDI trùng SHA-256 với OPT-4.

## Hồi quy

[Noir](tmp_out/opt5/noir/report.json) · 3 trang HOMR, 120,61 s. MusicXML sạch và cả hai MIDI trùng SHA-256 với OPT-4. XSD đạt, 859/859 ID, 807 sự kiện, 6,67 × 10⁻¹² ms. Giữ tempo 88, 23/23 grace slash, M4 mỗi tay 4 phách, M31 hai ngoặc và hai số. Giữ 12 cảnh báo 9/2 tại M8, 10, 22, 32, 34, 38.

Crush 2 · Chỉ kiểm tra định tuyến như OPT-4. Cả hai trang thật có khuông một dòng, 16 và 4 khuông, đều chọn Audiveris.

## Kiểm thử

| Lệnh | Kết quả |
|---|---|
| pytest tests/test_opt5_cross_staff_tuplet_and_ties.py -q | [25/25](tmp_out/opt5/target-final.log) |
| pytest -q --tb=short | [529/529 · 176,68 s](tmp_out/opt5/pytest-final.log) |
| pytest tests/qa_benchmark.py -q | [14/14](tmp_out/opt5/qa.log) |
| CLI g06.musicxml | [7 sự kiện, PPQN 960, 0 ms](tmp_out/opt5/cli.log) |
| npm.cmd --prefix frontend run build | [TypeScript và Vite đạt](tmp_out/opt5/build.log) |
