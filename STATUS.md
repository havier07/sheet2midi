# Sheet2Midi · UI-1 và UI-2 · 01/01/2027

[Nhật ký S0–S5B](docs/history/status_archive_s0_s5b.md) · [OPT-1–3](docs/history/status_archive_opt1_opt3.md) · [Đối chứng OPT-4](tmp_out/opt4/comparison.json) · [Đối chiếu OPT-5](tmp_out/opt5/comparison.json)

## UI-1

Hiệu ứng mặc định Đầy đủ, lưu cục bộ. Tự động theo hệ điều hành, Tối giản giữ fade 150 ms. Chrome kiểm tra cả opacity trung gian khi bật giảm chuyển động. Khối nâng cao thu mở bằng lưới. Khoảng trang hiện với cả PDF chưa đếm được.

PDF trên 4 MiB chỉ đọc 64 KiB đầu và 256 KiB cuối để kiểm tra mã hóa và tìm /Count ở gốc /Pages. Hai mẫu tổng hợp 10 và 50 MiB trước đây trả null, nay cùng nhận đúng 37 trang. Trung vị 11 lần đo Node lần lượt 2,34 và 5,32 ms. Đây là thời gian quét sơ bộ, không gồm SHA-256 khi tra cache. Nếu thiếu gốc, có cập nhật gia tăng hoặc kết quả mâu thuẫn, chờ máy chủ xác minh.

Piano Roll dùng một màu cho nốt đang phát, từ 9 px có viền. Rê vào đầu phát giữ nhạc, thả kéo hoặc rời vùng bắt tiếp tục theo trạng thái trước đó. Giữ nguyên pan lưới và chế độ bám.

## UI-2

Ribbon có 7 trường độ SVG, chuyển cảnh báo theo ô, chỉnh lời, nghe thử và lịch sử trong phiên Sửa. Undo/Redo gắn lại ID theo phiên bản và gửi If-Match. Xóa nốt đơn thành lặng cùng trường độ trong một PATCH. Khôi phục lời của nốt đã xóa cần PATCH thứ hai để dùng ID mới. Kênh piano nghe thử riêng, WAV vẫn dùng đường xuất offline. Ảnh nguồn có lớp phủ, zoom, pan và thanh chia. Khuông nhạc ưu tiên lựa chọn trong editor khi dàn lại trang.

API hiện chỉ nhận pitch MIDI, tự viết dấu thăng, từ chối trường độ ngoài 7 giá trị cơ bản. Khóa ♯/♭/♮ và chấm dôi. Không đổi thành lặng với thành viên hợp âm, nốt hoa mỹ, bộ gõ không định cao hay trường độ không biểu diễn được. Lịch sử không thể tái tạo mọi thuộc tính MusicXML ngoài schema.

## Kiểm thử frontend

- npm.cmd --prefix frontend run build đạt, TypeScript không lỗi. Node và SDK 24/24.
- Chrome đạt motion, studio, print, S3, S4C, S5A với HOMR cục bộ và test:s2b. Kiểm tra 160 ô, chuyển đúng trang và căn giữa ô 33 → 134 → 33. Ảnh steps.png đạt kiểm tra lớp phủ, thu phóng, tỷ lệ chia, cảnh báo nhịp và lời.
- test:s2b đo g04 59,95 FPS, g06 59,97 FPS, 13.440 sự kiện 60,05 FPS (UI-1 trước đó 60,13). Không ghi nhận bước lùi hay nhảy đầu phát. Sai lệch bước lớn nhất tương ứng 0,78 / 0,31 / 3,01 ms. Khoảng cách phản hồi worker có lúc tới 40 ms.
- S5A lần cuối từ ArrowUp đến âm thanh 61,1 ms, SVG 81,2 ms. Khi chạy đồng thời có PATCH OMR mất 810 ms qua HTTP và lượt quét PDF 10 MiB mất 22,69 ms. Không bảo đảm mọi lượt dưới 500 ms và 10 ms. Verovio vẫn cảnh báo RTL và thiếu glyph ở mẫu đa ngữ.

## Mốc hồi quy trước UI-2

[UI-1](tmp_out/session1-pytest.log) đạt 538/538 pytest, QA 14/14, CLI g06 có 7 sự kiện và sai lệch 0 ms. Không thay đổi backend trong đợt này.

[OPT-5](tmp_out/opt5/full/report.json) có 176 ô, 0 cảnh báo trường độ, 16/16 ngoặc liên ba, 88/88 tie khớp sync_map, 2.801/2.801 ID. MIDI trùng SHA-256 với OPT-4. [Noir](tmp_out/opt5/noir/report.json) giữ 859 ID, 807 sự kiện và 12 cảnh báo cũ. Crush 2 định tuyến Audiveris. OPT-5.1 trong PLAN vẫn chờ xử lý.
