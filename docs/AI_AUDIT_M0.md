# M0 · HOMR và s2m-symnet

Noir.pdf · 3 trang · 240.30 s lạnh, **246.26 s ấm**. Chặng lớn nhất khi ấm là **homr_other** (32.1%). Mục tiêu 45 s cần tăng tốc 5.47×.

## Đo trên máy cục bộ

Windows 11 Pro, i5-1135G7 4C/8T, Iris Xe, 7.68 GiB RAM khả dụng cho OS, AVX512VNNI=True. ORT ứng dụng 1.32.0 (AzureExecutionProvider, CPUExecutionProvider), HOMR 1.32.0 (AzureExecutionProvider, CPUExecutionProvider).

Một cặp đo trên cùng worker CPU. Lạnh gồm import và tạo session, không xóa cache đĩa OS. Ấm chạy lại suy luận thật, bỏ cache XML. Đồng hồ bắt đầu trước khi đọc PDF, dừng sau compile. Không tính validate, audit graph và khởi động Python cha. Prefetch song song chỉ tính thời gian đợi trang. homr_other gồm xử lý ảnh, tìm khuông, vòng Python, I/O và IPC ngoài session. fusion_router gồm PNG, ngữ cảnh, OCR và phần router ngoài CV. staff là graph quan hệ khuông.

| Chặng | Lạnh (s) | % | Ấm (s) | % |
|---|---:|---:|---:|---:|
| homr_other | 92.407 | 38.45 | 78.970 | 32.07 |
| decoder | 44.155 | 18.37 | 69.325 | 28.15 |
| segnet | 41.412 | 17.23 | 34.528 | 14.02 |
| encoder | 28.535 | 11.87 | 24.749 | 10.05 |
| fusion_router | 16.754 | 6.97 | 22.235 | 9.03 |
| compiler | 2.784 | 1.16 | 6.539 | 2.66 |
| pdf_preprocess_wait | 4.682 | 1.95 | 5.068 | 2.06 |
| staff | 0.414 | 0.17 | 2.444 | 0.99 |
| cv | 0.814 | 0.34 | 1.298 | 0.53 |
| sanitizer | 0.553 | 0.23 | 0.601 | 0.24 |
| numbers | 0.005 | 0.00 | 0.252 | 0.10 |
| stitch | 0.175 | 0.07 | 0.155 | 0.06 |
| other | 0.024 | 0.01 | 0.094 | 0.04 |
| imports | 5.329 | 2.22 | 0.000 | 0.00 |
| weights | 2.258 | 0.94 | 0.000 | 0.00 |

| Lượt | Trang 1/2/3 (s, router) | RSS đỉnh MiB | Private đỉnh MiB | RAM trống thấp nhất MiB |
|---|---|---:|---:|---:|
| Lạnh | 76.53 / 128.11 / 27.44 | 721.0 | 2160.1 | 0.24 |
| Ấm | 97.10 / 97.92 / 38.78 | 705.0 | 2305.2 | 0.48 |

Lấy mẫu cây tiến trình mỗi ~50 ms, cập nhật PID sau 10 mẫu. RSS có thể đếm trùng trang dùng chung, private là bộ nhớ cam kết riêng, không đồng nghĩa với RAM cư trú. Lượt khảo sát trước gặp E311 khi chạy ấm ở 180 s. Watchdog audit 600 s, giữ timeout sản xuất. Yêu cầu vượt ngân sách gốc trong cặp đo này gồm 0 trường hợp. RAM thấp và tải nền làm thời gian dao động. Không coi một cặp đo là phân vị hay lợi ích nhân quả của cache.

Đối chiếu lạnh/ấm bằng profile_noir.validate và SHA-256 của XML sạch, MIDI thường và strict. XSD đạt, 859 ID, 807 sự kiện, 12 cảnh báo, drift 6.67e-12 ms.

## Phản biện và lựa chọn M1

Decoder có 8 lớp × 8 đầu × 64, 32 cache_in/out, cache_len và token [1,1]. ScoreDecoder.generate dùng token cuối, tái sử dụng OrtValue và thu ngắn context sau bước đầu. Trên 28 khuông in, HOMR giải mã 14 hệ piano hai khuông, trung bình **99.93**, tối đa **132** token/hệ (không BOS/EOS). Không có chuỗi tách theo từng tay. Độ dài theo trang là [79, 104, 105, 101, 83, 96] / [123, 108, 99, 92, 92, 132] / [105, 80].

