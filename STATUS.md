# Sheet2Midi · S0

**Đạt gate S0 ngày 29/12/2026** trên Windows, Python 3.11.9 trong `.venv`, Node.js 26.14.0 và npm 11.21.3. Bước tiếp theo theo [PLAN.md](PLAN.md) là S1A.

## Kết quả xác minh

| Kiểm tra | Kết quả |
| --- | --- |
| `python -m pip install -r backend/requirements-core.txt` và `python -m pip check` | Cài thành công, không thiếu hay xung đột phụ thuộc |
| `python scripts/check_env.py` | 12 gói lõi nhập được, Partitura đọc được MusicXML, không có mido, python-rtmidi, PyMuPDF hay homr |
| `pytest tests/test_s0_scaffold.py` | 78/78 qua trong 8,98 giây, không bỏ qua ca nào |
| `npm run build` trong frontend | TypeScript strict và Vite 6.4.6 thành công, 28 module |
| `npm audit` trong frontend | 0 cảnh báo lỗ hổng tại thời điểm kiểm tra |
| `scripts/dev.ps1` | `/api/health` trả `ok` ở 8000 và qua proxy 5173. Sau Ctrl+C, cả 4 PID đã thoát, không còn cổng lắng nghe |

Đã kiểm tra định dạng đầu vào, giới hạn ZIP, Zip Slip, XML Billion Laughs, DNS hỗn hợp, HMAC, hạn token SSE 900 giây, 20 mã lỗi và phân số trong SyncMap v2.1. Kiểm thử SQLite bao gồm tranh chấp khi tạo job, ghi liên tiến trình bằng spawn, đọc bù after_id và phục hồi khi khởi động. Kiểm thử CLI bao gồm timeout, hủy theo job_id và trường hợp tiến trình cha thoát sớm.

## Cài mới trên Windows

Chạy từ thư mục gốc bằng PowerShell. Nếu đã có môi trường S0 trên máy này, chỉ cần chạy `.\scripts\dev.ps1` rồi mở http://localhost:5173.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe scripts/build_partitura.py
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-core.txt
.\.venv\Scripts\python.exe -m pip check
Push-Location frontend
try {
    npm.cmd ci
    npm.cmd run build
} finally {
    Pop-Location
}
.\.venv\Scripts\python.exe scripts/check_env.py
.\.venv\Scripts\pytest.exe tests/test_s0_scaffold.py
.\scripts\dev.ps1
```

Partitura 1.9.1 gốc phụ thuộc trực tiếp vào mido và nạp mô-đun MIDI khi import. Script kiểm tra SHA-256 mã nguồn trước khi dựng `partitura==1.9.1+s2m1` trong `.wheels/`. Bản này tắt các hàm đọc và ghi MIDI của Partitura. Cần dựng lại wheel trước khi cài trên bản clone mới. `backend/prohibited.txt` chặn cài bắc cầu các gói bị cấm.

## Phạm vi

- Cấu hình mặc định chạy local. Có thể sao chép `.env.example` thành `.env` để tùy chỉnh. Không sử dụng khóa rỗng cho các hàm ký.
- Khi khởi động, một API cục bộ duy nhất đánh dấu job queued/running còn sót là failed, xóa liên kết cache của chúng để cho phép thử lại và dọn artifact quá TTL. Tệp SQLite nằm ngoài thư mục artifact.
- Giao diện S0 hiển thị trạng thái API. Chuyển đổi bản nhạc, worker pool, SSE qua HTTP, OMR và cloud thuộc các bước sau. Chưa cài môi trường OMR. Chưa chạy thử nhánh Linux hay Python 3.12.
