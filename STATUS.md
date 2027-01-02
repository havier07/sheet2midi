# Sheet2Midi · UI-3A Polish · 02/01/2027

[Nhật ký S0–S5B](docs/history/status_archive_s0_s5b.md) · [OPT-1–3](docs/history/status_archive_opt1_opt3.md) · [OPT-4](tmp_out/opt4/comparison.json) · [OPT-5](tmp_out/opt5/comparison.json)

## UI-3A Polish

- Frontend dùng tooltip tùy chỉnh, marquee lặp khi có tràn, bốn mức chuyển động và zoom neo tâm. Khuông dùng SVG vector sẵn có, đổi chiều rộng sau 220 ms để giữ dòng. Sau bốn lần zoom, lệch tâm 0,31 px. Ảnh nguồn lệch dưới 0,004 px. Pause lệch 0 ms.
- Chặn cuộn cả vùng đệm và nút Về gốc, giữ pan khi chuyển tông. Đồng bộ tiêu đề nhóm Tải về, Tùy chỉnh và Thư viện. Tốc độ 0,25–4× có 10 preset, tối đa hai chữ số thập phân. Kéo qua 21 vị trí không đổi chiều rộng hoặc tọa độ ngang các nút.
- Lưu âm thanh, bố cục và chuyển động. Tách tông, A–B từng bài. Chrome kiểm tra reload, ô A, mức âm lượng trước khi tắt tiếng, tỷ lệ Sửa, dữ liệu sai và đổi bài. Đo tốc độ Piano Roll theo Web Audio được 2,499×, 3,003× và 4,096×. Kiểm tra khoảng cách phách và tránh phát trùng khi Spessa xác nhận vị trí.
- Nhập ngầm trong tab hiện tại. Bốn cách thu nhỏ giữ một kết nối và lịch sử. Nút Nhập báo %, bước và ETA. Hoàn tất ngầm chờ Mở ngay, lỗi cho xem chi tiết, chỉ Hủy gửi DELETE. Test dùng sự kiện giả lập để chủ động thời điểm hoàn tất và lỗi.
- Build đạt, Node/SDK 27/27, Chrome 11/11 gồm Motion, Studio, UI-3A, Polish, Background, Print, S2B, S3, S4C, UI-3B và S5A có OMR. Bốn bộ cuối chạy với API cục bộ và kho dữ liệu tạm. S5A phản hồi SVG và âm thanh 46,7 ms. S2B G04, G06 và 13.440 sự kiện lần lượt 59,95 / 59,99 / 60,00 FPS, trước sửa 54,82 / 58,63 / 46,17 FPS. Tải máy thay đổi giữa các lần đo.

## UI-3B · Phần 3, 4

- Nháp và Undo/Redo trong RAM, Ctrl+S gửi một PATCH có If-Match. Lỗi giữ nháp. Khôi phục v0 từ clean.mxl, không chạy lại OMR. Hỗ trợ sửa hợp âm, bè, lời, cao độ, đổi đồng âm, chọn nhiều và bố cục theo dòng gốc. Tối đa 4.096 lệnh mỗi phiên. Đóng tab có thể mất nháp.
- [pytest](tmp_out/ui3b-pytest-final.log) 553/553 · [Chrome](tmp_out/ui3b-ui3b-verified.log) · [S5A riêng](tmp_out/ui3b-s5a-solo.log) 97–189 ms mỗi PATCH. [Chạy cùng pytest](tmp_out/ui3b-s5a-final.log) từng có một PATCH OMR 787 ms.

## UI-1, UI-2 và UI-3A

- Studio, Piano Roll, DSP, nhập tệp, sửa nhạc và Spotlight. Nhận diện tông từ hóa biểu và MIDI, giữ WAV gốc, thư viện SQLite có xác nhận xóa. [pytest](tmp_out/ui3a-pytest.log) 548/548 · [Chrome](tmp_out/ui3a-browser.log) · [S2B](tmp_out/ui3a-final-s2b.log).

## OPT-5.1 · 01/01/2027

[Nghiệm thu](tmp_out/opt5_1/comparison.json) · [Waiting For Love](tmp_out/opt5_1/full/report.json) · [SVG](tmp_out/opt5_1/full/svg/) · [Noir](tmp_out/opt5_1/noir/report.json)

- Giữ 176 ô, 2.801 ID, 16/16 liên ba và 90/90 tie khớp sync_map. M176 đủ 8 tie. Tách pedal M100/M102. Mỗi MIDI có 2.665 Note On/Off, sai lệch dưới 0,000001 ms. Noir giữ 859 ID, 807 sự kiện và 12 cảnh báo. [pytest](tmp_out/opt5_1/pytest.log) 545/545 · [QA](tmp_out/opt5_1/qa.log) 14/14.
