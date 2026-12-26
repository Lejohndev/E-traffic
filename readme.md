<div align="center">

# e-Traffic AI — Hệ thống Giám sát Giao thông Thông minh

**Nền tảng Thị giác Máy tính thời gian thực ứng dụng Deep Learning cho bài toán phân tích lưu lượng, phát hiện vi phạm vượt đèn đỏ, nhận dạng biển số Việt Nam và cảnh báo tai nạn giao thông tự động.**

[![Python](https://img.shields.io/badge/Python-3.11-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.136-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/React-19%20%2B%20TypeScript-61DAFB?style=flat-square&logo=react&logoColor=black)](https://react.dev/)
[![Electron](https://img.shields.io/badge/Electron-Desktop%20App-47848F?style=flat-square&logo=electron&logoColor=white)](https://www.electronjs.org/)
[![YOLO](https://img.shields.io/badge/YOLO26m%20%2F%20YOLOv8n-Ultralytics-111116?style=flat-square)](https://docs.ultralytics.com/)
[![RF-DETR](https://img.shields.io/badge/RF--DETR-DINOv2%20Transformer-6366F1?style=flat-square)](https://github.com/roboflow/rf-detr)
[![PaddleOCR](https://img.shields.io/badge/PaddleOCR-LPR%20Vietnam-2932E1?style=flat-square)](https://github.com/PaddlePaddle/PaddleOCR)
[![Telegram](https://img.shields.io/badge/Telegram-3%20Independent%20Bots-26A5E4?style=flat-square&logo=telegram&logoColor=white)](https://core.telegram.org/bots)

</div>

---

## Giới thiệu sản phẩm

**e-Traffic AI** là hệ thống giám sát và điều phối giao thông thông minh (ITS) được thiết kế chuyên biệt cho đặc thù giao thông đô thị hỗn hợp tại Việt Nam (mật độ xe máy cao, che khuất lớn, biển số 1 dòng và 2 dòng). Thay vì vận hành các mô hình AI nặng một cách độc lập gây nghẽn tài nguyên, hệ thống áp dụng **kiến trúc hướng sự kiện phân tầng (Event-Driven / Cascaded Pipeline)**:

- **Tầng xử lý nền (Base Stream):** Nhận diện và theo dõi phương tiện liên tục theo thời gian thực bằng **YOLO26m + ByteTrack** với bộ lọc hậu xử lý chống nhầm lẫn xe hai bánh.
- **Tầng kích hoạt theo sự kiện (Trigger-based Layer):** Các tác vụ chuyên sâu như cắt vùng biển số (**YOLOv8n**), đọc ký tự (**PaddleOCR + hậu kiểm hình học**) và xác nhận va chạm (**RF-DETR + Heuristics**) chỉ hoạt động đúng ngữ cảnh, giúp giữ tốc độ khung hình mượt mà trên GPU tầm trung.
- **Tầng điều phối bất đồng bộ & Đa nền tảng (Web + Desktop App):** Backend **FastAPI + WebSocket + SQLite + Celery/Redis** kết nối trực tiếp với giao diện **React + Tailwind CSS** (hỗ trợ chế độ Sáng/Tối), triển khai linh hoạt dưới cả **Web Dashboard** lẫn **ứng dụng Desktop độc lập bằng Electron** (tích hợp Splash Screen, đóng gói Windows `.exe` / Portable) cùng **3 Telegram Bot độc lập** cho từng loại cảnh báo, hỗ trợ nguồn **Video cục bộ** lẫn luồng **URL/RTSP**.

---

## Minh họa hệ thống

<div align="center">
  <img src="demo/demo_preview.gif" alt="e-Traffic AI Demo Preview" width="100%" />
  <br />
  <sub>
    <i>Minh họa trực tiếp 4 phân hệ vận hành trên e-Traffic AI Dashboard: Tổng quan hội tụ, Phân tích lưu lượng PCU theo làn, Bắt lỗi vượt đèn đỏ &amp; PaddleOCR, và Phát hiện tai nạn RF-DETR.</i>
    <br />
    ▶ <a href="demo/demo_full.mp4"><b>Xem / Tải video minh họa đầy đủ không cắt (09:30 · HD 720p — demo_full.mp4)</b></a>
  </sub>
</div>

---

## Các phân hệ chức năng cốt lõi

| Phân hệ                         | Mô hình / Thuật toán            | Chức năng chính                                                                                                                                                                                                                                                             |
| :------------------------------ | :------------------------------ | :-------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **01. Tổng quan Thông báo**     | WebSocket + REST Sync           | Hội tụ toàn bộ thông báo từ 3 phân hệ (Ùn tắc, Vượt đèn đỏ, Tai nạn) theo dạng 3 luồng hoặc dòng thời gian, duyệt nhanh vi phạm, lọc tìm kiếm theo biển số/tuyến đường.                                                                                                     |
| **02. Phân tích lưu lượng xe**  | `YOLO26m` + `ByteTrack` + PCU   | Vẽ đa giác **ROI đa làn** trực tiếp trên giao diện; quy đổi trọng số **PCU** theo đặc thù Việt Nam trên cửa sổ trượt **1 phút**; giữ xác thực loại xe (`≥ 1.0s`), chống dao động ngưỡng (_Hysteresis & Hold Debounce_) và tự động gửi ảnh cảnh báo phân luồng qua Telegram. |
| **03. Vi phạm & Biển số (LPR)** | `YOLOv8n` + `PaddleOCR` + RegEx | Vẽ vạch dừng đèn đỏ (_Stop Line_) & vùng cho phép rẽ phải; tự động đọc biển số 1 dòng / 2 dòng Việt Nam, khử nhầm lẫn ký tự `0`/`8` bằng phân tích hình học, bầu chọn đa khung hình theo độ sắc nét ảnh và xuất báo cáo Excel/CSV kèm ảnh bằng chứng.                       |
| **04. Phát hiện Tai nạn**       | `RF-DETR (DINOv2)` + Heuristics | Phát hiện va chạm toàn cảnh không cần NMS (_NMS-free_), tối ưu **CUDA FP16 + Tensor Cache**; xác thực đa khung hình chống báo động giả và tự động chọn **khung hình đỉnh (_Peak Confidence Frame_)** gửi kèm địa chỉ tuyến đường tới Telegram.                              |

---

## Hiệu năng & Kết quả mô hình AI

- **Mô hình phát hiện vùng biển số (`YOLOv8n`):** Đạt **Precision 98,55%**, **Recall 96,43%**, **mAP@0.5 = 99,09%** và **mAP@0.5:0.95 = 73,63%** trên tập kiểm định biển số Việt Nam.
- **Mô hình phát hiện tai nạn (`RF-DETR`):** Tinh chỉnh với backbone Vision Transformer DINOv2 (EMA + Early Stopping), đạt đỉnh **mAP@0.50 ≈ 0,88**. Sau khi tối ưu **FP16 + Cache Position Embeddings/Proposals**, tốc độ suy luận trên NVIDIA RTX 4060 tăng từ **44,7 FPS → 53,3 FPS (+19,2%)**.
- **Hệ thống cảnh báo 3 Telegram Bot độc lập:** Tách biệt hoàn toàn luồng thông báo **Lưu lượng**, **Vượt đèn đỏ** và **Tai nạn**, cấu hình trực tiếp ngay trên Dashboard.

---

## Kiến trúc thư mục chính

```text
Core/
├── backend/                # FastAPI, WebSocket, SQLite ORM, Celery Worker, 3 Telegram Bots, Excel/CSV Export
├── core/
│   ├── detection/          # VehicleDetector (YOLO26m) & VehicleTracker (ByteTrack)
│   ├── analytics/          # FlowCounter (PCU đa làn, cửa sổ 60s, Hysteresis)
│   └── event_handlers/
│       ├── license_plate_detector/   # Bắt lỗi vượt đèn đỏ, YOLOv8n biển số, PaddleOCR + lọc 0/8
│       └── accident_check/           # RF-DETR FP16 + Heuristics + Peak-Frame capture
├── frontend/
│   ├── src/                # React 19 + TypeScript + Tailwind CSS (Home, Overview, Flow, Violations, Accident)
│   └── electron/           # Ứng dụng Desktop Electron (main.cjs, preload.cjs, splash screen, đóng gói Windows)
├── models/tracker/         # Cấu hình ByteTrack (bytetrack.yaml)
├── utils/                  # Đa nguồn video (Local Video / URL / RTSP), lưu/nạp ROI theo Video ID
└── demo/                   # Minh họa vận hành hệ thống (GIF & Video đầy đủ 09:30)
```

---

## Cài đặt & Tài liệu chi tiết

- **Kiến trúc tổng thể & Nguyên tắc Event-Driven:** [skill/Instructions.md](skill/Instructions.md)
- **Hướng dẫn cài đặt môi trường & Lệnh chạy đầy đủ (Backend + Frontend + Electron Desktop App):** [run.md](run.md)

### Chạy / Đóng gói ứng dụng Desktop (Electron)

```bash
cd frontend
npm run electron:dev             # Chạy ứng dụng Desktop Electron
npm run electron:build           # Đóng gói bản cài đặt Windows (release/)
npm run electron:build:portable  # Đóng gói bản Portable (.exe chạy ngay)
```
