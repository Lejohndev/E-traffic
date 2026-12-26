"""
Pydantic v2 Schemas cho Request/Response của toàn bộ 4 phân hệ e-Traffic AI.
Thuộc thư mục: backend/schemas.py
"""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field


# -------------------- CAMERA & INPUT SELECTOR --------------------

class CameraCreate(BaseModel):
    code: str = Field(..., examples=["vid_highway"])
    name: str = Field(..., examples=["Video · highway.mp4"])
    source: str = Field(..., examples=["D:/ĐỒ ÁN TỐT NGHIỆP/Video mẫu/highway.mp4"])
    source_type: Literal["video", "youtube", "rtsp", "webcam", "http"] = "video"
    location_name: str = "Ngã tư A — Trần Duy Hưng"
    gps_lat: float = 21.0285
    gps_lng: float = 105.8542


class YouTubeSourceRequest(BaseModel):
    url: str = Field(..., examples=["https://www.youtube.com/watch?v=dQw4w9WgXcQ"])
    name: Optional[str] = None
    location_name: str = "URL Live Camera"
    max_height: int = Field(720, ge=360, le=1080, description="Giới hạn độ phân giải giúp giữ FPS ổn định khi chạy AI")
    auto_start: bool = False
    mode: Literal["overview", "traffic_flow", "violations", "accident_sos"] = "overview"


class LocalVideoItem(BaseModel):
    filename: str
    folder: str
    path: str
    size_mb: float
    roi_id: str = ""
    has_saved_roi: bool = False
    location_name: str = ""


class CameraOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    name: str
    source: str
    source_type: str
    location_name: str
    gps_lat: float
    gps_lng: float
    is_active: bool
    fps: float


class OverlaySettings(BaseModel):
    show_bbox: bool = True
    show_track_id: bool = True
    show_roi_stopline: bool = True


class StreamStartRequest(BaseModel):
    source: Optional[str] = None
    camera_code: Optional[str] = None
    location_name: Optional[str] = None
    mode: Literal["overview", "traffic_flow", "violations", "accident_sos"] = "overview"
    conf_threshold: float = 0.25
    allow_right_turn: bool = False
    loop_video: bool = True
    skip_frames: int = Field(0, ge=0, le=5, description="Bỏ qua N frame giữa các lần suy luận (tối ưu cho video 4K/60fps hoặc YouTube Live)")
    youtube_max_height: int = Field(720, ge=360, le=1080)


class StreamStatusOut(BaseModel):
    running: bool
    paused: bool = False
    loop_video: bool = True
    skip_frames: int = 0
    mode: str
    camera_code: str
    source: str
    source_kind: str = "video"
    fps: float
    frame_idx: int
    total_frames: int = 0
    progress_percent: float = 0.0
    overlays: OverlaySettings


# -------------------- FRAME 1: OVERVIEW --------------------

class OverviewKPIsOut(BaseModel):
    total_vehicles_today: int
    traffic_status: Literal["CLEAR", "MODERATE", "HEAVY"]
    traffic_status_label: str
    avg_speed_kmh: float
    occupancy_percent: float
    red_light_violations_today: int
    accidents_today: int
    online_cameras: int
    current_fps: float


class LiveEventItem(BaseModel):
    id: str
    event_type: str
    severity: Literal["info", "warning", "danger", "success"]
    title: str
    description: str
    camera_code: str
    license_plate: Optional[str] = None
    timestamp: datetime


# -------------------- FRAME 2: TRAFFIC FLOW --------------------

class PCUWeights(BaseModel):
    motorcycle: float = Field(0.35, ge=0.05, le=5.0)
    car: float = Field(1.0, ge=0.05, le=5.0)
    truck: float = Field(2.0, ge=0.05, le=10.0)
    bus: float = Field(2.5, ge=0.05, le=10.0)


