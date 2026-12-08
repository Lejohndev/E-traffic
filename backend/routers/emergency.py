"""
Router cho Frame 4 — Phân hệ Phát hiện Tai nạn & Phản hồi Khẩn cấp (Accident & SOS):
- Lấy sự cố SOS đang kích hoạt (Emergency Action Modal + đếm ngược 15s)
- Kích hoạt cảnh báo tai nạn từ Core / Demo (`POST /api/emergency/trigger`)
- Nút đỏ "GỌI 115 NGAY LẬP TỨC" (`POST /api/emergency/{id}/call-115`) -> Twilio Voice TTS
- Nút xám "HỦY BÁO ĐỘNG (Báo nhầm)" (`POST /api/emergency/{id}/cancel`)
- Nhật ký phản hồi tự động (`GET /api/emergency/logs`) — Celery / Twilio / Telegram CSGT
Thuộc thư mục: backend/routers/emergency.py
"""

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend.celery_worker import (
    dispatch_async_task,
    task_dispatch_sos_call,
    task_dispatch_telegram_alert,
)
from backend.database import get_db
from backend.models import AccidentIncident, DispatchLog
from backend.schemas import (
    AccidentIncidentOut,
    AccidentTriggerRequest,
    DispatchLogOut,
    EmergencyActionResponse,
)
from backend.services.csv_sync import to_evidence_url
from backend.services.stream_manager import stream_manager
from backend.services.twilio_sos import SEVERITY_LABELS
from backend.settings import settings

router = APIRouter(prefix="/api/emergency", tags=["Frame 4 — Accident & Emergency SOS"])


def _serialize_incident(inc: AccidentIncident) -> AccidentIncidentOut:
    return AccidentIncidentOut(
        id=inc.id,
        camera_code=inc.camera_code,
        location_name=inc.location_name,
        gps_lat=inc.gps_lat,
        gps_lng=inc.gps_lng,
        severity_level=inc.severity_level,
        severity_label=SEVERITY_LABELS.get(inc.severity_level, f"Mức {inc.severity_level}"),
        confidence=inc.confidence,
        involved_track_ids=inc.involved_track_ids,
        snapshot_url=to_evidence_url(inc.snapshot_path),
        status=inc.status,
        countdown_seconds=inc.countdown_seconds,
        detected_at=inc.detected_at,
        resolved_at=inc.resolved_at,
    )


@router.get("/active", response_model=Optional[AccidentIncidentOut])
def get_active_incident(db: Session = Depends(get_db)):
    """Trả về sự cố tai nạn đang kích hoạt gần nhất để hiển thị trên Emergency Action Modal."""
    inc = (
        db.query(AccidentIncident)
        .filter(AccidentIncident.status.in_(["active", "dispatched"]))
        .order_by(AccidentIncident.detected_at.desc())
        .first()
    )
    return _serialize_incident(inc) if inc else None


@router.get("/incidents", response_model=List[AccidentIncidentOut])
def list_incidents(limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)):
    """Lịch sử tất cả sự cố tai nạn đã ghi nhận."""
    rows = db.query(AccidentIncident).order_by(AccidentIncident.detected_at.desc()).limit(limit).all()
    return [_serialize_incident(r) for r in rows]


@router.post("/trigger", response_model=AccidentIncidentOut, status_code=201)
def trigger_accident_sos(
    payload: AccidentTriggerRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Tạo sự cố tai nạn mới (do Core AI gửi sang hoặc nhấn test demo) & tự động gửi Telegram CSGT."""
    inc = AccidentIncident(
        camera_code=payload.camera_code,
        location_name=payload.location_name,
        gps_lat=payload.gps_lat,
        gps_lng=payload.gps_lng,
        severity_level=payload.severity_level,
        confidence=payload.confidence,
        involved_track_ids=",".join(str(i) for i in payload.involved_track_ids),
        snapshot_path=payload.snapshot_path,
        status="active",
        countdown_seconds=settings.SOS_COUNTDOWN_SECONDS,
    )
    db.add(inc)
    db.commit()
    db.refresh(inc)

    stream_manager.push_event(
        event_type="ACCIDENT_CONFIRMED",
        severity="danger",
        title=f"Tai nạn Mức {inc.severity_level} · {inc.location_name}",
        description=f"Đếm ngược {inc.countdown_seconds}s tự động gọi 115",
        camera_code=inc.camera_code,
    )

    if payload.auto_dispatch_telegram:
        msg = (
            f"🚨 CẢNH BÁO TAI NẠN MỨC {inc.severity_level} tại {inc.location_name} "
            f"(GPS: {inc.gps_lat:.4f}, {inc.gps_lng:.4f}). Đã gửi ảnh & clip 10s tới nhóm Telegram CSGT."
        )
        dispatch_async_task(
            task_dispatch_telegram_alert,
            background_tasks,
            inc.id,
            msg,
            inc.snapshot_path,
            "TELEGRAM_CSGT",
        )

    return _serialize_incident(inc)


@router.post("/{incident_id}/call-115", response_model=EmergencyActionResponse)
def call_115_now(
    incident_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Xử lý nút đỏ 'GỌI 115 NGAY LẬP TỨC' (hoặc khi đồng hồ đếm ngược 15s về 0)."""
    inc = db.query(AccidentIncident).filter(AccidentIncident.id == incident_id).first()
    if not inc:
        raise HTTPException(status_code=404, detail="Không tìm thấy sự cố tai nạn.")

    inc.status = "dispatched"
    db.commit()

    runner = dispatch_async_task(
        task_dispatch_sos_call,
        background_tasks,
        inc.id,
        inc.location_name,
        inc.gps_lat,
        inc.gps_lng,
        inc.severity_level,
    )

    return EmergencyActionResponse(
        ok=True,
        incident_id=inc.id,
        status=inc.status,
        message=f"Đã kích hoạt cuộc gọi cấp cứu 115 qua Twilio Voice TTS ({runner}).",
    )


@router.post("/{incident_id}/cancel", response_model=EmergencyActionResponse)
def cancel_false_alarm(incident_id: int, db: Session = Depends(get_db)):
    """Xử lý nút xám 'HỦY BÁO ĐỘNG (Báo nhầm)' trên Emergency Action Modal."""
    inc = db.query(AccidentIncident).filter(AccidentIncident.id == incident_id).first()
    if not inc:
        raise HTTPException(status_code=404, detail="Không tìm thấy sự cố tai nạn.")

    inc.status = "cancelled"
    inc.resolved_at = datetime.utcnow()

    log = DispatchLog(
        incident_id=inc.id,
        channel="SYSTEM",
        message=f"Người vận hành đã hủy báo động tai nạn #{inc.id} (Báo nhầm).",
        status="success",
        mode="live",
    )
    db.add(log)
    db.commit()
    db.refresh(log)

    return EmergencyActionResponse(
        ok=True,
        incident_id=inc.id,
        status=inc.status,
        message="Đã hủy báo động thành công.",
        dispatch_log=DispatchLogOut.model_validate(log),
    )


@router.get("/logs", response_model=List[DispatchLogOut])
def get_dispatch_logs(
    limit: int = Query(30, ge=1, le=200),
    db: Session = Depends(get_db),
):
    """Lấy Nhật ký phản hồi tự động (Dispatch Log — Celery / Twilio / Telegram CSGT) trên Frame 4."""
    rows = db.query(DispatchLog).order_by(DispatchLog.created_at.desc(), DispatchLog.id.desc()).limit(limit).all()
    return [DispatchLogOut.model_validate(r) for r in rows]
