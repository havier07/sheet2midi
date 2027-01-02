# Sheet2Midi — Active Roadmap

> **Baseline hiện tại:** `v4.5-omr-opt-complete` (`3519007`) — 529/529 pytest, 14/14 QA, 0 drift.  
> **Lịch sử đã hoàn tất:** [Kế hoạch S0–S5B](docs/history/plan_archive_s0_s5b.md) · [Nhật ký S0–S5B](docs/history/status_archive_s0_s5b.md) · [OPT-1..OPT-3](docs/history/status_archive_opt1_opt3.md)

## Track 0 — Polish & Bugfix trước khi chuyển kiến trúc (`v4.6`)
- [x] **UI-1 (Studio Core & Pre-flight):** Gỡ 3-Strike Piano Roll (`>= 58–60 FPS`, hết nhảy đầu phát & rung playhead), Pan khung nốt, Toggle trượt mượt, Motion `@keyframes` thật cho mọi popover/modal, `ToggleSwitch`, Web Audio DSP 400% + Limiter/Bass/Reverb/Smart Beat, phím tắt YouTube (`0–9`, `±5s`), Pre-flight Import + `page_range` + Hover Marquee.
- [x] **UI-2 (HITL Studio Pro):** Gộp Ribbon Editor (nút nốt nhạc SVG, `♯/♭/♮` và `.` khóa theo khả năng API, Undo/Redo, nhảy thẳng tới ô cảnh báo OMR), Audible Preview, đồng bộ cuộn hai bên, Spotlight Ảnh nguồn + Resizable Split Pane.
- [x] **OPT-5.1 (Waiting For Love):** SVG có 12/12 mũi tên, một hàng gạch (cresc.) M75 và một tempo 120. Tách pedal M100/M102 và ranh giới ô. M176 đủ 8 tie, 0 slur. Xác nhận D3 phách 4.5 M174. Khóa cache opt5.1. [Nghiệm thu](tmp_out/opt5_1/comparison.json).
- [x] **UI-3A (phần 1, 2, 5) · 02/01/2027** — Tông gốc MusicXML/MIDI, bánh xe 12 tông và ±12 bán cung. Đồng bộ Pause, giữ tâm zoom ảnh và khuông, thống nhất dropdown tối. Thư viện SQLite hỗ trợ đổi tên, chọn nhiều và dọn cache có xác nhận. Giữ API hủy v1 và WAV gốc. [Nghiệm thu](STATUS.md).
- [x] **UI-3B (phần 3, 4) · 02/01/2027** — Nháp trong RAM, lưu thủ công, cảnh báo khi rời bài, khôi phục v0 và PATCH v2. HITL Studio Pro có bộ đếm phách, sửa từng nốt hợp âm, chuyển tay/bè, chọn nhiều, kéo cao độ, sửa lời tại khuông và bố cục theo dòng gốc. [Nghiệm thu](STATUS.md).
- [x] **UI-3C · 02/01/2027** — Kéo thêm tệp, ETA theo bước và trang, Piano Roll tự điều chỉnh theo nhịp màn hình, phím đàn nghe thử, toàn màn hình và tốc độ theo thang logarit. [Nghiệm thu](STATUS.md).

## Track A — AI/ML Acceleration & Colab Training Forge (`v4.8`)
- [x] **M0** · [Kiểm toán 28 ONNX, giấy phép và profiling Noir](docs/AI_AUDIT_M0.md) · [64 nhãn s2m-symnet](shared/data/symnet_labels.json) · [Schema manifest](shared/data/manifest.schema.json).
- [ ] **M1:** Lượng tử hóa INT8 + KV-Cache Decoder, bật DirectML Disk Shader Cache cho SegNet, Adaptive Hardware Scheduler cho máy 8 GB RAM (`Noir.pdf` ấm `< 45s`, 0 hồi quy độ chính xác).
- [ ] **M2:** Colab Training Forge sinh ~80k mẫu đa font SMuFL (`Bravura`, `Leland`, `Petaluma`, `Maestro`, `Gonville`) + hard negatives.
- [ ] **M3:** Huấn luyện & lượng tử hóa `s2m-symnet.onnx` (~2–4 MB INT8, `< 40 ms/trang`, Macro-F1 `>= 98.5%`).
- [ ] **M4:** Tích hợp Hybrid CV + `s2m-symnet` vào pipeline, khóa `models/manifest.json` (`SHA-256`).

## Track B — Client-First Architecture & IP Protection (`v5.0-GA`, $0/tháng)
- [ ] **C0:** Chuẩn bị Rust + `wasm-pack` + `tauri-cli v2`, mở nhánh `v5-client-first`, giữ bản Python `v4.8` làm Reference Oracle đối chiếu parity.
- [ ] **P0:** Cargo Workspace 6 crate + `ExecutionBridge` thống nhất (Web WASM / Tauri IPC).
- [ ] **P1:** Port `s2m-symbolic` sang Rust (`Ratio<i64>`, SMF, MEI Bridge, HITL `< 20ms`, đầy đủ bản vá OPT-1..5.1).
- [ ] **P2:** Port `s2m-cv` (SIMD/Rayon, `< 150ms/trang`) & `s2m-text` (5-Zone, Metronome Fusion, NFC).
- [ ] **P3:** Port `s2m-omr` (`ort` DirectML/WebGPU + `s2m-symnet`, `stitcher.rs`, PDFium/`pdf.js`) & `s2m-wasm`.
- [ ] **P4:** Web PWA 5 luồng + OPFS Model Manager + Verovio WASM động (LGPL) + Cloudflare Pages COOP/COEP.
- [ ] **P5:** Tauri v2 Desktop (`< 15–20 MB`, RAM nhàn rỗi `< 90 MB`, Disk Shader Cache, External Tool Bridge cho Audiveris/MuseScore).
- [ ] **P6:** Bảo mật 5 tầng (`s2m-license` Ed25519, `.s2mbin` AES-256-GCM in-memory + `zeroize`, binary hardening, `edge-gate/` Cloudflare Workers Free).
- [ ] **P7:** 10 Ca Test "Ác mộng", `docs/BENCHMARKS.md`, rà soát giấy phép Third-Party, phát hành `v5.0-GA`.