| Giả thuyết | Quyết định và rủi ro |
|---|---|
| Thêm KV-cache | Đã có. Đo bind/copy, xử lý logits và vòng Python trước khi thay graph. Kiểm tra parity từng token. |
| FP16 DirectML, tile theo trang | SegNet đã cố định 320×320, chỉ N động. 81 batch [2, 3, 320, 320]. Không có DmlExecutionProvider. Thử riêng N=1/2 với ORT DML biệt lập, đo copy và khởi tạo DX12. Chưa có bằng chứng shader biên dịch lại theo trang. |
| Dynamic INT8 decoder | Đã lượng tử hóa động, 70 MatMulInteger và 50 DynamicQuantizeLinear. Không lượng tử lại. 6 bảng embedding UINT8 và 6 đầu logits dùng MatMulInteger dù output FLOAT. Muốn giữ FP32 nguyên bản cần checkpoint gốc và xuất lại. |
| Dynamic INT8 encoder | 31 Gemm, 18 Conv, 0 MatMul. Thử chuyển Gemm đủ điều kiện sang MatMul + Add trên bản sao. Giữ Conv, LayerNorm, Softmax và cache theo độ chính xác gốc. Đối chiếu XML, hai MIDI và RAM. |
| Nhãn hình học và lời dài | Giữ ngữ cảnh CV cho pedal, tuplet, mũi tên. Để wedge, tie, gạch grace và dashes cho CV, chữ dài cho s2m-text. |

Amdahl trên lượt ấm, giữ nguyên mọi chi phí khác, với tỷ phần f và giới hạn 1/(1−f).

| Graph | Nếu nhanh gấp đôi (s) | Sàn lý tưởng (s) | Trần tăng tốc |
|---|---:|---:|---:|
| segnet | 228.99 | 211.73 | 1.16× |
| encoder | 233.88 | 221.51 | 1.11× |
| decoder | 211.60 | 176.93 | 1.39× |
| encoder+decoder | 199.22 | 152.18 | 1.62× |
| segnet+encoder+decoder | 181.96 | 117.66 | 2.09× |

Ngay cả khi bỏ thời gian ba graph, phần còn lại cần giảm thêm 72.66 s để chạm 45 s. Tách chi phí ngoài graph trước. Ưu tiên tái sử dụng worker và cache XML khi trang giống hệt.

Điểm khởi đầu scheduler M1, chưa benchmark A/B. Một job, CPU với decoder INT8 hiện tại, ORT tối đa 4 luồng không spin, OpenCV 2, SegNet batch 2. Private đỉnh 2.25 GiB. Dự trù thêm 1 GiB cho OS khi nhận job mới. Khi RAM khả dụng dưới 1 GiB, thử batch 1, tắt prefetch và không nạp thêm session GPU. Chỉ thử nâng lại khi trên 2 GiB sau hai trang. Đo lại theo tải, không tăng timeout sản xuất.

## 28 tệp ONNX · kể cả bản trùng

Đếm node graph chính trước tối ưu ORT. JSON lưu toàn bộ tên, shape, dtype, opset theo domain, histogram op, cả số node đệ quy qua nhánh If, số MatMul có vế phải hằng, SHA-256, bằng chứng license và từng request.

