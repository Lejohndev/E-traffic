# e-Traffic AI — Hệ thống Giám sát Giao thông Thông minh (Core + Backend + Frontend)

Hệ thống giám sát giao thông thông minh ứng dụng Computer Vision & Deep Learning theo kiến trúc **Event-Driven**: phát hiện & theo dõi phương tiện (YOLOv11 + ByteTrack), kiểm soát lưu lượng & xác định mật độ đa vùng ROI, phát hiện vượt đèn đỏ & nhận diện biển số (PaddleOCR), phát hiện tai nạn (RF-DETR + Kinematic Filter) và điều phối cảnh báo khẩn cấp SOS (Telegram CSGT + Twilio Voice TTS 115).

Tối ưu chuyên sâu cho 2 nguồn đầu vào chính: **Video cục bộ** (tự động lưu/nhận diện lại ROI theo Video ID, phát lặp Loop, tạm dừng/tiếp tục) và **YouTube / YouTube Live** (trích xuất luồng 720p qua `yt-dlp`).

---

## 📁 Cấu trúc Dự Án Chuẩn

```text
Core/
├── .env.example                     # Mẫu cấu hình biến môi trường (DB, Redis/Celery, Twilio, Telegram)
├── requirements.txt                 # Thư viện Python (AI Core + FastAPI + SQLAlchemy + openpyxl + yt-dlp)
├── readme.md                        # Tài liệu cấu trúc tổng thể dự án
├── run.md                           # Hướng dẫn cài đặt & lệnh chạy chi tiết (CLI, Backend, Frontend, Excel)
│
├── data/
│   ├── etraffic.db                  # Cơ sở dữ liệu SQLite (SQLAlchemy ORM — 5 bảng chính)
│   ├── roi_config.json              # Cấu hình vùng ROI đồng bộ mới nhất
│   ├── draw_roi_id/                 # Lưu cấu hình ROI & Vạch dừng riêng theo từng Video ROI ID
│   │   └── roi_index.json           # Bảng chỉ mục tự động ánh xạ Video -> ROI đã vẽ
│   ├── exports/
│   │   └── etraffic_report.xlsx     # Báo cáo Excel 6 sheet xuất từ SQLAlchemy
│   ├── lincense_data/
│   │   ├── red_light_violations.csv # Lịch sử vi phạm vượt đèn đỏ (tự động đồng bộ vào SQLite)
│   │   └── violations/              # Ảnh bằng chứng (toàn cảnh vượt vạch đỏ + ảnh crop biển số)
│   ├── accident_evidence/           # Ảnh chụp hiện trường khi phát hiện tai nạn
│   └── raw_videos/
│       └── uploads/                 # Video người dùng kéo-thả/tải lên từ Web (giữ nguyên tên gốc)
│
├── models/
│   ├── weights/
│   │   ├── yolo_vehicle.pt          # Trọng số YOLO nhận diện phương tiện
│   │   ├── Accident.pt              # Trọng số RF-DETR/YOLO phát hiện tai nạn
│   │   └── license_plate_detector.pt# Trọng số phát hiện khung biển số
│   └── tracker/
│       └── bytetrack.yaml           # Cấu hình siêu tham số ByteTrack
│
├── core/                            # Tầng AI Computer Vision (có thể chạy độc lập từng module)
│   ├── detection/                   # Base Stream chạy liên tục trên mọi frame
│   │   ├── vehicle_detect.py        # YOLO phát hiện xe & tích hợp ByteTrack gán ID
│   │   ├── tracker.py               # Quản lý quỹ đạo, vận tốc, luật động học Heuristics
│   │   └── state.py                 # Hợp đồng dữ liệu TrackedVehicle & SystemEvent
│   │
│   ├── analytics/
│   │   └── flow_counter.py          # Multi-Zone Polygon ROI, Tripwire, đếm xe & xác định mật độ
│   │
│   └── event_handlers/              # Module kích hoạt theo sự kiện (Trigger-based)
│       ├── accident_check/
│       │   └── accident_check.py    # Thẩm định tai nạn (RF-DETR + Kinematic & Spatial-Temporal Filter)
│       └── license_plate_detector/
│           ├── red_light_violation.py # Nhận diện đèn Đỏ/Vàng/Xanh, Vạch dừng, Rẽ phải & PaddleOCR
│           ├── ocr_license.py       # Pipeline đọc biển số theo luồng
│           ├── main.py              # Trích xuất dữ liệu biển số ra CSV
│           ├── add_missing_data.py  # Nội suy tuyến tính tọa độ xe & biển số
│           ├── visualize.py         # Vẽ khung xe & pop-up phóng to biển số lên video
│           ├── process_image.py     # Nhận diện biển số trên ảnh tĩnh
│           └── util.py              # Thuật toán Đường Xích Đạo (Midline Split) & chuẩn hóa biển số VN
│
├── backend/                         # Tầng Backend FastAPI + SQLAlchemy + Celery/BackgroundTasks
│   ├── main_api.py                  # FastAPI App chính (CORS, StaticFiles, WebSocket /ws/telemetry, /api/export/excel)
│   ├── settings.py                  # Đọc cấu hình từ .env (Pydantic Settings)
│   ├── database.py                  # Kết nối SQLite & SessionLocal (SQLAlchemy)
│   ├── models.py                    # 5 bảng ORM: Camera, Violation, AccidentIncident, TrafficMetric, DispatchLog
│   ├── schemas.py                   # Pydantic v2 Request/Response schemas
│   ├── celery_worker.py             # Celery + Redis Worker (tự động fallback sang BackgroundTasks khi chưa bật Redis)
│   ├── services/
│   │   ├── stream_manager.py        # Điều phối chạy độc lập 4 pipeline AI, MJPEG stream, Pause/Resume/Loop
│   │   ├── csv_sync.py              # Đồng bộ tự động CSV vi phạm & ảnh bằng chứng từ Core vào SQLite
│   │   ├── excel_export.py          # Xuất toàn bộ 5 bảng SQLAlchemy ra file Excel 6 sheet (.xlsx)
│   │   ├── twilio_sos.py            # Gọi tự động 115 (Twilio Voice TTS tiếng Việt, có chế độ Mock/Demo)
│   │   └── telegram_notify.py       # Gửi cảnh báo & ảnh hiện trường tới Telegram CSGT (có chế độ Mock/Demo)
│   └── routers/
│       ├── cameras.py               # Quản lý nguồn Video/YouTube, Upload kéo-thả, Draw ROI & Stop Line API
│       ├── stream.py                # MJPEG /api/stream/video, Start/Pause/Resume/Stop theo từng phân hệ
│       ├── overview.py              # API 4 KPI Cards & Live Event Feed (Frame 1)
│       ├── traffic.py               # API Occupancy Gauge, biểu đồ 15p, chỉnh ngưỡng mật độ & phân luồng (Frame 2)
│       ├── violations.py            # API lọc/tìm biển số, duyệt vi phạm, Sync CSV & xuất CSV (Frame 3)
│       └── emergency.py             # API SOS Modal, đếm ngược 15s, Gọi 115, Hủy báo động & Dispatch Log (Frame 4)
│
├── frontend/                        # Tầng Giao diện Web (React + Vite + TypeScript + Tailwind — Phong cách Ultralytics)
│   ├── package.json                 # Dependencies (React 19, Vite 6, Tailwind v4, Lucide Icons)
│   ├── vite.config.ts               # Proxy /api, /static, /ws sang Backend FastAPI (:8000)
│   └── src/
│       ├── App.tsx                  # Điều hướng 5 màn hình & tự động ngắt luồng cũ khi chuyển tab
│       ├── api/client.ts            # Typed REST API client kết nối FastAPI
│       ├── hooks/useTelemetry.ts    # WebSocket hook (/ws/telemetry) tự động kết nối lại
│       ├── components/
│       │   ├── Sidebar.tsx          # Left Sidebar cố định (Video cục bộ / YouTube Live, 4 tab, Overlay toggles)
│       │   ├── SourceModal.tsx      # Modal kéo-thả Video / dán link YouTube (2 lựa chọn: Vẽ Draw ROI | Chạy AI luôn)
│       │   ├── DrawRoiModal.tsx     # Công cụ vẽ Đa giác ROI (Multi-Zone) & Vạch dừng đèn đỏ trực tiếp trên Web
│       │   └── VideoFeed.tsx        # Trình phát MJPEG Live kèm nút Chạy/Tạm dừng/Dừng & tiến độ video (%)
│       └── pages/
│           ├── HomePage.tsx         # Frame 0 — Trang chủ khởi động phong cách Ultralytics
│           ├── OverviewPage.tsx     # Frame 1 — Tổng quan (4 KPI Cards + Base Stream 7:3 + Live Event Feed)
│           ├── TrafficFlowPage.tsx  # Frame 2 — Lưu lượng, Occupancy Gauge, chỉnh ngưỡng mật độ & biểu đồ 15p
│           ├── ViolationsPage.tsx   # Frame 3 — Vượt đèn đỏ, Evidence Card 2 ảnh & bảng lịch sử vi phạm
│           └── AccidentSOSPage.tsx  # Frame 4 — Tai nạn, Modal SOS đếm ngược 15s & Nhật ký phản hồi tự động
│
├── utils/
│   ├── video_stream.py              # Đọc luồng đa nguồn (Local Video, YouTube Live yt-dlp, RTSP, Webcam)
│   ├── roi_selector.py              # Vẽ & quản lý vùng ROI theo Video ROI ID (CLI & dùng chung với Backend)
│   ├── visualizer.py                # Vẽ Bounding Box, quỹ đạo, Dashboard HUD
│   └── config.py                    # Cấu hình đường dẫn model, ngưỡng mặc định, bảng màu
│
└── skill/
    └── Instructions.md              # Tài liệu kiến trúc tổng thể & nguyên tắc Event-Driven
```

---

## 🔗 Tài liệu liên quan

- **Kiến trúc tổng thể & Nguyên tắc Event-Driven:** [skill/Instructions.md](skill/Instructions.md)
- **Hướng dẫn cài đặt & Lệnh chạy đầy đủ (CLI + Backend + Frontend + Excel):** [run.md](run.md)
