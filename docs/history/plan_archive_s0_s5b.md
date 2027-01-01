# Sheet2Midi · Kế hoạch v4.1

| Giai đoạn | Phạm vi | Điều kiện chuyển bước |
| --- | --- | --- |
| S0 | Khung Windows, cấu hình, hợp đồng dữ liệu, bảo mật, SQLite, quản lý tiến trình, Vite | Cài lõi, kiểm tra môi trường, pytest S0 và build frontend |
| S1A | Nhập bản nhạc số, chuẩn hóa NFC, MusicXML 4.0, XSD offline, từ điển | ID ổn định, kiểm định XSD và trường độ hữu tỉ |
| S1B | Verovio MEI 5.1 và cầu nối ID 10 trường | Khớp nốt, lời, khuông và trang kể cả voice 5 |
| S1C | Timeline toàn bản, repeat, volta, pickup, tie, đa lời | Đúng thứ tự phát và các đoạn nối qua lần lặp |
| S2A | Hiện thực hóa nhạc lý, kênh, pedal, grace, MPE | Kiểm tra Fraction, biên MIDI, đa khuông và bộ gõ |
| S2B | Ghi và đọc SMF 1, compiler, stems, sync_map 2.1 | Sai lệch khứ hồi dưới 0,5 ms, cân bằng note-on/off và kiểm thử thuộc tính |
| S3 | API job, giới hạn tải, worker spawn, SSE, SDK và trình phát web | Hủy, phát lại sự kiện, đồng bộ bản nhạc, piano roll và karaoke |
| S4A | PDF, ảnh, tọa độ và tiền xử lý CV | Kiểm tra xoay, alpha, độ phân giải và định tuyến theo khuông |
| S4B | Audiveris, HOMR cô lập, ghép trang | Giữ đúng movement, part, divisions và giới hạn thời gian |
| S4C | OCR hai lượt và phân loại văn bản đa ngôn ngữ | Kiểm tra dấu, cụm ký tự, neo ngữ nghĩa và tọa độ |
| S5A | HITL, VoiceTimeline, biên tập web và phiên bản | Xung đột trả 409, biên dịch lại dưới 500 ms |
| S5B | Cloud tùy chọn, bảo vệ ngân sách, QA toàn tuyến | Kiểm tra local/cloud, 10 golden, 10 adversarial, property tests và benchmark |

Giữ các kiểm thử của giai đoạn trước ở mỗi bước. Đối chiếu 26 ràng buộc trong AGENTS.md trước khi chuyển giai đoạn.
