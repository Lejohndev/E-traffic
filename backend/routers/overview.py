"""
Router cho Frame 1 — Màn hình Tổng quan (Overview Dashboard):
- 4 KPI Cards (Tổng lưu lượng trong ngày, Mức độ thông thoáng, Số vi phạm vượt đèn đỏ, Số sự cố tai nạn)
- Live Event Feed (Luồng sự kiện thời gian thực)
Thuộc thư mục: backend/routers/overview.py
"""

from datetime import datetime
from typing import List

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import AccidentIncident, Camera, TrafficMetric, Violation
from backend.schemas import LiveEventItem, OverviewKPIsOut
from backend.services.stream_manager import DENSITY_VI_LABELS, stream_manager

router = APIRouter(prefix="/api/overview", tags=["Frame 1 — Overview Dashboard"])


@router.get("/kpis", response_model=OverviewKPIsOut)
def get_overview_kpis(db: Session = Depends(get_db)):
    """Trả về 4 chỉ số KPI chính trên Hàng 1 của Frame 1 (Overview Dashboard)."""
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)

    db_flow_sum = (
        db.query(func.coalesce(func.sum(TrafficMetric.total_vehicles), 0))
        .filter(TrafficMetric.recorded_at >= today_start)
        .scalar()
        or 0
    )
    live_flow = int(stream_manager.telemetry.get("total_flow", 0))
    total_vehicles = max(int(db_flow_sum), live_flow)

    violations_today = (
        db.query(Violation).filter(Violation.occurred_at >= today_start).count()
    )
    accidents_today = (
        db.query(AccidentIncident)
        .filter(AccidentIncident.detected_at >= today_start, AccidentIncident.status != "cancelled")
        .count()
    )
    online_cameras = db.query(Camera).filter(Camera.is_active.is_(True)).count()

    # Lấy trạng thái mật độ từ luồng live hoặc bản ghi gần nhất trong DB
    if stream_manager.running:
        density = stream_manager.telemetry.get("density_level", "CLEAR")
        occ = float(stream_manager.telemetry.get("occupancy_percent", 0.0))
        spd = float(stream_manager.telemetry.get("avg_speed_kmh", 40.0))
    else:
        latest = db.query(TrafficMetric).order_by(TrafficMetric.recorded_at.desc()).first()
        density = latest.density_level if latest else "CLEAR"
        occ = float(latest.occupancy_percent) if latest else 0.0
        spd = float(latest.avg_speed_kmh) if latest else 40.0

    return OverviewKPIsOut(
        total_vehicles_today=total_vehicles,
        traffic_status=density if density in ("CLEAR", "MODERATE", "HEAVY") else "CLEAR",
        traffic_status_label=DENSITY_VI_LABELS.get(density, "Thông thoáng"),
        avg_speed_kmh=round(spd, 1),
        occupancy_percent=round(occ, 1),
        red_light_violations_today=violations_today,
        accidents_today=accidents_today,
        online_cameras=online_cameras,
        current_fps=round(stream_manager.fps, 1),
    )


@router.get("/events", response_model=List[LiveEventItem])
def get_live_event_feed(
    limit: int = Query(15, ge=1, le=50),
    db: Session = Depends(get_db),
):
    """Tổng hợp Luồng sự kiện thời gian thực (Live Event Feed — 30% bên phải Frame 1)."""
    items: List[LiveEventItem] = []

    # 1. Sự kiện mới nhất từ bộ nhớ live của StreamManager
    for ev in list(stream_manager.live_events)[:limit]:
        items.append(
            LiveEventItem(
                id=ev["id"],
                event_type=ev["event_type"],
                severity=ev["severity"],
                title=ev["title"],
                description=ev["description"],
                camera_code=ev["camera_code"],
                license_plate=ev.get("license_plate"),
                timestamp=datetime.fromisoformat(ev["timestamp"]),
            )
        )

    # 2. Bổ sung các vi phạm & tai nạn gần nhất từ SQLite nếu feed live còn ít
    if len(items) < limit:
        recent_viols = (
            db.query(Violation).order_by(Violation.occurred_at.desc()).limit(limit).all()
        )
        for v in recent_viols:
            items.append(
                LiveEventItem(
                    id=f"viol_{v.id}",
                    event_type="RED_LIGHT_VIOLATION",
                    severity="danger",
                    title=f"Vượt đèn đỏ · {v.license_plate}",
                    description=f"{v.vehicle_type} · OCR {round(v.ocr_confidence * 100, 1)}%",
                    camera_code=v.camera_code,
                    license_plate=v.license_plate,
                    timestamp=v.occurred_at,
                )
            )

        recent_accs = (
            db.query(AccidentIncident).order_by(AccidentIncident.detected_at.desc()).limit(5).all()
        )
        for a in recent_accs:
            items.append(
                LiveEventItem(
                    id=f"acc_{a.id}",
                    event_type="ACCIDENT_CONFIRMED",
                    severity="danger",
                    title=f"Tai nạn Mức {a.severity_level} · {a.location_name}",
                    description=f"Trạng thái: {a.status} · Tin cậy {round(a.confidence * 100, 1)}%",
                    camera_code=a.camera_code,
                    timestamp=a.detected_at,
                )
            )

    items.sort(key=lambda x: x.timestamp, reverse=True)
    return items[:limit]
