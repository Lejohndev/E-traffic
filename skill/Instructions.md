## 📁 Cấu trúc Dự Án Chuẩn

```text
Core/
├── .env.example                     # Mẫu cấu hình biến môi trường (DB, Redis/Celery, Telegram 3 kênh)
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
│       ├── uploads/                 # Video người dùng kéo-thả/tải lên từ Web (giữ nguyên tên gốc)
│       └── flow_snapshots/          # Ảnh chụp hiện trường mật độ giao thông đông / ùn tắc
│
├── models/
│   ├── weights/
│   │   ├── yolo26l.pt               # Trọng số YOLO26L nhận diện phương tiện độ chính xác cao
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
│   ├── main_api.py                  # FastAPI App chính (CORS, StaticFiles, /ws/video, /ws/telemetry, serve frontend/dist, /api/export/excel)
│   ├── settings.py                  # Đọc cấu hình từ .env (Pydantic Settings, 3 kênh Telegram Bot)
│   ├── database.py                  # Kết nối SQLite & SessionLocal (SQLAlchemy)
│   ├── models.py                    # 5 bảng ORM: Camera, Violation, AccidentIncident, TrafficMetric, DispatchLog
│   ├── schemas.py                   # Pydantic v2 Request/Response schemas
│   ├── celery_worker.py             # Celery + Redis Worker (tự động fallback sang BackgroundTasks khi chưa bật Redis)
│   ├── services/
│   │   ├── stream_manager.py        # Điều phối chạy độc lập 4 pipeline AI, JPEG WebSocket stream, Pause/Resume/Loop
│   │   ├── csv_sync.py              # Đồng bộ tự động CSV vi phạm & ảnh bằng chứng từ Core vào SQLite
│   │   ├── excel_export.py          # Xuất toàn bộ 5 bảng SQLAlchemy ra file Excel 6 sheet (.xlsx)
│   │   ├── stringee_call.py         # Tích hợp gọi cảnh báo khẩn cấp (Stringee Voice API)
│   │   └── telegram_notify.py       # Gửi cảnh báo & ảnh hiện trường qua 3 kênh Telegram Bot (Lưu lượng / Vi phạm / Tai nạn)
│   └── routers/
│       ├── cameras.py               # Quản lý nguồn Video/YouTube, Upload kéo-thả, Draw ROI & Stop Line API
│       ├── stream.py                # Luồng video, Start/Pause/Resume/Stop theo từng phân hệ
│       ├── overview.py              # API 4 KPI Cards & Live Event Feed (Frame 1)
│       ├── traffic.py               # API Occupancy Gauge, biểu đồ 15p, chỉnh ngưỡng mật độ & phân luồng (Frame 2)
│       ├── violations.py            # API lọc/tìm biển số, duyệt vi phạm, Sync CSV & xuất CSV (Frame 3)
│       ├── emergency.py             # API SOS Modal, Hủy báo động & Dispatch Log kèm ảnh hiện trường (Frame 4)
│       └── notifications.py         # API cấu hình 3 Telegram Bot, tự động dò chat_id & gửi tin nhắn kiểm thử
│
├── frontend/                        # Tầng Giao diện Web & Desktop (React 19 + Vite + TypeScript + Tailwind + Electron)
│   ├── package.json                 # Dependencies & scripts build Web / Electron (`electron:dev`, `electron:build`)
│   ├── vite.config.ts               # Proxy /api, /static sang Backend FastAPI (:8000) khi dev
│   ├── public/
│   │   ├── homepage.mp4             # Video nền Trang chủ
│   │   └── logo.png                 # Logo ứng dụng Web & icon cửa sổ Electron
│   ├── electron/                    # Lớp vỏ Electron Desktop (tự khởi chạy FastAPI cục bộ & mở frontend/dist)
│   │   ├── main.cjs                 # Main process: tìm thư mục Core, chọn port trống, spawn/kill uvicorn, mở Splash & Main Window
│   │   ├── preload.cjs              # ContextBridge IPC an toàn (`contextIsolation: true`)
│   │   ├── splash.html              # Màn hình chờ khởi động Backend AI
│   │   └── backgroud.jpg            # Ảnh nền màn hình splash
│   ├── dist/                        # Bản build Frontend tĩnh (do `vite build` tạo ra, FastAPI serve trực tiếp)
│   ├── release/                     # Bản đóng gói Electron Desktop Windows (`win-unpacked/e-Traffic AI.exe`)
│   └── src/
│       ├── App.tsx                  # Điều hướng 5 màn hình, Dark/Light theme & tự động ngắt luồng cũ khi chuyển tab
│       ├── api/client.ts            # Typed REST API client kết nối FastAPI
│       ├── hooks/useTelemetry.ts    # WebSocket hook (/ws/telemetry) tự động kết nối lại
│       ├── components/
│       │   ├── Sidebar.tsx          # Left Sidebar cố định (Video cục bộ / YouTube Live, 4 tab, Overlay toggles)
│       │   ├── SourceModal.tsx      # Modal kéo-thả Video / dán link YouTube (2 lựa chọn: Vẽ Draw ROI | Chạy AI luôn)
│       │   ├── DrawRoiModal.tsx     # Công cụ vẽ Đa giác ROI (Multi-Zone) & Vạch dừng đèn đỏ trực tiếp trên Web
│       │   ├── TelegramModal.tsx    # Modal cấu hình 3 Telegram Bot & tự dò chat_id
│       │   ├── SettingsModal.tsx    # Modal cài đặt hệ thống
│       │   ├── ImagePreviewModal.tsx# Lightbox phóng to & tải ảnh bằng chứng vi phạm / hiện trường tai nạn
│       │   └── VideoFeed.tsx        # Trình phát Binary WebSocket (/ws/video) kèm Chạy/Tạm dừng/Dừng & tiến độ (%)
│       └── pages/
│           ├── HomePage.tsx         # Frame 0 — Trang chủ khởi động phong cách Ultralytics
│           ├── OverviewPage.tsx     # Frame 1 — Tổng quan (4 KPI Cards + Base Stream 7:3 + Live Event Feed)
│           ├── TrafficFlowPage.tsx  # Frame 2 — Lưu lượng, Occupancy Gauge, chỉnh ngưỡng mật độ & biểu đồ 15p
│           ├── ViolationsPage.tsx   # Frame 3 — Vượt đèn đỏ, Evidence Card 2 ảnh & nhấn bảng lịch sử xem ảnh bằng chứng
│           └── AccidentSOSPage.tsx  # Frame 4 — Tai nạn, Cảnh báo khẩn cấp & nhấn Nhật ký phản hồi xem ảnh hiện trường
│
├── utils/
│   ├── video_stream.py              # Đọc luồng đa nguồn (Local Video, YouTube Live yt-dlp, RTSP, Webcam)
│   ├── roi_selector.py              # Vẽ & quản lý vùng ROI theo Video ROI ID (CLI & dùng chung với Backend)
│   ├── visualizer.py                # Vẽ Bounding Box, quỹ đạo, Dashboard HUD
│   └── config.py                    # Cấu hình đường dẫn model, ngưỡng mặc định, bảng màu
│
└── skill/
    └── Instructions.md              # Tài liệu cấu trúc & kiến trúc tổng thể dự án
```