class DensityThresholdsUpdate(BaseModel):
    medium_threshold: int = Field(..., ge=1, le=200)
    heavy_threshold: int = Field(..., ge=2, le=500)
    window_seconds: int = Field(60, ge=10, le=600)
    confirm_hold_seconds: float = Field(1.0, ge=0.0, le=5.0)
    pcu_weights: Optional[PCUWeights] = None


class VehicleBreakdown(BaseModel):
    motorcycle: int = 0
    car: int = 0
    bus: int = 0
    truck: int = 0
    bicycle: int = 0


class ChartPoint(BaseModel):
    bucket: str
    total: int
    occupancy_percent: float


class TrafficFlowSummaryOut(BaseModel):
    camera_code: str
    density_level: Literal["CLEAR", "MODERATE", "HEAVY"]
    density_label: str
    occupancy_percent: float
    avg_speed_kmh: float
    active_vehicles: int
    total_flow: int
    vehicle_counts: VehicleBreakdown
    congestion_alert: bool
    recommendation: Optional[str] = None
    medium_threshold: int
    heavy_threshold: int
    window_seconds: int = 60
    confirm_hold_seconds: float = 1.0
    pcu_weights: PCUWeights = Field(default_factory=PCUWeights)
    timeline_15m: List[ChartPoint]


class RerouteAlertRequest(BaseModel):
    camera_code: str = "cam_tuyen_duong_b"
    message: str = "Cảnh báo ùn tắc mức độ cao — Đề xuất phân luồng giao thông ngay lập tức."


# -------------------- FRAME 3: VIOLATIONS & LPR --------------------

class ViolationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    camera_code: str
    violation_type: str
    track_id: Optional[int] = None
    vehicle_type: str
    light_state: str
    license_plate: str
    ocr_confidence: float
    scene_image_url: Optional[str] = None
    plate_image_url: Optional[str] = None
    status: str
    occurred_at: datetime


class ViolationStatusUpdate(BaseModel):
    status: Literal["pending", "verified", "exported", "dismissed"]


# -------------------- FRAME 4: ACCIDENT & EMERGENCY SOS --------------------

class DispatchLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    incident_id: Optional[int] = None
    channel: str
    message: str
    status: str
    mode: str
    external_ref: Optional[str] = None
    snapshot_url: Optional[str] = None
    location_name: Optional[str] = None
    created_at: datetime


class AccidentIncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    camera_code: str
    location_name: str
    gps_lat: float
    gps_lng: float
    severity_level: int
    severity_label: str = "Tai nạn giao thông"
    confidence: float
    involved_track_ids: str
    snapshot_url: Optional[str] = None
    status: str
    countdown_seconds: int
    detected_at: datetime
    resolved_at: Optional[datetime] = None


class AccidentTriggerRequest(BaseModel):
    camera_code: str = "cam_nga_tu_a"
    location_name: Optional[str] = None
    gps_lat: float = 21.0285
    gps_lng: float = 105.8542
    severity_level: int = Field(1, ge=1, le=3)
    confidence: float = Field(0.95, ge=0.0, le=1.0)
    involved_track_ids: List[int] = Field(default_factory=list)
    snapshot_path: Optional[str] = None
    auto_dispatch_telegram: bool = True


class EmergencyActionResponse(BaseModel):
    ok: bool
    incident_id: int
    status: str
    message: str
    dispatch_log: Optional[DispatchLogOut] = None


# -------------------- ROI / STOP LINE CONFIG --------------------

class ROIConfigPayload(BaseModel):
    video_source: str
    frame_size: List[int] = Field(default_factory=lambda: [1280, 720])
    zones: List[Dict[str, Any]] = Field(default_factory=list)


class RedLightLinePayload(BaseModel):
    video_source: str
    stop_line: List[List[int]]
    right_turn_zone: Optional[List[List[int]]] = None
    allow_right_turn: bool = False
    frame_size: List[int] = Field(default_factory=lambda: [1280, 720])