| Tệp | MiB | Opset | Node | Top 3 op | MatMul hằng |
|---|---:|---|---:|---|---:|
| models/arabic_PP-OCRv5_rec_mobile.onnx | 7.65 | 14 | 550 | Identity ×191, Add ×112, Mul ×72 | 9 |
| models/ch_PP-OCRv5_rec_mobile.onnx | 15.86 | 14 | 550 | Identity ×191, Add ×112, Mul ×72 | 9 |
| models/cyrillic_PP-OCRv5_rec_mobile.onnx | 7.70 | 14 | 550 | Identity ×191, Add ×112, Mul ×72 | 9 |
| models/devanagari_PP-OCRv5_rec_mobile.onnx | 7.57 | 7 | 578 | Identity ×191, Add ×112, Mul ×100 | 9 |
| models/korean_PP-OCRv5_rec_mobile.onnx | 12.86 | 14 | 550 | Identity ×191, Add ×112, Mul ×72 | 9 |
| models/latin_PP-OCRv5_rec_mobile.onnx | 7.54 | 14 | 550 | Identity ×191, Add ×112, Mul ×72 | 9 |
| models/th_PP-OCRv5_rec_mobile.onnx | 7.55 | 14 | 550 | Identity ×191, Add ×112, Mul ×72 | 9 |
| models/decoder_fp16.onnx | 19.27 | 17 | 2074 | Constant ×724, Unsqueeze ×301, Reshape ×132 | 18 |
| models/encoder_fp16.onnx | 54.21 | 17 | 984 | Constant ×319, Unsqueeze ×139, Reshape ×67 | 18 |
| models/UVDoc.onnx | 30.22 | 16 | 548 | Constant ×316, Conv ×45, BatchNormalization ×44 | 0 |
| .venv/logreg_iris.onnx | 0.00 | 1 | 3 | LinearClassifier ×1, Normalizer ×1, ZipMap ×1 | 0 |
| .venv/mul_1.onnx | 0.00 | 7 | 1 | Mul ×1 | 0 |
| .venv/sigmoid.onnx | 0.00 | 9 | 1 | Sigmoid ×1 | 0 |
| .venv/ch_PP-OCRv4_det_infer.onnx | 4.53 | 12 | 672 | Constant ×342, Add ×89, Mul ×86 | 0 |
| .venv/ch_PP-OCRv4_rec_infer.onnx | 10.35 | 12 | 860 | Constant ×420, Mul ×107, Add ×107 | 0 |
| .venv/ch_ppocr_mobile_v2.0_cls_infer.onnx | 0.56 | 11 | 566 | Constant ×308, Conv ×53, Add ×44 | 0 |
| .venv-homr/numbers_v1.onnx | 13.57 | 20 | 29 | Relu ×9, Conv ×8, Gemm ×4 | 0 |
| .venv-homr/segnet_308-3296ccd40960f90ca6ab9c035cca945675d30a0f.onnx | 54.66 | 18 | 88 | Conv ×31, Relu ×27, Concat ×9 | 0 |
| .venv-homr/staff_pieces_h1-165e413e0edb2d8d2486e2bface8f345e6641ec9.onnx | 1.31 | 17 | 26 | Conv ×9, Relu ×9, MaxPool ×4 | 0 |
| .venv-homr/staff_relations_pdmx2-cc40992a36690003f7ed2bebe197016f19242fa6.onnx | 1.50 | 17 | 25 | Conv ×9, Relu ×9, MaxPool ×4 | 0 |
| .venv-homr/decoder_pytorch_model_617-b37c78a93962ecd3b4d64c17c1e4e9452e695497.onnx | 45.16 | 18,5,1,1,1,1,1,1,1 | 640 | Mul ×213, MatMulInteger ×70, Cast ×70 | 0 |
| .venv-homr/encoder_pytorch_model_617-b37c78a93962ecd3b4d64c17c1e4e9452e695497.onnx | 50.38 | 17 | 243 | Mul ×45, Transpose ×37, Reshape ×33 | 0 |
| .venv-homr/logreg_iris.onnx | 0.00 | 1 | 3 | LinearClassifier ×1, Normalizer ×1, ZipMap ×1 | 0 |
| .venv-homr/mul_1.onnx | 0.00 | 7 | 1 | Mul ×1 | 0 |
| .venv-homr/sigmoid.onnx | 0.00 | 9 | 1 | Sigmoid ×1 | 0 |
| .venv-homr/ch_ppocr_mobile_v2.0_cls_mobile.onnx | 0.56 | 11 | 566 | Constant ×308, Conv ×53, Add ×44 | 0 |
| .venv-homr/PP-OCRv6_det_small.onnx | 9.47 | 11 | 464 | Identity ×147, Add ×111, Conv ×83 | 0 |
| .venv-homr/PP-OCRv6_rec_small.onnx | 20.25 | 11 | 480 | Identity ×135, Add ×105, Conv ×57 | 9 |

Phân loại theo tệp · RapidOCR 13, VietOCR 2, UVDoc 1, ORT samples 6, HOMR 6

| HOMR | MatMul | MatMulInteger | Gemm | Conv | Attention | MultiHeadAttention | LayerNormalization | SkipLayerNormalization | Loop | If |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| numbers_v1 | 0 | 0 | 4 | 8 | 0 | 0 | 0 | 0 | 0 | 0 |
| segnet_308 | 0 | 0 | 0 | 31 | 0 | 0 | 0 | 0 | 0 | 0 |
| staff_pieces_h1 | 0 | 0 | 2 | 9 | 0 | 0 | 0 | 0 | 0 | 0 |
| staff_relations_pdmx2 | 0 | 0 | 2 | 9 | 0 | 0 | 0 | 0 | 0 | 0 |
| decoder_pytorch_model_617 | 0 | 70 | 0 | 0 | 0 | 16 | 1 | 25 | 0 | 1 |
| encoder_pytorch_model_617 | 0 | 0 | 31 | 18 | 0 | 0 | 18 | 0 | 0 | 0 |

Đếm theo tên op. Attention phân rã vẫn có thể xuất hiện dưới dạng MatMul và Softmax.

