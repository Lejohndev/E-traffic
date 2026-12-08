## 🚀 Hướng Dẫn Chạy Trực Tiếp Các Module Trong Project

Mỗi module trong `core/` đã được thiết kế hoàn chỉnh, độc lập và có thể chạy trực tiếp:

### 1. Chạy phát hiện phương tiện (`core/detection/vehicle_detect.py`)

Phát hiện các loại phương tiện (ô tô, xe máy, xe tải, xe buýt, xe đạp) với vùng lưới ROI:

```bash
# 1. Chạy với vùng lưới tự vẽ (Mở cửa sổ click chuột để chọn các đỉnh lưới trước khi chạy):
python core/detection/vehicle_detect.py --draw-roi

# 2. Hoặc chạy công cụ vẽ độc lập lưu trước cấu hình vào data/roi_config.json:
python utils/roi_selector.py --video "../Video mẫu/highway.mp4"

# 3. Chạy bình thường (Hệ thống sẽ TỰ ĐỘNG nạp vùng lưới bạn đã vẽ từ data/roi_config.json):
python core/detection/vehicle_detect.py

# 4. Tùy biến video nguồn hoặc tắt vùng lưới (quét toàn bộ khung hình):
python core/detection/vehicle_detect.py --video "đường/dẫn/video.mp4" --conf 0.35
python core/detection/vehicle_detect.py --no-grid
```

### 2. Chạy theo dõi và vẽ quỹ đạo chuyển động (`core/detection/tracker.py`)

Gán Track ID ổn định qua ByteTrack, tính hướng di chuyển và vận tốc:

```bash
python core/detection/tracker.py
# Chạy hiển thị cửa sổ trực quan:
python core/detection/tracker.py --show
```

### 3. Chạy phân tích lưu lượng theo từng đoạn đường (`core/analytics/flow_counter.py`)

Kiểm soát lưu lượng giao thông theo từng đoạn đường (Zone) riêng biệt và vạch đếm:

```bash
# 1. Chạy với tính năng tự vẽ 2 hoặc nhiều đoạn đường trực tiếp bằng chuột:
python core/analytics/flow_counter.py --draw-roi

# 2. Hoặc mở riêng công cụ vẽ đa vùng (Multi-Zone Selector) để vẽ trước:
# (Chấm điểm cho Đoạn 1 -> Nhấn phím 'N' -> Chấm điểm cho Đoạn 2 -> Nhấn 'Enter' để lưu)
python utils/roi_selector.py --video "../Video mẫu/highway.mp4"

# 3. Chạy kiểm soát lưu lượng bình thường (Tự động nạp các đoạn đường từ data/roi_config.json):
python core/analytics/flow_counter.py

# 4. Tùy biến video nguồn (ví dụ video 4K):
python core/analytics/flow_counter.py --video "../Video mẫu/14728334_3840_2160_60fps.mp4"
```

Video kết quả đếm xe và lưu lượng từng đoạn đường được lưu tự động tại: `data/test_flow_output.mp4`.

### 4. Chạy phát hiện tai nạn trên các khung xác định (`core/event_handlers/accident_check/accident_check.py`)

Sử dụng model `models/weights/Accident.pt` trên các khung vùng xác định (ROI), hiển thị cảnh báo trực quan trên khung hình (đã ẩn độ tin cậy `%`):

```bash
# 1. Chạy với tính năng tự vẽ các khung vùng xác định trên mặt đường bằng chuột:
python core/event_handlers/accident_check/accident_check.py --draw-roi

# 2. Chạy bình thường (Tự động nạp các khung từ data/roi_config.json):
python core/event_handlers/accident_check/accident_check.py

# 3. Tùy biến video nguồn và hiển thị trực tiếp:
python core/event_handlers/accident_check/accident_check.py --video "../Video mẫu/Video Tai nạn/Video tai nạn.mp4" --show
```

Video kết quả phát hiện tai nạn được lưu tự động tại: `data/test_accident_output.mp4`.

### 5. Chạy nhận diện biển số xe (`core/event_handlers/license_plate_detector/`)

Sử dụng kết hợp `models/weights/yolo_vehicle.pt` (theo dõi phương tiện qua **ByteTrack**), `models/weights/license_plate_detector.pt` và **PaddleOCR** (thuật toán Đường Xích Đạo + nội suy khung hình):

