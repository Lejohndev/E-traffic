"""
Package nhận diện biển số xe (License Plate Detector & OCR).
Thuộc thư mục: core/event_handlers/license_plate_detector/

Bao gồm đầy đủ các thành phần:
- util.py             : Khởi tạo PaddleOCR, thuật toán Đường Xích Đạo (Midline Split), chuẩn hóa biển số VN, ghi CSV.
- main.py             : Phát hiện phương tiện + theo dõi bằng ByteTrack + phát hiện & đọc biển số ra file CSV.
- add_missing_data.py : Nội suy tuyến tính (Linear Interpolation) tọa độ xe và biển số cho các frame bị khuất.
- visualize.py        : Trực quan hóa khung xe nét đứt, khung biển số và Pop-up phóng to biển số + văn bản.
- process_image.py    : Nhận diện phương tiện và đọc biển số trên ảnh tĩnh.
- ocr_license.py      : Module tích hợp Event-Driven (LicensePlateOCR) và CLI chạy trọn gói pipeline.
"""

from .util import (
    get_car,
    read_license_plate,
    format_license,
    license_complies_format,
    write_csv,
)
from .add_missing_data import interpolate_bounding_boxes, run_interpolation
from .ocr_license import LicensePlateOCR, run_license_plate_pipeline, stream_license_plate
from .red_light_violation import TrafficLightDetector, stream_red_light_violation

__all__ = [
    "LicensePlateOCR",
    "run_license_plate_pipeline",
    "stream_license_plate",
    "TrafficLightDetector",
    "stream_red_light_violation",
    "get_car",
    "read_license_plate",
    "format_license",
    "license_complies_format",
    "write_csv",
    "interpolate_bounding_boxes",
    "run_interpolation",
]
