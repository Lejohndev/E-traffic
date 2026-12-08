"""
Module định nghĩa cấu trúc dữ liệu trạng thái phương tiện và sự kiện (State & Events).
Thuộc thư mục: core/detection/state.py

Hợp đồng dữ liệu chuẩn hóa (Data Contract):
- TrackedVehicle: Lưu trữ thông tin phát hiện, ID theo dõi, quỹ đạo, hướng di chuyển và trạng thái biển số.
- SystemEvent: Sự kiện kích hoạt tầng ứng dụng (Xe mới xuất hiện, Xe vào ROI Grid, Cắt qua vạch tripwire).
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple
import time


class OCRStatus(str, Enum):
    """Trạng thái nhận diện biển số của xe."""
    PENDING = "PENDING"          # Chưa vào vùng đọc biển số
    TRIGGERED = "TRIGGERED"      # Đã gửi yêu cầu đọc biển số
    DONE = "DONE"                # Đã đọc xong (không đọc lại)
    FAILED = "FAILED"            # Đọc thất bại
    SKIPPED = "SKIPPED"          # Bỏ qua


class EventType(str, Enum):
    """Các loại sự kiện trong kiến trúc Event-Driven."""
    NEW_VEHICLE = "NEW_VEHICLE"                 # Phương tiện mới xuất hiện
    ENTER_ROI = "ENTER_ROI"                     # Xe đi vào vùng lưới nhận diện tối ưu
    LINE_CROSSED = "LINE_CROSSED"               # Xe cắt qua vạch đếm ảo
    ACCIDENT_SUSPECTED = "ACCIDENT_SUSPECTED"   # Nghi vấn va chạm/dừng đột ngột từ tầng Tracking (Trigger Accident Model)
    ACCIDENT_CONFIRMED = "ACCIDENT_CONFIRMED"   # Xác nhận tai nạn sau màng lọc thời gian & không gian ROI


@dataclass
class TrackedVehicle:
    """Đối tượng lưu trữ thông tin của một phương tiện đang được theo dõi."""
    track_id: int
    bbox: List[float]                       # [x1, y1, x2, y2]
    centroid: Tuple[float, float]           # (cx, cy)
    class_id: int
    class_name: str
    confidence: float
    
    # Quỹ đạo và vận động cơ bản
    trajectory: List[Tuple[float, float]] = field(default_factory=list)
    direction: str = "Unknown"
    direction_angle: float = 0.0
    speed_px: float = 0.0                   # Vận tốc tức thời (pixels/frame)

    # Thuộc tính không gian và thời gian
    is_in_roi: bool = False                 # Xe nằm trong vùng lưới ROI
    zone_id: Optional[str] = None           # ID của đoạn đường / Zone xe đang lưu thông
    first_seen_frame: int = 0
    last_seen_frame: int = 0
    hits: int = 1
    time_since_update: int = 0
    is_confirmed: bool = False             # Đã xác thực phương tiện sau thời gian kiểm tra (~1 giây)
    confirmed_class: Optional[str] = None   # Loại xe chính thức sau khi kiểm tra xong 1s
    class_votes: Dict[str, float] = field(default_factory=dict) # Tích lũy điểm bầu chọn class trong 1s
    confirm_time_s: float = 0.0            # Thời gian đã theo dõi để check (giây)
    distance_travelled: float = 0.0        # Tổng quãng đường di chuyển (pixels)

    # Trạng thái nhận diện biển số (Trigger OCR duy nhất 1 lần khi vào ROI)
    ocr_status: OCRStatus = OCRStatus.PENDING
    license_plate: Optional[str] = None
    plate_confidence: float = 0.0

    # Danh sách vạch đếm ảo đã cắt qua
    counted_tripwires: Set[str] = field(default_factory=set)

    def __getitem__(self, item: str) -> Any:
        """Cho phép truy cập dạng dictionary veh['bbox'] để tương thích ngược 100%."""
        if hasattr(self, item):
            val = getattr(self, item)
            if isinstance(val, Enum):
                return val.value
            return val
        raise KeyError(f"TrackedVehicle không có thuộc tính: '{item}'")

    def __contains__(self, item: str) -> bool:
        return hasattr(self, item)

    def get(self, item: str, default: Any = None) -> Any:
        """Hỗ trợ hàm .get() an toàn như Dictionary."""
        if hasattr(self, item):
            val = getattr(self, item)
            if isinstance(val, Enum):
                return val.value
            return val
        return default

    def to_dict(self) -> Dict[str, Any]:
        """Chuyển đổi sang dict tương thích ngược."""
        return {
            "track_id": self.track_id,
            "bbox": self.bbox,
            "centroid": self.centroid,
            "class_id": self.class_id,
            "class_name": self.class_name,
            "confidence": self.confidence,
            "trajectory": self.trajectory,
            "direction": self.direction,
            "direction_angle": self.direction_angle,
            "speed_px": self.speed_px,
            "is_in_roi": self.is_in_roi,
            "ocr_status": self.ocr_status.value if isinstance(self.ocr_status, OCRStatus) else str(self.ocr_status),
            "license_plate": self.license_plate,
        }


@dataclass
class SystemEvent:
    """Sự kiện được phát ra từ tầng Base Stream gửi tới các Event Handlers."""
    event_type: EventType
    vehicle: TrackedVehicle
    frame_idx: int
    timestamp: float = field(default_factory=time.time)
    data: Dict[str, Any] = field(default_factory=dict)