```bash
# 1. Chạy trọn gói cả 3 bước (Phát hiện ByteTrack & PaddleOCR -> Nội suy add_missing_data -> Xuất video visualize):
python core/event_handlers/license_plate_detector/ocr_license.py

# 2. Tùy chọn video nguồn hoặc giới hạn số frame kiểm thử nhanh:
python core/event_handlers/license_plate_detector/ocr_license.py --video "../Video mẫu/Video nhận diện biển số/3f556cf07511456f983be65d9b3bdafc.mp4" --show

# 3. Hoặc chạy rời từng file thành phần giống cấu trúc chuẩn:
python core/event_handlers/license_plate_detector/main.py "../Video mẫu/Video nhận diện biển số/3f556cf07511456f983be65d9b3bdafc.mp4" "data/lincense_data/license_plate_raw.csv"
python core/event_handlers/license_plate_detector/add_missing_data.py "data/lincense_data/license_plate_raw.csv" "data/lincense_data/license_plate_interpolated.csv"
python core/event_handlers/license_plate_detector/visualize.py "../Video mẫu/Video nhận diện biển số/3f556cf07511456f983be65d9b3bdafc.mp4" "data/lincense_data/license_plate_interpolated.csv" "data/test_license_plate_output.mp4"

# 4. Nhận diện biển số trên ảnh tĩnh:
python core/event_handlers/license_plate_detector/process_image.py "đường/dẫn/anh.jpg" "data/lincense_data/image_lp.csv" "data/image_lp_out.jpg"
```

Video kết quả nhận diện biển số được lưu tự động tại: `data/test_license_plate_output.mp4`, kèm file dữ liệu CSV thống kê lưu tại `data/lincense_data/`.

### 6. Chạy nhận luồng Stream đa nguồn (Webcam / RTSP / HTTP / HLS / Video File)

Cả 3 module (`flow_counter`, `accident_check`, `license_plate_detector`) đều hỗ trợ tham số `--source` (hoặc `--video`) để lấy luồng từ nhiều nguồn khác nhau:
- **Webcam:** `--source 0` hoặc `--source webcam:0`
- **Camera IP (RTSP):** `--source "rtsp://user:pass@192.168.1.10:554/stream1"`
- **HTTP / MJPEG / HLS (.m3u8):** `--source "http://example.com/live/stream.m3u8"`
- **Video cục bộ:** `--source "../Video mẫu/video giao thông/highway.mp4"`

```bash
# 1. Stream kiểm soát lưu lượng & mật độ (thêm --no-save khi chạy live camera):
python core/analytics/flow_counter.py --source 0 --no-save --show
python core/analytics/flow_counter.py --source "rtsp://user:pass@ip:554/stream" --medium-thresh 5 --heavy-thresh 10 --no-save --show

# 2. Stream phát hiện tai nạn giao thông:
python core/event_handlers/accident_check/accident_check.py --source 0 --no-save --show
python core/event_handlers/accident_check/accident_check.py --source "rtsp://user:pass@ip:554/stream" --no-save --show

# 3. Stream nhận diện biển số thời gian thực (tự động bật chế độ live khi nguồn là Webcam/RTSP/HTTP):
python core/event_handlers/license_plate_detector/ocr_license.py --source 0 --no-save --show
python core/event_handlers/license_plate_detector/ocr_license.py --source "rtsp://user:pass@ip:554/stream" --no-save --show

# 4. Phát hiện vượt đèn đỏ (Đèn Xanh/Vàng/Đỏ) & Nhận diện biển số xe vi phạm:
# - Vẽ vạch dừng (click 2 điểm) + tùy chọn vẽ Vùng được phép rẽ phải khi đèn đỏ (nhấn R) cho MỌI video:
python core/event_handlers/license_plate_detector/red_light_violation.py --source "../Video mẫu/Video nhận diện biển số/2.mp4" --draw-line --show
# - Bật chế độ cho phép rẽ phải khi đèn đỏ (tự động loại bỏ xe rẽ phải khỏi danh sách vi phạm):
python core/event_handlers/license_plate_detector/red_light_violation.py --source "../Video mẫu/Video nhận diện biển số/2.mp4" --draw-line --allow-right-turn --show
# - Vẽ lại vạch dừng mới cho video đã lưu:
python core/event_handlers/license_plate_detector/red_light_violation.py --source "../Video mẫu/Video nhận diện biển số/2.mp4" --redraw-line --allow-right-turn --show
```

Danh sách xe vượt đèn đỏ (CSV) và ảnh bằng chứng được lưu tự động tại: `data/lincense_data/red_light_violations.csv` và `data/lincense_data/violations/`.

---

## 🌐 7. Cài Đặt & Chạy Hệ Thống Web Full-Stack (FastAPI Backend + React Frontend)

### Bước 1: Cài đặt thư viện Python (Backend + AI Core)

Chạy tại thư mục gốc `d:\ĐỒ ÁN TỐT NGHIỆP\Core`:

