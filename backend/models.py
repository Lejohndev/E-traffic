"""
Định nghĩa các bảng ORM (SQLAlchemy) lưu trữ dữ liệu cho hệ thống e-Traffic AI:
- Camera: Danh sách nguồn RTSP / Webcam / Video kiểm thử + cấu hình tọa độ GPS
- Violation: Lịch sử vi phạm vượt đèn đỏ & bằng chứng biển số (đồng bộ từ CSV của Core)
- AccidentIncident: Sự cố tai nạn giao thông, phân cấp Mức 1/2/3 & trạng thái SOS
- TrafficMetric: Dữ liệu lưu lượng theo khung giờ (15 phút/lần) & mật độ
- DispatchLog: Nhật ký phản hồi tự động (Celery / Telegram CSGT / Twilio 115)
Thuộc thư mục: backend/models.py
"""

from datetime import datetime
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from backend.database import Base


class Camera(Base):
    __tablename__ = "cameras"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(64), unique=True, index=True, nullable=False)  # VD: cam_nga_tu_a
    name = Column(String(128), nullable=False)                          # VD: RTSP · Ngã tư A
    source = Column(String(512), nullable=False)                        # Đường dẫn RTSP / 0 / path mp4
    source_type = Column(String(32), default="rtsp")                    # rtsp | webcam | video | http
    location_name = Column(String(256), default="Ngã tư A — Trần Duy Hưng")
    gps_lat = Column(Float, default=21.0285)
    gps_lng = Column(Float, default=105.8542)
    is_active = Column(Boolean, default=True)
    fps = Column(Float, default=30.0)
    created_at = Column(DateTime, default=datetime.utcnow)


class Violation(Base):
    __tablename__ = "violations"

    id = Column(Integer, primary_key=True, index=True)
    external_key = Column(String(128), unique=True, index=True, nullable=True)  # Chống trùng khi sync CSV
    camera_code = Column(String(64), default="cam_nga_tu_a", index=True)
    violation_type = Column(String(64), default="RED_LIGHT")                    # RED_LIGHT
    track_id = Column(Integer, nullable=True)
    frame_nmr = Column(Integer, nullable=True)
    vehicle_type = Column(String(64), default="car")                            # car | motorcycle | bus | truck
    light_state = Column(String(16), default="RED")
    license_plate = Column(String(32), index=True, nullable=False)              # VD: 30A-123.45
    ocr_confidence = Column(Float, default=0.0)
    scene_image_path = Column(String(512), nullable=True)
    plate_image_path = Column(String(512), nullable=True)
    status = Column(String(32), default="pending", index=True)                  # pending | verified | exported | dismissed
    occurred_at = Column(DateTime, default=datetime.utcnow, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class AccidentIncident(Base):
    __tablename__ = "accident_incidents"

    id = Column(Integer, primary_key=True, index=True)
    camera_code = Column(String(64), default="cam_nga_tu_a", index=True)
    location_name = Column(String(256), default="Ngã tư A — Trần Duy Hưng")
    gps_lat = Column(Float, default=21.0285)
    gps_lng = Column(Float, default=105.8542)
    severity_level = Column(Integer, default=3)                                 # 1 | 2 | 3 (Mức 1/2/3)
    confidence = Column(Float, default=0.0)
    involved_track_ids = Column(String(128), default="")                        # VD: "104,219"
    snapshot_path = Column(String(512), nullable=True)
    clip_path = Column(String(512), nullable=True)
    status = Column(String(32), default="active", index=True)                   # active | dispatched | cancelled | resolved
    countdown_seconds = Column(Integer, default=15)
    detected_at = Column(DateTime, default=datetime.utcnow, index=True)
    resolved_at = Column(DateTime, nullable=True)

    dispatch_logs = relationship("DispatchLog", back_populates="incident", cascade="all, delete-orphan")


class TrafficMetric(Base):
    __tablename__ = "traffic_metrics"

    id = Column(Integer, primary_key=True, index=True)
    camera_code = Column(String(64), default="cam_nga_tu_a", index=True)
    zone_id = Column(String(64), default="zone_1")
    bucket_label = Column(String(16), index=True)                               # VD: "22:45" (khung 15 phút)
    total_vehicles = Column(Integer, default=0)
    motorcycles = Column(Integer, default=0)
    cars = Column(Integer, default=0)
    buses = Column(Integer, default=0)
    trucks = Column(Integer, default=0)
    occupancy_percent = Column(Float, default=0.0)                              # 0 - 100%
    avg_speed_kmh = Column(Float, default=0.0)
    density_level = Column(String(16), default="CLEAR")                         # CLEAR | MODERATE | HEAVY
    recorded_at = Column(DateTime, default=datetime.utcnow, index=True)


class DispatchLog(Base):
    __tablename__ = "dispatch_logs"

    id = Column(Integer, primary_key=True, index=True)
    incident_id = Column(Integer, ForeignKey("accident_incidents.id"), nullable=True, index=True)
    channel = Column(String(32), nullable=False)                                # TELEGRAM_CSGT | TWILIO_115 | REROUTE_ALERT | SYSTEM
    message = Column(Text, nullable=False)
    status = Column(String(32), default="success")                              # queued | connected | success | failed | mock_success
    mode = Column(String(16), default="mock")                                   # live | mock
    external_ref = Column(String(128), nullable=True)                           # Twilio Call SID / Telegram msg_id
    created_at = Column(DateTime, default=datetime.utcnow, index=True)

    incident = relationship("AccidentIncident", back_populates="dispatch_logs")
