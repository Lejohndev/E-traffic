"""
Router cho Frame 3 — Phân hệ Phát hiện Biển số & Lưu trữ Vi phạm (Violations & LPR):
- Danh sách lịch sử vi phạm có lọc theo ngày, tìm kiếm theo biển số, lọc theo trạng thái
- Chi tiết bằng chứng vi phạm (Ảnh toàn cảnh + Ảnh crop biển số + OCR confidence)
- Cập nhật trạng thái duyệt vi phạm (`verified`, `exported`, `dismissed`)
- Xuất biên bản / CSV (`GET /api/violations/export/csv`)
- Đồng bộ thủ công từ `data/lincense_data/red_light_violations.csv`
Thuộc thư mục: backend/routers/violations.py
"""

import csv
import io
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import Violation
from backend.schemas import ViolationOut, ViolationStatusUpdate
from backend.services.csv_sync import sync_violations_from_csv, to_evidence_url

router = APIRouter(prefix="/api/violations", tags=["Frame 3 — Violations & LPR"])


def _serialize_violation(v: Violation) -> ViolationOut:
    return ViolationOut(
        id=v.id,
        camera_code=v.camera_code,
        violation_type=v.violation_type,
        track_id=v.track_id,
        vehicle_type=v.vehicle_type,
        light_state=v.light_state,
        license_plate=v.license_plate,
        ocr_confidence=v.ocr_confidence,
        scene_image_url=to_evidence_url(v.scene_image_path),
        plate_image_url=to_evidence_url(v.plate_image_path),
        status=v.status,
        occurred_at=v.occurred_at,
    )


@router.get("", response_model=List[ViolationOut])
def list_violations(
    plate: Optional[str] = Query(None, description="Tìm kiếm gần đúng theo biển số (VD: 30A)"),
    date: Optional[str] = Query(None, description="Lọc theo ngày YYYY-MM-DD"),
    status: Optional[str] = Query(None, description="pending | verified | exported | dismissed"),
    limit: int = Query(50, ge=1, le=500),
    db: Session = Depends(get_db),
):
    """Lấy danh sách lịch sử vi phạm vượt đèn đỏ cho bảng Violation Table trên Frame 3."""
    q = db.query(Violation)
    if plate:
        q = q.filter(Violation.license_plate.ilike(f"%{plate.strip()}%"))
    if status:
        q = q.filter(Violation.status == status)
    if date:
        try:
            d = datetime.strptime(date, "%Y-%m-%d")
            d_end = d.replace(hour=23, minute=59, second=59)
            q = q.filter(Violation.occurred_at >= d, Violation.occurred_at <= d_end)
        except ValueError:
            raise HTTPException(status_code=400, detail="Định dạng ngày không hợp lệ. Dùng YYYY-MM-DD.")

    rows = q.order_by(Violation.occurred_at.desc(), Violation.id.desc()).limit(limit).all()
    return [_serialize_violation(r) for r in rows]


@router.get("/export/csv")
def export_violations_csv(
    plate: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    """Xuất danh sách vi phạm thành file CSV để tải về từ nút 'Xuất biên bản / CSV'."""
    q = db.query(Violation)
    if plate:
        q = q.filter(Violation.license_plate.ilike(f"%{plate.strip()}%"))
    if status:
        q = q.filter(Violation.status == status)
    rows = q.order_by(Violation.occurred_at.desc()).all()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["ID", "Camera", "BienSo", "LoaiXe", "DoTinCayOCR", "TrangThai", "ThoiGian"])
    for r in rows:
        writer.writerow([
            r.id,
            r.camera_code,
            r.license_plate,
            r.vehicle_type,
            f"{round(r.ocr_confidence * 100, 2)}%",
            r.status,
            r.occurred_at.strftime("%H:%M:%S %d/%m/%Y"),
        ])

    buf.seek(0)
    filename = f"etraffic_violations_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.csv"
    return StreamingResponse(
        iter([buf.getvalue().encode("utf-8-sig")]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/sync-csv")
def trigger_csv_sync(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Đồng bộ ngay dữ liệu mới nhất từ `data/lincense_data/red_light_violations.csv` vào SQLite."""
    inserted = sync_violations_from_csv(db)
    total = db.query(Violation).count()
    return {"ok": True, "newly_synced": inserted, "total_violations": total}


@router.get("/{violation_id}", response_model=ViolationOut)
def get_violation_detail(violation_id: int, db: Session = Depends(get_db)):
    """Lấy chi tiết bằng chứng vi phạm cho Evidence Card."""
    v = db.query(Violation).filter(Violation.id == violation_id).first()
    if not v:
        raise HTTPException(status_code=404, detail="Không tìm thấy bản ghi vi phạm.")
    return _serialize_violation(v)


@router.patch("/{violation_id}/status", response_model=ViolationOut)
def update_violation_status(
    violation_id: int,
    payload: ViolationStatusUpdate,
    db: Session = Depends(get_db),
):
    """Cập nhật trạng thái xác minh biên bản vi phạm."""
    v = db.query(Violation).filter(Violation.id == violation_id).first()
    if not v:
        raise HTTPException(status_code=404, detail="Không tìm thấy bản ghi vi phạm.")
    v.status = payload.status
    db.commit()
    db.refresh(v)
    return _serialize_violation(v)