```powershell
python -m pip install -r requirements.txt
```

*(Tùy chọn)* Tạo file `.env` từ mẫu `.env.example` nếu muốn điền API key thật của **Twilio (gọi 115)** hoặc **Telegram Bot (nhóm CSGT)** — nếu bỏ trống, hệ thống tự động chạy chế độ **Mock/Demo** ghi log đầy đủ mà không tốn phí:

```powershell
Copy-Item .env.example .env
```

### Bước 2: Cài đặt thư viện Frontend (React + Vite)

```powershell
cd frontend
npm.cmd install
```

> **Lưu ý trên Windows PowerShell:** Nếu lệnh `npm` bị chặn ExecutionPolicy, hãy dùng `npm.cmd` như trên.

### Bước 3: Khởi chạy đồng thời Backend & Frontend (2 cửa sổ Terminal)

**Terminal 1 — FastAPI Backend** (tại `d:\ĐỒ ÁN TỐT NGHIỆP\Core`):
```powershell
python -m uvicorn backend.main_api:app --host 127.0.0.1 --port 8000 --reload
```
- Swagger API Docs: `http://127.0.0.1:8000/docs`
- Kiểm tra trạng thái hệ thống: `http://127.0.0.1:8000/api/health`
- Luồng Video MJPEG trực tiếp: `http://127.0.0.1:8000/api/stream/video`
- WebSocket Telemetry thời gian thực: `ws://127.0.0.1:8000/ws/telemetry`

**Terminal 2 — React Frontend** (tại `d:\ĐỒ ÁN TỐT NGHIỆP\Core\frontend`):
```powershell
npm.cmd run dev
```
- Mở trình duyệt tại: **`http://127.0.0.1:5173/`**

**Terminal 3 *(Tùy chọn)* — Celery Worker** (chỉ cần khi bạn đã cài và bật Redis Server; nếu không chạy, Backend tự động fallback sang FastAPI `BackgroundTasks`):
```powershell
celery -A backend.celery_worker.celery_app worker --loglevel=info --pool=solo
```

> **Xử lý lỗi `WinError 10013` trên Windows:** Nếu cổng `8000` đang bị chiếm hoặc Windows Hyper-V giữ cổng, hãy tắt các tiến trình `uvicorn` cũ đang chạy nền, hoặc đổi sang `--port 8001` và cập nhật `8000` → `8001` trong `frontend/vite.config.ts`.

### Quy trình sử dụng nhanh trên Giao diện Web
1. Tại **Left Sidebar**, chọn nhanh video trong mục **Video cục bộ** (những video từng vẽ ROI sẽ có dấu **`✓ [ROI]`**) hoặc bấm **`Tải Video / Dán link YT`** để kéo-thả video mới / dán link YouTube Live.
2. Sau khi kéo-thả video, chọn **1 trong 2 thao tác**:
   - **`Vẽ Draw ROI`**: Mở bảng vẽ đa giác ROI (Multi-Zone) hoặc Vạch dừng đèn đỏ (2 điểm) + Vùng rẽ phải trực tiếp trên khung hình gốc; lưu tự động theo **Video ROI ID** để lần sau tự nhận diện lại.
   - **`Chạy AI luôn`**: Bắt đầu chạy ngay phân hệ đang mở (tự động nạp ROI đã lưu nếu có).
3. Chuyển đổi giữa **4 phân hệ độc lập** (`Tổng quan`, `Lưu lượng & Ùn tắc`, `Vi phạm & Biển số`, `Tai nạn & SOS`) — mỗi khi chuyển tab, hệ thống tự động dừng phân hệ cũ để tối ưu GPU/CPU.

---

## 📊 8. Xuất Báo Cáo Excel & Xem Dữ Liệu SQLite (`data/etraffic.db`)

### Xuất toàn bộ 5 bảng dữ liệu ra file Excel (6 sheet định dạng sẵn)
- **Cách 1 — Chạy lệnh CLI** (lưu ra `data/exports/etraffic_report.xlsx`):
  ```powershell
  python backend/services/excel_export.py
  ```
- **Cách 2 — Tải trực tiếp từ trình duyệt** (khi Backend đang chạy):
  Mở `http://127.0.0.1:8000/api/export/excel`

### Kiểm tra nhanh số lượng bản ghi các bảng trong SQLite bằng Python
```powershell
python -c "from backend.database import SessionLocal; from backend.models import *; db=SessionLocal(); print({m.__tablename__: db.query(m).count() for m in [Camera, Violation, AccidentIncident, TrafficMetric, DispatchLog]}); db.close()"
```
