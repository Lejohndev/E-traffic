"""
Router cho Frame 4 — Phân hệ Phát hiện Tai nạn & Cảnh báo Khẩn cấp:
- Lấy sự cố tai nạn đang kích hoạt (`GET /api/emergency/active`)
- Kích hoạt cảnh báo tai nạn từ Core / Demo (`POST /api/emergency/trigger`) -> tự động gửi Telegram
- Hủy báo động / Đánh dấu đã xử lý (`POST /api/emergency/{id}/cancel`)
- Nhật ký phản hồi tự động (`GET /api/emergency/logs`) — Celery / Telegram
Thuộc thư mục: backend/routers/emergency.py
"""

from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from backend.celery_worker import (
    dispatch_async_task,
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

router = APIRouter(prefix="/api/emergency", tags=["Frame 4 — Accident & Emergency Alerts"])


def _serialize_incident(inc: AccidentIncident) -> AccidentIncidentOut:
    return AccidentIncidentOut(
        id=inc.id,
        camera_code=inc.camera_code,
        location_name=inc.location_name,
        gps_lat=inc.gps_lat,
        gps_lng=inc.gps_lng,
        severity_level=inc.severity_level,
        severity_label="Tai nạn giao thông",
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
    resolved_location = (payload.location_name or "").strip() or stream_manager.location_name or "Chưa cập nhật địa chỉ"
    inc = AccidentIncident(
        camera_code=payload.camera_code,
        location_name=resolved_location,
        gps_lat=payload.gps_lat,
        gps_lng=payload.gps_lng,
        severity_level=payload.severity_level,
        confidence=payload.confidence,
        involved_track_ids=",".join(str(i) for i in payload.involved_track_ids),
        snapshot_path=payload.snapshot_path,
        status="active",
        countdown_seconds=0,
    )
    db.add(inc)
    db.commit()
    db.refresh(inc)

    stream_manager.push_event(
        event_type="ACCIDENT_CONFIRMED",
        severity="danger",
        title=f"Phát hiện tai nạn · {inc.location_name}",
        description="Đã ghi nhận tai nạn và gửi cảnh báo tới Telegram",
        camera_code=inc.camera_code,
    )

    if payload.auto_dispatch_telegram:
        msg = (
            f"🚨 CẢNH BÁO TAI NẠN GIAO THÔNG tại {inc.location_name} "
            f"(GPS: {inc.gps_lat:.4f}, {inc.gps_lng:.4f}). Đã gửi ảnh hiện trường tới Telegram."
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
    """Lấy Nhật ký phản hồi tự động (Dispatch Log — Celery / Telegram) trên Frame 4, kèm ảnh hiện trường."""
    rows = db.query(DispatchLog).order_by(DispatchLog.created_at.desc(), DispatchLog.id.desc()).limit(limit).all()
    incident_ids = {r.incident_id for r in rows if r.incident_id is not None}
    incidents_by_id = {}
    if incident_ids:
        inc_rows = db.query(AccidentIncident).filter(AccidentIncident.id.in_(incident_ids)).all()
        incidents_by_id = {inc.id: inc for inc in inc_rows}

    result: List[DispatchLogOut] = []
    for r in rows:
        item = DispatchLogOut.model_validate(r)
        inc = incidents_by_id.get(r.incident_id) if r.incident_id is not None else None
        if inc is not None:
            item.snapshot_url = to_evidence_url(inc.snapshot_path)
            item.location_name = inc.location_name
        result.append(item)
    return result
