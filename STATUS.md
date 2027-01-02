# Sheet2Midi · Track A · M0 · 02/01/2027

[Nhật ký S0–S5B](docs/history/status_archive_s0_s5b.md) · [OPT-1–3](docs/history/status_archive_opt1_opt3.md) · [OPT-4](tmp_out/opt4/comparison.json) · [OPT-5](tmp_out/opt5/comparison.json)

## M0 · Kiểm toán cục bộ

- [Báo cáo](docs/AI_AUDIT_M0.md) · [28 ONNX](tmp_out/m0/onnx_audit.json) · [64 lớp](shared/data/symnet_labels.json) · [Manifest](models/manifest.json) planned. Decoder đã có KV-cache và INT8. SegNet đã chia tile 320. Không có DirectML EP. HOMR CC BY-SA không đưa vào .s2mbin. Chặn phát hành hai trọng số VietOCR chưa rõ quyền.
- Noir 240,30 s lạnh và 246,26 s ấm khi RAM thấp. Ngoài session HOMR 32,07%, decoder 28,15%. Sàn Amdahl ba graph 117,66 s. XML sạch và cả hai MIDI khớp OPT-5.1. Không sửa OMR v4.6, không chạy lại toàn bài Waiting For Love hoặc Crush 2.
- [Pytest M0](tmp_out/m0/pytest.log) 5/5 · [Golden, adversarial, properties và OPT](tmp_out/m0/regression.log) 173/173.

## UI-3C · Hoàn tất · Chrome 12/12

- Kéo thêm tệp, sắp trang và ETA theo SSE. Piano Roll ngủ khi dừng, điều chỉnh DPR và nhịp vẽ. Phím đàn, toàn màn hình F11/Esc, tốc độ log2. Giữ backend và WAV.
- [Build](tmp_out/ui3c-build.log) đạt · [Node/SDK](tmp_out/ui3c-node.log) 33/33 · [Chrome UI-3C](tmp_out/ui3c-ui3c.log) đạt, gồm âm thanh thật, 0 khung khi dừng, SSE và F11 gốc giả lập.
- Giữ kết quả 9 bộ đã đạt gồm UI-3C, Studio, UI-3A, Background, Print, S3, S4C, UI-3B và [S5A có OMR](tmp_out/ui3c-s5a.log). S5A âm thanh 77 ms, SVG 110 ms, PATCH HTTP tới 9.562 ms. S4C trang 2/3 quá hạn vẫn còn khoảng 28s. Không sửa SSE backend, không chạy pytest.
- Sau khi giải phóng RAM, chạy lại tuần tự 3 bộ còn lại trên cùng bản build. [Motion](tmp_out/ui3c-motion.log) đạt 18 hiệu ứng mở/đóng. [S2B](tmp_out/ui3c-s2b.log) G04/G06/13.440 sự kiện trước sửa 60,05/59,99/60,26 FPS, sau sửa 60,01/59,57/58,88 FPS, đều ≥ 58. [Polish](tmp_out/ui3c-polish.log) đặt 2,5×/3×/4×, đo 2,558×/2,984×/4,017×. Không tái hiện lỗi chờ SVG hay mức 2,07× trước đó.

## UI-3A Polish

- Tooltip tùy chỉnh, marquee khi tràn và bốn mức chuyển động. Sau bốn lần zoom lệch tâm khuông 0,31 px, ảnh nguồn dưới 0,004 px. Pause lệch 0 ms. Giữ pan khi chuyển tông. Lưu âm thanh, bố cục và chuyển động. Tách tông, A–B từng bài. Kéo qua 21 vị trí tốc độ không làm xê dịch các nút. Đo theo Web Audio được 2,499×, 3,003× và 4,096×.
- Nhập ngầm giữ kết nối và lịch sử khi thu nhỏ. Chỉ Hủy gửi DELETE. Build đạt, Node/SDK 27/27 và Chrome 11/11. S5A phản hồi SVG và âm thanh 46,7 ms. S2B G04, G06 và 13.440 sự kiện đạt 59,95 / 59,99 / 60,00 FPS.

## UI-3B · Phần 3, 4

- Nháp và Undo/Redo trong RAM, Ctrl+S gửi một PATCH có If-Match. Lỗi giữ nháp. Khôi phục v0 từ clean.mxl, không chạy lại OMR. Hỗ trợ sửa hợp âm, bè, lời, cao độ, đổi đồng âm, chọn nhiều và bố cục theo dòng gốc. Tối đa 4.096 lệnh mỗi phiên. Đóng tab có thể mất nháp.
- [pytest](tmp_out/ui3b-pytest-final.log) 553/553 · [Chrome](tmp_out/ui3b-ui3b-verified.log) · [S5A riêng](tmp_out/ui3b-s5a-solo.log) 97–189 ms mỗi PATCH. [Chạy cùng pytest](tmp_out/ui3b-s5a-final.log) từng có một PATCH OMR 787 ms.

## UI-1, UI-2 và UI-3A

- Studio, Piano Roll, DSP, nhập tệp, sửa nhạc và Spotlight. Nhận diện tông từ hóa biểu và MIDI, giữ WAV gốc, thư viện SQLite có xác nhận xóa. [pytest](tmp_out/ui3a-pytest.log) 548/548 · [Chrome](tmp_out/ui3a-browser.log) · [S2B](tmp_out/ui3a-final-s2b.log).

## OPT-5.1 · 01/01/2027

[Nghiệm thu](tmp_out/opt5_1/comparison.json) · [Waiting For Love](tmp_out/opt5_1/full/report.json) · [SVG](tmp_out/opt5_1/full/svg/) · [Noir](tmp_out/opt5_1/noir/report.json)

- Giữ 176 ô, 2.801 ID, 16/16 liên ba và 90/90 tie khớp sync_map. M176 đủ 8 tie. Tách pedal M100/M102. Mỗi MIDI có 2.665 Note On/Off, sai lệch dưới 0,000001 ms. Noir giữ 859 ID, 807 sự kiện và 12 cảnh báo. [pytest](tmp_out/opt5_1/pytest.log) 545/545 · [QA](tmp_out/opt5_1/qa.log) 14/14.
