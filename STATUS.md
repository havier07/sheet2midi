# Sheet2Midi · OPT-5.1 · 01/01/2027

[Nhật ký S0–S5B](docs/history/status_archive_s0_s5b.md) · [OPT-1–3](docs/history/status_archive_opt1_opt3.md) · [Đối chứng OPT-4](tmp_out/opt4/comparison.json) · [Đối chiếu OPT-5](tmp_out/opt5/comparison.json)

## OPT-5.1 · 01/01/2027

[Nghiệm thu](tmp_out/opt5_1/comparison.json) · [Waiting For Love](tmp_out/opt5_1/full/report.json) · [SVG](tmp_out/opt5_1/full/svg/) · [Noir](tmp_out/opt5_1/noir/report.json)

- Tiền xử lý lại PDF và so từng pixel với ảnh OPT-5 trước khi dùng XML thô HOMR đã lưu (9 + 3 trang). Chạy lại xử lý ký hiệu, ghép trang, XSD, biên dịch, đọc MIDI và render MEI.
- Waiting For Love giữ 176 ô, 0 cảnh báo, 2.801 ID, 16/16 ngoặc liên ba. M176 có 8 tie thay cho 6, bỏ slur giả khi ảnh xác nhận hai cung và phía trên beam trống. Khóa Sol và hai dấu thăng trên PDF cho F♯4–B4 → F♯4–B4–D5. 90/90 tie khớp sync_map, 2.665 Note On/Off mỗi bản MIDI, sai lệch < 0,000001 ms.
- M74–75 có hai đoạn gạch không chồng nhau sau dàn trang. M163–164 giữ nguyên. Neo Ped. theo tay trái, M100/M102 đổi ở phách 3, khoảng cách nhỏ nhất từ dấu nhả tới Ped. cùng dòng là 515 đơn vị SVG. 195 cặp CC64 có tick tăng nghiêm ngặt, thêm reset cuối track.
- OPT-5 trên đĩa đã có 12/12 glyph EAAD xoay −90°, D3 móc đơn cuối M174 từ XML thô đến SVG và đúng một tempo 120. Đã kiểm tra lại cả ba, giữ nguyên dữ liệu. Khóa OMR cũ vẫn là opt2-omr-v1. Đổi khóa job và preflight trong routes_jobs sang opt5.1.
- Noir giữ mọi chỉ số, SHA-256 XML và hai MIDI, 859 ID, 807 sự kiện, 12 cảnh báo. Crush 2 giữ định tuyến Audiveris, 16/4 khuông gồm 8/2 khuông một dòng, cùng phạm vi kiểm tra OPT-5.
- [pytest](tmp_out/opt5_1/pytest.log) 545/545, [QA](tmp_out/opt5_1/qa.log) 14/14 và [build frontend](tmp_out/opt5_1/build.log) đạt. Không sửa frontend.

## UI-1

Hiệu ứng mặc định Đầy đủ, lưu cục bộ. Tự động theo hệ điều hành, Tối giản giữ fade 150 ms. Chrome kiểm tra cả opacity trung gian khi bật giảm chuyển động. Khối nâng cao thu mở bằng lưới. Khoảng trang hiện với cả PDF chưa đếm được.

## UI-2

Ribbon có 7 trường độ SVG, chuyển cảnh báo theo ô, chỉnh lời, nghe thử và lịch sử trong phiên Sửa. Undo/Redo gắn lại ID theo phiên bản và gửi If-Match. Xóa nốt đơn thành lặng cùng trường độ trong một PATCH. Khôi phục lời của nốt đã xóa cần PATCH thứ hai để dùng ID mới. Kênh piano nghe thử riêng, WAV vẫn dùng đường xuất offline. Ảnh nguồn có lớp phủ, zoom, pan và thanh chia. Khuông nhạc ưu tiên lựa chọn trong editor khi dàn lại trang.

[Mốc UI-1](tmp_out/session1-pytest.log) đạt 538/538 pytest, QA 14/14. UI-2 đạt build, Node và SDK 24/24, Chrome studio, print, S3, S4C, S5A và S2B. Một lượt PATCH OMR mất 810 ms khi chạy đồng thời. Verovio còn cảnh báo RTL và thiếu glyph đa ngữ.