<!-- M0:spec -->
## Đối chiếu v4.6

Ở lần nghiệm thu M0, SHA-256 của clean XML, output.mid và output_strict.mid đều khớp [Noir OPT-5.1](../tmp_out/opt5_1/noir/report.json). [Lần khảo sát OPT-3](../tmp_out/opt3/profile/after/report.json) đo 168,26 s, trong đó decoder 29,18%, SegNet 17,93% và encoder 8,32%. Khác biệt tải và phiên bản khiến hai lần đo không đủ để kết luận hồi quy. Waiting For Love và Crush 2 không chạy lại toàn bài. Không thay đổi mã xử lý hoặc model sản xuất.

Các bằng chứng cho M1 nằm trong graph và mã cục bộ. Đối chiếu `homr/transformer/decoder_inference.py` (generate, init_cache), `staff_parsing_tromr.py` (grandstaff), `segmentation/inference_segnet.py` (extract_patch) và [wrapper CPU](../backend/pipeline/omr/_homr_inference.py). Trường integer_heads trong JSON lần ngược từ từng logits qua Reshape, Add, Mul và Cast tới MatMulInteger. Các mốc RAM đề xuất cần thử nghiệm riêng với cùng tải nền.

## Quyền phân phối và clean-room

Chính sách phát hành M0 theo bằng chứng tại máy. Trạng thái cho phép đóng gói luôn đi kèm điều kiện của giấy phép. Chưa cấp phép thương mại cho cả chuỗi dữ liệu huấn luyện.

