"""
Router cho Frame 2 — Phân hệ Kiểm soát Lưu lượng & Cảnh báo Ùn tắc (Traffic Flow):
- Đồng hồ đo Mật độ (Occupancy Gauge %), vận tốc trung bình, bộ đếm từng loại xe
- Cập nhật ngưỡng mật độ động (`medium_threshold`, `heavy_threshold`)
- Biểu đồ đường lưu lượng theo khung giờ (15 phút/lần)
- Nút bấm "Gửi thông báo phân luồng" -> đẩy thông báo Telegram CSGT qua Celery/BackgroundTasks
Thuộc thư mục: backend/routers/traffic.py
"""

from typing import Any, Dict

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from sqlalchemy.orm import Session

from backend.celery_worker import dispatch_async_task, task_dispatch_telegram_alert
from backend.database import get_db
from backend.models import TrafficMetric
from backend.schemas import (
    ChartPoint,
    DensityThresholdsUpdate,
    PCUWeights,
    RerouteAlertRequest,
    TrafficFlowSummaryOut,
    VehicleBreakdown,
)
from backend.services.stream_manager import DENSITY_VI_LABELS, stream_manager

router = APIRouter(prefix="/api/traffic", tags=["Frame 2 — Traffic Flow & Congestion"])


@router.get("/flow", response_model=TrafficFlowSummaryOut)
def get_traffic_flow_summary(
    camera_code: str = Query("cam_tuyen_duong_b"),
    db: Session = Depends(get_db),
):
    """Lấy toàn bộ dữ liệu cho Frame 2 (Occupancy Gauge, tốc độ TB, bộ đếm loại xe, biểu đồ 15p)."""
    metrics = (
        db.query(TrafficMetric)
        .filter(TrafficMetric.camera_code == camera_code)
        .order_by(TrafficMetric.recorded_at.desc())
        .limit(12)
        .all()
    )
    metrics.reverse()

    timeline = [
        ChartPoint(
            bucket=m.bucket_label,
            total=m.total_vehicles,
            occupancy_percent=round(m.occupancy_percent, 1),
        )
        for m in metrics
    ]

    if stream_manager.running and stream_manager.mode in ("overview", "traffic_flow"):
        t = stream_manager.telemetry
        density = t.get("density_level", "CLEAR")
        occ = float(t.get("occupancy_percent", 0.0))
        spd = float(t.get("avg_speed_kmh", 40.0))
        active_v = int(t.get("active_vehicles", 0))
        total_f = int(t.get("total_flow", 0))
        vc = VehicleBreakdown(**(t.get("vehicle_counts") or {}))
    elif metrics:
        last = metrics[-1]
        density = last.density_level
        occ = float(last.occupancy_percent)
        spd = float(last.avg_speed_kmh)
        active_v = int(last.total_vehicles * 0.08)
        total_f = last.total_vehicles
        vc = VehicleBreakdown(
            motorcycle=last.motorcycles,
            car=last.cars,
            bus=last.buses,
            truck=last.trucks,
        )
    else:
        density, occ, spd, active_v, total_f = "CLEAR", 0.0, 45.0, 0, 0
        vc = VehicleBreakdown()

    congestion_alert = density == "HEAVY" or occ >= 75.0
    recommendation = (
        "Cảnh báo mật độ xe cực kì cao — Đề xuất phân luồng giao thông sang tuyến đường nhánh lân cận."
        if congestion_alert
        else None
    )

    return TrafficFlowSummaryOut(
        camera_code=camera_code,
        density_level=density if density in ("CLEAR", "MODERATE", "HEAVY") else "CLEAR",
        density_label=DENSITY_VI_LABELS.get(density, "Thông thoáng"),
        occupancy_percent=round(occ, 1),
        avg_speed_kmh=round(spd, 1),
        active_vehicles=active_v,
        total_flow=total_f,
        vehicle_counts=vc,
        congestion_alert=congestion_alert,
        recommendation=recommendation,
        medium_threshold=stream_manager.medium_threshold,
        heavy_threshold=stream_manager.heavy_threshold,
        window_seconds=stream_manager.window_seconds,
        confirm_hold_seconds=stream_manager.confirm_hold_seconds,
        pcu_weights=PCUWeights(**stream_manager.pcu_weights),
        timeline_15m=timeline,
    )


@router.put("/thresholds")
def update_density_thresholds(payload: DensityThresholdsUpdate) -> Dict[str, Any]:
    """Cập nhật trực tiếp ngưỡng mật độ PCU, cửa sổ thời gian, thời gian giữ 0.5s và trọng số PCU."""
    if payload.heavy_threshold <= payload.medium_threshold:
        payload.heavy_threshold = payload.medium_threshold + 1
    stream_manager.update_thresholds(
        payload.medium_threshold,
        payload.heavy_threshold,
        window_seconds=payload.window_seconds,
        confirm_hold_seconds=payload.confirm_hold_seconds,
        pcu_weights=payload.pcu_weights.model_dump() if payload.pcu_weights else None,
    )
    return {
        "ok": True,
        "medium_threshold": stream_manager.medium_threshold,
        "heavy_threshold": stream_manager.heavy_threshold,
        "window_seconds": stream_manager.window_seconds,
        "confirm_hold_seconds": stream_manager.confirm_hold_seconds,
        "pcu_weights": stream_manager.pcu_weights,
    }


@router.post("/reroute-alert")
def send_reroute_alert(
    payload: RerouteAlertRequest,
    background_tasks: BackgroundTasks,
) -> Dict[str, Any]:
    """Xử lý nút bấm 'Gửi thông báo phân luồng' trên Banner cảnh báo ùn tắc Frame 2."""
    text = f"🚦 [PHÂN LUỒNG · {payload.camera_code}] {payload.message}"
    runner = dispatch_async_task(
        task_dispatch_telegram_alert,
        background_tasks,
        None,
        text,
        None,
        "REROUTE_ALERT",
    )
    stream_manager.push_event(
        event_type="REROUTE_DISPATCHED",
        severity="warning",
        title="Đã gửi thông báo phân luồng",
        description=payload.message,
        camera_code=payload.camera_code,
    )
    return {"ok": True, "dispatched_via": runner, "message": text}
