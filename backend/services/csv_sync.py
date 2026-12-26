"""
Đồng bộ tự động dữ liệu từ các file CSV & ảnh bằng chứng của Core vào SQLite
và khởi tạo dữ liệu mặc định (Cameras, Timeline mẫu nếu DB trống).
Thuộc thư mục: backend/services/csv_sync.py
"""

import csv
import os
import re
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from backend.models import Camera, TrafficMetric, Violation
from backend.settings import settings
from utils.config import (
    SAMPLE_VIDEO_ACCIDENT,
    SAMPLE_VIDEO_HIGHWAY,
    SAMPLE_VIDEO_RED_LIGHT,
    SAMPLE_VIDEO_VEHICLES,
)


def _derive_plate_image_path(scene_path: str) -> Optional[str]:
    """
    Từ đường dẫn ảnh toàn cảnh `violation_001_id39_f200.jpg`,
    tìm ảnh crop biển số tương ứng `violation_001_id39_plate.jpg`.
    """
    if not scene_path:
        return None
    candidate = re.sub(r"_f\d+(\.\w+)$", r"_plate\1", scene_path)
    if candidate != scene_path and os.path.exists(candidate):
        return candidate
    return None


def to_evidence_url(file_path: Optional[str]) -> Optional[str]:
    """Chuyển đường dẫn file vật lý trong Core/data thành URL static cho Frontend."""
    if not file_path:
        return None
    norm = os.path.abspath(file_path)
    ev_dir = os.path.abspath(settings.EVIDENCE_DIR)
    acc_dir = os.path.abspath(settings.ACCIDENT_EVIDENCE_DIR)

    if norm.startswith(ev_dir):
        rel = os.path.relpath(norm, ev_dir).replace("\\", "/")
        return f"/static/violations/{rel}"
    if norm.startswith(acc_dir):
        rel = os.path.relpath(norm, acc_dir).replace("\\", "/")
        return f"/static/accidents/{rel}"
    return None


def sync_violations_from_csv(db: Session, csv_path: Optional[str] = None) -> int:
    """
    Đọc file `data/lincense_data/red_light_violations.csv` do Core sinh ra
    và đồng bộ các dòng mới vào bảng `violations` trong SQLite (không tạo bản ghi trùng).
    """
    target_csv = csv_path or settings.RED_LIGHT_CSV_PATH
    if not os.path.exists(target_csv):
        return 0

    inserted = 0
    with open(target_csv, mode="r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            vid = (row.get("violation_id") or "").strip()
            tid = (row.get("track_id") or "").strip()
            fnmr = (row.get("frame_nmr") or "").strip()
            plate = (row.get("license_number") or "UNKNOWN").strip()
            if not vid and not tid:
                continue

            scene_path = (row.get("snapshot_path") or "").strip()
            plate_path = _derive_plate_image_path(scene_path)

            try:
                score = float(row.get("license_score") or 0.0)
            except ValueError:
                score = 0.0

            ext_key = f"csv_{vid}_{tid}_{fnmr}"
            exists = db.query(Violation).filter(Violation.external_key == ext_key).first()
            if exists:
                # Cập nhật lại biển số / độ tin cậy nếu chạy lại video với OCR mới chính xác hơn
                changed = False
                if plate and plate != exists.license_plate:
                    exists.license_plate = plate
                    changed = True
                if round(score, 4) != exists.ocr_confidence:
                    exists.ocr_confidence = round(score, 4)
                    changed = True
                if changed:
                    exists.occurred_at = datetime.utcnow()
                    inserted += 1
                continue

            v = Violation(
                external_key=ext_key,
                camera_code="cam_nga_tu_a",
                violation_type="RED_LIGHT",
                track_id=int(tid) if tid.isdigit() else None,
                frame_nmr=int(fnmr) if fnmr.isdigit() else None,
                vehicle_type=(row.get("vehicle_type") or "car").strip(),
                light_state=(row.get("light_state") or "RED").strip(),
                license_plate=plate,
                ocr_confidence=round(score, 4),
                scene_image_path=scene_path if scene_path else None,
                plate_image_path=plate_path,
                status="verified" if score >= 0.85 else "pending",
                occurred_at=datetime.utcnow(),
            )
            db.add(v)
            inserted += 1

    if inserted > 0:
        db.commit()
    return inserted


def seed_default_data(db: Session) -> None:
    """Khởi tạo danh sách Camera mặc định & đồng bộ dữ liệu CSV ngay khi khởi động server."""
    if db.query(Camera).count() == 0:
        default_cams = [
            Camera(
                code="cam_nga_tu_a",
                name="RTSP · Ngã tư A",
                source=SAMPLE_VIDEO_RED_LIGHT if os.path.exists(SAMPLE_VIDEO_RED_LIGHT) else "0",
                source_type="video" if os.path.exists(SAMPLE_VIDEO_RED_LIGHT) else "webcam",
                location_name="Ngã tư A — Trần Duy Hưng · Hoàng Minh Giám",
                gps_lat=21.0285,
                gps_lng=105.8542,
                is_active=True,
                fps=30.0,
            ),
            Camera(
                code="cam_tuyen_duong_b",
                name="Tuyến đường B",
                source=SAMPLE_VIDEO_HIGHWAY if os.path.exists(SAMPLE_VIDEO_HIGHWAY) else SAMPLE_VIDEO_VEHICLES,
                source_type="video",
                location_name="Tuyến đường B — Đại lộ Thăng Long",
                gps_lat=21.0074,
                gps_lng=105.7886,
                is_active=True,
                fps=30.0,
            ),
            Camera(
                code="cam_tai_nan_c",
                name="Camera Nút giao C (Tai nạn)",
                source=SAMPLE_VIDEO_ACCIDENT if os.path.exists(SAMPLE_VIDEO_ACCIDENT) else "0",
                source_type="video" if os.path.exists(SAMPLE_VIDEO_ACCIDENT) else "webcam",
                location_name="Nút giao C — Khuất Duy Tiến",
                gps_lat=20.9961,
                gps_lng=105.8012,
                is_active=True,
                fps=30.0,
            ),
        ]
        db.add_all(default_cams)
        db.commit()

    # Đồng bộ vi phạm vượt đèn đỏ từ CSV của Core
    sync_violations_from_csv(db)

    # Nếu chưa có dữ liệu biểu đồ 15 phút, khởi tạo mốc lịch sử nền để biểu đồ không bị trống
    if db.query(TrafficMetric).count() == 0:
        now = datetime.utcnow()
        sample_points = [
            (-90, 145, 28.0, 44.0, "CLEAR"),
            (-75, 224, 39.0, 38.0, "CLEAR"),
            (-60, 308, 52.0, 31.0, "MODERATE"),
            (-45, 412, 64.0, 24.0, "MODERATE"),
            (-30, 486, 74.0, 19.0, "MODERATE"),
            (-15, 558, 81.0, 15.0, "HEAVY"),
            (0, 594, 84.0, 14.0, "HEAVY"),
        ]
        for mins_offset, total, occ, spd, lvl in sample_points:
            ts = now + timedelta(minutes=mins_offset)
            db.add(
                TrafficMetric(
                    camera_code="cam_tuyen_duong_b",
                    zone_id="zone_1",
                    bucket_label=ts.strftime("%H:%M"),
                    total_vehicles=total,
                    motorcycles=int(total * 0.60),
                    cars=int(total * 0.30),
                    buses=int(total * 0.04),
                    trucks=int(total * 0.06),
                    occupancy_percent=occ,
                    avg_speed_kmh=spd,
                    density_level=lvl,
                    recorded_at=ts,
                )
            )
        db.commit()
