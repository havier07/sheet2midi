# Sheet2Midi · UI-1 · 01/01/2027

[Nhật ký S0–S5B](docs/history/status_archive_s0_s5b.md) · [OPT-1–3](docs/history/status_archive_opt1_opt3.md) · [Đối chứng OPT-4](tmp_out/opt4/comparison.json) · [Đối chiếu OPT-5](tmp_out/opt5/comparison.json)

## UI-1 · Studio và kiểm tra trước khi nhập · 01/01/2027

**Piano Roll** · Bản cũ có cây chỉ mục theo cao độ nhưng dùng hai đồng hồ khác nhau cho cuộn và con trỏ. Lệnh tua của Spessa gửi bất đồng bộ sang worklet. Sau khi AudioContext chạy, giữ mốc phát cho đến khi nhận đúng vị trí, giới hạn hiệu chỉnh pha theo thời gian khung hình, đặt lại khi tua hoặc đổi vòng. Cùng một vị trí điều khiển cuộn và playhead. Tìm nhị phân theo trường độ tối đa của mỗi hàng, bỏ nhánh đã hết nốt, vẽ theo màu, lưu nền và phím vào canvas phụ.

| Chrome 1280 × 800 | FPS cũ | FPS cuối | Sai lệch bước lớn nhất khi bắt đầu |
|---|---:|---:|---:|
| g04 | 59,95 | 60,03 | 0,78 ms |
| g06 | 58,76 | 59,98 | 0,86 ms |
| 13.440 sự kiện | 54,99 | 60,13 | 0,95 ms |

Ba lần đo mẫu lớn sau sửa đạt 59,93 / 59,72 / 60,13 FPS. Lần cuối luồng chính báo 60 FPS, phân vị 95 thời gian nhận phản hồi worker 12,8 ms. Có khoảng cách giữa hai phản hồi lên tới 34 ms. Không ghi nhận bước lùi hay bước nhảy 544 ms trước đây trong kiểm thử khởi động. Kiểm thử bằng timestamp ở 60/120 Hz và hình học tại DPR 1/1,25/1,5/2. Chưa thử trên màn hình 120 Hz vật lý.

**Giao diện và âm thanh** · Kéo lưới để pan, tua trên thước, F bám lại, P thu gọn. Giữ dialog trên lớp trên cùng suốt lúc thoát, tách bề mặt chuyển động khỏi vỏ định vị. Kiểm tra getAnimations() lúc vào và ra, reduced motion, phím tắt, HUD, nhảy ô và hiển thị trên desktop/mobile. Web Audio kiểm tra mức 400%, tỉ lệ nén 20, trần soft-clip 0,933, IR 2,2 giây và bass +3 dB. WAV bản gốc giữ đường xuất riêng.

**Nhập tệp** · API health cung cấp giới hạn và ETA. Cache tra SHA-256 theo thứ tự tệp và khoảng trang, chỉ báo trúng cho tác vụ hoàn tất với tùy chọn mặc định. Tác vụ cũ có thể cần gửi lại một lần để tạo ánh xạ. Kiểm thử HTTP cache hit 14,9 ms trên localhost. Quét TypeScript 5 PDF thật mất 6,26–13,95 ms/tệp. PDF có ObjStm, cập nhật gia tăng hoặc lớn hơn 4 MiB trả số trang chưa xác định. PDFium trong worker kiểm tra phạm vi trang đã chọn. 10/10 trang đầu và cuối của 5 PDF khớp từng pixel sau tách khi render cùng tỷ lệ 0,5. Chưa chạy dịch vụ cloud thật.

**Kiểm thử** · [Pytest toàn repo](tmp_out/session1-pytest.log) đạt 538/538 trong 177,19 s. Sau khi bổ sung ca multipart, bộ API, PDF, cloud và OMR liên quan đạt 99/99. QA benchmark đạt 14/14. CLI g06.musicxml có 7 sự kiện, PPQN 960, sai lệch 0 ms. [Build TypeScript và Vite](tmp_out/session1-build.log) đạt. [Node](tmp_out/session1-node.log) đạt 20/20. Chrome đạt motion, studio, print, test:s2b, S3, S4C và S5A. S5A từ ArrowUp tới âm thanh 35,7 ms, tới SVG 47,6 ms. S4C đợi trạng thái mở để không nhầm menu đang thoát với menu có thể bấm.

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
