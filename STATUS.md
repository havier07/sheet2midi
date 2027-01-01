# Sheet2Midi · UI-3B · 02/01/2027

[Nhật ký S0–S5B](docs/history/status_archive_s0_s5b.md) · [OPT-1–3](docs/history/status_archive_opt1_opt3.md) · [OPT-4](tmp_out/opt4/comparison.json) · [OPT-5](tmp_out/opt5/comparison.json)

## UI-3B · Phần 3, 4

- Phiên Sửa giữ lệnh và Undo/Redo trong RAM. Ctrl+S gửi một PATCH có If-Match. Lỗi giữ nguyên nháp. Có thể hoàn tác qua mốc lưu bằng cách phát lại trên phiên bản đầu phiên. Tối đa 4.096 lệnh mỗi phiên. Bản nháp mất khi đóng tab nếu bỏ qua cảnh báo trình duyệt.
- v0 dùng chính MusicXML trong clean.mxl của lần nhập (API v1), tách khỏi các thư mục v2 trở đi. POST /api/v1/jobs/{id}/score/restore kiểm tra If-Match và tạo phiên bản kế tiếp. Kiểm tra khôi phục hai lần cho MusicXML giống từng byte. Không chạy lại OMR.
- Dấu hóa, E đổi đồng âm dấu đơn, chấm dôi, hợp âm, khớp âm, cường độ, nốt/lặng, Alt+1/2 và bộ đếm phách từng bè. Chuyển bè giữ vị trí bằng forward/backup và từ chối ghi chồng. Shift+click, kéo dọc, Ctrl+L, Space sang nốt sau và Shift+Space nhập khoảng trắng. Nghe ô nháp dùng piano và tempo đầu ô. MIDI hoàn chỉnh khi lưu.
- Bố cục mặc định tự động. Theo dòng gốc dùng sb/pb trong MEI nếu có. Chrome kiểm tra 1 → 2 dòng, giữ đúng một tempo 120, bốn thao tác không PATCH và một lần lưu v1 → v2. Cảnh báo khi rời Sửa, đổi bài, xóa bài, nhập mới, đóng hoặc tải lại tab.

## Nghiệm thu UI-3B

- [pytest](tmp_out/ui3b-pytest-final.log) 553/553 sau 191,56 s, kể cả batch lỗi không ghi dở, xung đột, chuyển bè và khôi phục. [Node/SDK](tmp_out/ui3b-node-final.log) 27/27. [Build](tmp_out/ui3b-build-final.log) đạt.
- [Chrome UI-3B](tmp_out/ui3b-ui3b-verified.log) đạt cả trường hợp 422 giữ nháp và chặn thoát, sửa tiếp sau chuyển bè, chọn nhiều, kéo nốt và sửa lời. [S5A với OMR độc lập](tmp_out/ui3b-s5a-solo.log) đạt. G07 phản hồi SVG/tiếng 65/44 ms so với 161/142 ms ở UI-3A. 15 PATCH mất 97–189 ms, trong đó ảnh OMR 166 và 156 ms. [Khi chạy cùng pytest](tmp_out/ui3b-s5a-final.log) một PATCH OMR mất 787 ms, vượt mục tiêu 500 ms.
- Chrome Motion, Studio, Print, UI-3A, S3, S4C đạt. [S2B](tmp_out/ui3b-s2b-final.log) G04 60,04 FPS, G06 60,05 FPS, 13.440 sự kiện 60,05 FPS. Không cài gói mới, không đổi lõi OMR.

## UI-3A · Phần 1, 2, 5

- Nhận diện tông từ hóa biểu và sự kiện MIDI. Giữ WAV gốc. Pause sai lệch 0 ms. Lệch tâm khuông 0,31 px sau bốn lần zoom, ảnh nguồn 0,004 px. Thư viện SQLite giữ metadata sau HITL và có xác nhận xóa. [pytest](tmp_out/ui3a-pytest.log) 548/548, [Chrome](tmp_out/ui3a-browser.log), [S2B](tmp_out/ui3a-final-s2b.log) đạt.

## OPT-5.1 · 01/01/2027

[Nghiệm thu](tmp_out/opt5_1/comparison.json) · [Waiting For Love](tmp_out/opt5_1/full/report.json) · [SVG](tmp_out/opt5_1/full/svg/) · [Noir](tmp_out/opt5_1/noir/report.json)

- Tiền xử lý lại PDF và so từng pixel với ảnh OPT-5 trước khi dùng XML thô HOMR đã lưu (9 + 3 trang). Chạy lại xử lý ký hiệu, ghép trang, XSD, biên dịch, đọc MIDI và render MEI.
- Waiting For Love giữ 176 ô, 0 cảnh báo, 2.801 ID, 16/16 ngoặc liên ba. M176 có 8 tie thay cho 6, bỏ slur giả khi ảnh xác nhận hai cung và phía trên beam trống. Khóa Sol và hai dấu thăng trên PDF cho F♯4–B4 → F♯4–B4–D5. 90/90 tie khớp sync_map, 2.665 Note On/Off mỗi bản MIDI, sai lệch < 0,000001 ms.
- M74–75 có hai đoạn gạch không chồng nhau sau dàn trang. M163–164 giữ nguyên. Neo Ped. theo tay trái, M100/M102 đổi ở phách 3, khoảng cách nhỏ nhất từ dấu nhả tới Ped. cùng dòng là 515 đơn vị SVG. 195 cặp CC64 có tick tăng nghiêm ngặt, thêm reset cuối track.
- Noir giữ 859 ID, 807 sự kiện và 12 cảnh báo. Crush 2 giữ định tuyến Audiveris. [pytest](tmp_out/opt5_1/pytest.log) 545/545 và [QA](tmp_out/opt5_1/qa.log) 14/14 đạt.