| Thành phần | Mã nguồn | Trọng số và xử lý |
|---|---|---|
| HOMR 1.0.0 | AGPL-3.0. [Ngoại lệ §7](https://github.com/liebharc/homr/blob/main/LICENSE_EXCEPTION.md) chỉ áp dụng thư viện homr/ cho module độc lập chỉ gọi API. Training vẫn AGPL. Giữ nguồn tương ứng của thư viện và mọi sửa đổi, ngoại lệ, thông báo dưới đây và nghĩa vụ mạng §13 khi sửa. | [CC BY-SA 4.0](https://github.com/liebharc/homr/blob/main/LICENSE_WEIGHTS.md) cho SegNet, encoder, decoder, numbers và hai graph staff. Có thể kèm bản gốc mở, ghi công, liên kết giấy phép, ghi thay đổi. Phân phối bản phái sinh cùng điều kiện. **Cấm .s2mbin hạn chế quyền người nhận**, kể cả bản INT8/FP16 theo chính sách M0. |
| UVDoc | [Gốc MIT](https://github.com/tanguymagne/UVDoc), [PaddleOCR Apache-2.0](https://github.com/PaddlePaddle/PaddleOCR). Giữ thông báo MIT nếu dùng mã gốc. | [Bản Paddle](https://huggingface.co/PaddlePaddle/UVDoc) và [ONNX monkt](https://huggingface.co/monkt/paddleocr-onnx/blob/main/preprocessing/doc-unwarping/UVDoc.onnx) Apache-2.0. Đối chiếu SHA-256 LFS. Cho phép đóng gói có thông báo. |
| RapidOCR | rapidocr-onnxruntime 1.4.4 và rapidocr 3.10.1 Apache-2.0, tác giả RapidOCR. | Ba tệp v4/cls, bảy rec v5 và ba tệp v6/cls. Đối chiếu SHA-256 với rapidocr/default_models.yaml và MODEL_LICENSES.md trong dist-info. Apache-2.0, ghi công Baidu/PaddleOCR và chủ thể tương ứng. Cho phép đóng gói có thông báo. Từ điển và font cần xét riêng. |
| VietOCR | [Mã gốc Apache-2.0](https://github.com/pbcquoc/vietocr/blob/master/LICENSE) | [Hai bản FP16 của dzngo](https://huggingface.co/dzngo/vietocr-models/tree/a21568c13de5455052e78b8e76978259aab393da) khớp hash trong prepare_ocr_models.py. Chưa thấy cấp phép trọng số riêng. Chặn phân phối và .s2mbin. |
| ONNX Runtime | [MIT](https://github.com/microsoft/onnxruntime) | Loại sáu tệp ví dụ datasets khỏi gói model. |

Thông báo thư viện bắt buộc trên màn hình pháp lý khi dùng ngoại lệ

> Uses homr (https://github.com/liebharc/homr), licensed under AGPL-3.0

Ghi công trọng số cho homr contributors, liên kết [dự án](https://github.com/liebharc/homr) và [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/legalcode.en). Giữ tệp mở và tách biệt. Không sao chép mã HOMR sang Rust độc quyền. Với [Apache-2.0 §4](https://www.apache.org/licenses/LICENSE-2.0), kèm giấy phép, bảo toàn ghi công và NOTICE áp dụng, đánh dấu tệp sửa. Mã hóa không được thay nghĩa vụ này.

Đánh giá [nguồn dữ liệu HOMR](https://github.com/liebharc/homr/blob/main/LICENSE_FAQ.md) trước phát hành, nhất là GrandStaff và PDMX. Nếu yêu cầu không có copyleft, cần giữ kín trọng số phái sinh hoặc thiếu bằng chứng dữ liệu, chuyển sang thử [SMT MIT](https://github.com/antoniorv6/SMT). Xác minh độc lập checkpoint, ví dụ [PRAIG MIT](https://huggingface.co/PRAIG/smt-fp-polish-scores), dữ liệu và dependency. Giữ thông báo MIT, kiểm tra chuyển đổi sang MusicXML, RAM, tốc độ và parity ba bản nhạc trước khi thay thế.

## Hợp đồng s2m-symnet v1

- [64 ID](../shared/data/symnet_labels.json) cố định theo thứ tự. 0–4 mẫu âm, 5–9 pedal, 10–25 hoa mỹ và khớp âm, 26–37 cường độ, 38–54 khóa, dấu hóa, lặng, chấm, 55–63 liên và điều hướng. Mẫu âm có mapping null và không có glyph. Các mapping dương là gợi ý ngữ nghĩa MusicXML 4.0, không phải chỉ thị sửa XML.
- [Tên và mã SMuFL](https://github.com/w3c-cg/smufl/blob/gh-pages/metadata/glyphnames.json) dùng chung cho năm profile font. Các glyph cùng ID là biến thể. Kiểm tra cmap và quyền dùng từng font trước khi sinh mẫu. Dùng Bravura, Leland, Petaluma, [Finale Maestro SMuFL](https://www.smufl.org/fonts/). Với [Gonville](https://www.chiark.greenend.org.uk/~sgtatham/gonville/) cần xác minh bảng mã hoặc adapter. Bỏ mẫu thiếu glyph, không dùng ký tự thay thế.
- Một batch/trang, N là số ROI dương về kích thước, N=0 bỏ qua. Lấy cả ngữ cảnh vị trí theo khuông để phân biệt lặng tròn/trắng, chấm dôi/staccato và dấu hóa đầu dòng. Giữ trọn mũi tên và nửa pedal. Đổi xám 8 bit đen 0, trắng 255. Nhân w,h với min(64/w,64/h), làm tròn half-up, tối thiểu 1 px, bicubic, căn giữa, pixel dư bên phải/dưới, đệm trắng. Chia 255 thành float32 NCHW image [N,1,64,64].
- Biến thể geometry float32 [N,2] dùng ln(w/h) và h/staffspace trước resize, staffspace > 0 cùng đơn vị pixel. Manifest đặt null khi graph không dùng đầu này. Đầu ra logits float32 [N,64] chưa softmax, cột theo id. cv_first yêu cầu CV xác thực, candidate cần bước gắn ngữ cảnh, reject bỏ ROI. Thử bỏ geometry khi có dữ liệu M2, đo nhầm lẫn và Macro-F1 theo font.
- [Schema](../shared/data/manifest.schema.json) kiểm tra [manifest](../models/manifest.json). planned có sha256 null, ready cần SHA-256 byte ONNX. Metadata ONNX labels_sha256 phải khớp manifest và bảng nhãn. Hash toàn bộ JSON UTF-8, khóa object sắp tăng, giữ thứ tự mảng, không khoảng trắng, không escape Unicode. So khớp trước load. Chưa tạo hay nạp model SymNet ở M0.

## Tái lập

Chạy ở thư mục gốc với hai venv và model cục bộ. Lệnh đầu chỉ cần khi thiếu gói kiểm toán. Lệnh cuối dùng dữ liệu đã đo khi cần cập nhật bảng, không thay thế phép đo mới.

```powershell
.venv/Scripts/python.exe -m pip install --no-deps --target tmp_out/m0/deps -r scripts/requirements-m0.txt
.venv/Scripts/python.exe scripts/audit_omr_onnx.py
.venv/Scripts/python.exe -m pytest -q tests/test_m0_symnet_taxonomy.py
.venv/Scripts/python.exe scripts/audit_omr_onnx.py --reuse-profile
```

[JSON chi tiết cục bộ](../tmp_out/m0/onnx_audit.json) · [Mã audit](../scripts/audit_omr_onnx.py)

