"""
Module xuất toàn bộ dữ liệu từ SQLAlchemy (SQLite `data/etraffic.db`) ra file Excel (.xlsx)
được định dạng chuẩn, chia thành 6 sheet rõ ràng để dễ dàng theo dõi & báo cáo đồ án:
  1. Tổng quan
  2. Vi phạm & Biển số
  3. Lưu lượng & Mật độ
  4. Tai nạn & SOS
  5. Nhật ký Phản hồi
  6. Danh sách Nguồn Video

Chạy độc lập từ thư mục Core/:
    python backend/services/excel_export.py
Thuộc thư mục: backend/services/excel_export.py
"""

import io
import os
import sys
from datetime import datetime
from typing import Any, List, Optional, Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
CORE_DIR = os.path.dirname(os.path.dirname(CURRENT_DIR))
if CORE_DIR not in sys.path:
    sys.path.insert(0, CORE_DIR)

from backend.database import SessionLocal, init_db
from backend.models import AccidentIncident, Camera, DispatchLog, TrafficMetric, Violation
from backend.services.csv_sync import seed_default_data

EXPORT_DIR = os.path.join(CORE_DIR, "data", "exports")
DEFAULT_EXCEL_PATH = os.path.join(EXPORT_DIR, "etraffic_report.xlsx")

HEADER_FILL = PatternFill(start_color="111F68", end_color="111F68", fill_type="solid")
ZEBRA_FILL = PatternFill(start_color="F4F6FA", end_color="F4F6FA", fill_type="solid")
HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
BODY_FONT = Font(name="Calibri", size=10, color="111827")
TITLE_FONT = Font(name="Calibri", size=14, bold=True, color="111F68")
THIN_BORDER = Border(
    left=Side(style="thin", color="D1D5DB"),
    right=Side(style="thin", color="D1D5DB"),
    top=Side(style="thin", color="D1D5DB"),
    bottom=Side(style="thin", color="D1D5DB"),
)

STATUS_VI = {
    "pending": "Chờ duyệt",
    "verified": "Đã xác minh",
    "exported": "Đã xuất biên bản",
    "dismissed": "Đã bỏ qua",
    "active": "Đang kích hoạt SOS",
    "dispatched": "Đã gọi 115",
    "cancelled": "Đã hủy (Báo nhầm)",
    "resolved": "Đã xử lý",
}

DENSITY_VI = {
    "CLEAR": "Thông thoáng",
    "MODERATE": "Đông đúc",
    "HEAVY": "Ùn tắc",
}

SEVERITY_VI = {
    1: "Mức 1 - Nhẹ",
    2: "Mức 2 - Trung bình",
    3: "Mức 3 - Nghiêm trọng",
}


def _fmt_dt(dt: Optional[datetime]) -> str:
    return dt.strftime("%H:%M:%S %d/%m/%Y") if dt else ""


def _write_styled_sheet(
    wb: Workbook,
    title: str,
    headers: Sequence[str],
    rows: List[Sequence[Any]],
) -> None:
    ws = wb.create_sheet(title=title)
    ws.append(list(headers))

    # Định dạng hàng tiêu đề
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = THIN_BORDER
    ws.row_dimensions[1].height = 26

    # Đổ dữ liệu + tô màu xen kẽ
    for r_idx, row_vals in enumerate(rows, start=2):
        ws.append(list(row_vals))
        ws.row_dimensions[r_idx].height = 21
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=r_idx, column=col_idx)
            cell.font = BODY_FONT
            cell.border = THIN_BORDER
            cell.alignment = Alignment(
                horizontal="center" if col_idx == 1 else "left",
                vertical="center",
                wrap_text=False,
            )
            if r_idx % 2 == 1:
                cell.fill = ZEBRA_FILL

    # Tự động căn chỉnh độ rộng cột
    for col_idx, header in enumerate(headers, start=1):
        max_len = len(str(header))
        for r in rows:
            val_len = len(str(r[col_idx - 1])) if col_idx - 1 < len(r) else 0
            if val_len > max_len:
                max_len = val_len
        ws.column_dimensions[get_column_letter(col_idx)].width = min(max(max_len + 4, 12), 48)

    ws.freeze_panes = "A2"
    last_col = get_column_letter(len(headers))
    ws.auto_filter.ref = f"A1:{last_col}{max(1, len(rows) + 1)}"


def build_excel_workbook(db: Session) -> Workbook:
    """Truy vấn toàn bộ 5 bảng từ SQLAlchemy và dựng Workbook Excel 6 sheet."""
    cameras = db.query(Camera).order_by(Camera.id.asc()).all()
    violations = db.query(Violation).order_by(Violation.occurred_at.desc(), Violation.id.desc()).all()
    metrics = db.query(TrafficMetric).order_by(TrafficMetric.recorded_at.desc(), TrafficMetric.id.desc()).all()
    incidents = db.query(AccidentIncident).order_by(AccidentIncident.detected_at.desc(), AccidentIncident.id.desc()).all()
    logs = db.query(DispatchLog).order_by(DispatchLog.created_at.desc(), DispatchLog.id.desc()).all()

    wb = Workbook()

    # Sheet 1: Tổng quan
    ws_sum = wb.active
    ws_sum.title = "Tổng quan"
    ws_sum["A1"] = "BÁO CÁO DỮ LIỆU HỆ THỐNG GIÁM SÁT GIAO THÔNG e-TRAFFIC AI"
    ws_sum["A1"].font = TITLE_FONT
    ws_sum["A2"] = f"Thời điểm xuất báo cáo: {datetime.now().strftime('%H:%M:%S %d/%m/%Y')}"
    ws_sum["A2"].font = Font(name="Calibri", size=10, italic=True, color="4B5563")

    summary_headers = ["Hạng mục dữ liệu", "Tên Sheet", "Số lượng bản ghi", "Ghi chú"]
    summary_rows = [
        ["Vi phạm vượt đèn đỏ & Biển số", "Vi phạm & Biển số", len(violations), "Đồng bộ từ PaddleOCR & CSV"],
        ["Lưu lượng & Mật độ giao thông", "Lưu lượng & Mật độ", len(metrics), "Thống kê theo khung 15 phút & Zone ROI"],
        ["Sự cố Tai nạn & Cảnh báo SOS", "Tai nạn & SOS", len(incidents), "Phân cấp Mức 1 / Mức 2 / Mức 3"],
        ["Nhật ký Phản hồi Tự động", "Nhật ký Phản hồi", len(logs), "Log Celery / Telegram CSGT / Twilio 115"],
        ["Danh sách Nguồn Video / Camera", "Danh sách Nguồn Video", len(cameras), "Video cục bộ, YouTube Live & RTSP"],
    ]

    start_row = 4
    for col_idx, h in enumerate(summary_headers, start=1):
        c = ws_sum.cell(row=start_row, column=col_idx, value=h)
        c.fill = HEADER_FILL
        c.font = HEADER_FONT
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = THIN_BORDER
    ws_sum.row_dimensions[start_row].height = 25

    for idx, r in enumerate(summary_rows, start=start_row + 1):
        ws_sum.row_dimensions[idx].height = 22
        for col_idx, val in enumerate(r, start=1):
            c = ws_sum.cell(row=idx, column=col_idx, value=val)
            c.font = BODY_FONT
            c.border = THIN_BORDER
            c.alignment = Alignment(horizontal="center" if col_idx == 3 else "left", vertical="center")
            if idx % 2 == 1:
                c.fill = ZEBRA_FILL

    ws_sum.column_dimensions["A"].width = 34
    ws_sum.column_dimensions["B"].width = 24
    ws_sum.column_dimensions["C"].width = 20
    ws_sum.column_dimensions["D"].width = 44

    # Sheet 2: Vi phạm & Biển số
    _write_styled_sheet(
        wb,
        "Vi phạm & Biển số",
        [
            "STT",
            "Mã Camera",
            "Biển số xe",
            "Loại phương tiện",
            "Trạng thái đèn",
            "Độ tin cậy OCR (%)",
            "Trạng thái duyệt",
            "Thời gian vi phạm",
            "Ảnh toàn cảnh",
            "Ảnh crop biển số",
        ],
        [
            [
                i,
                v.camera_code,
                v.license_plate,
                v.vehicle_type,
                v.light_state,
                round(v.ocr_confidence * 100, 2),
                STATUS_VI.get(v.status, v.status),
                _fmt_dt(v.occurred_at),
                v.scene_image_path or "",
                v.plate_image_path or "",
            ]
            for i, v in enumerate(violations, start=1)
        ],
    )

    # Sheet 3: Lưu lượng & Mật độ
    _write_styled_sheet(
        wb,
        "Lưu lượng & Mật độ",
        [
            "STT",
            "Mã Camera",
            "Vùng ROI",
            "Khung giờ",
            "Tổng số xe",
            "Xe máy",
            "Ô tô",
            "Xe buýt",
            "Xe tải",
            "Mật độ (%)",
            "Vận tốc TB (km/h)",
            "Mức độ mật độ",
            "Thời gian ghi nhận",
        ],
        [
            [
                i,
                m.camera_code,
                m.zone_id,
                m.bucket_label,
                m.total_vehicles,
                m.motorcycles,
                m.cars,
                m.buses,
                m.trucks,
                round(m.occupancy_percent, 1),
                round(m.avg_speed_kmh, 1),
                DENSITY_VI.get(m.density_level, m.density_level),
                _fmt_dt(m.recorded_at),
            ]
            for i, m in enumerate(metrics, start=1)
        ],
    )

    # Sheet 4: Tai nạn & SOS
    _write_styled_sheet(
        wb,
        "Tai nạn & SOS",
        [
            "STT",
            "Mã Camera",
            "Vị trí / Nút giao",
            "Tọa độ GPS",
            "Mức độ nghiêm trọng",
            "Độ tin cậy (%)",
            "ID xe liên quan",
            "Trạng thái xử lý",
            "Thời gian phát hiện",
            "Ảnh hiện trường",
        ],
        [
            [
                i,
                a.camera_code,
                a.location_name,
                f"{a.gps_lat:.4f}, {a.gps_lng:.4f}",
                SEVERITY_VI.get(a.severity_level, f"Mức {a.severity_level}"),
                round(a.confidence * 100, 1),
                a.involved_track_ids,
                STATUS_VI.get(a.status, a.status),
                _fmt_dt(a.detected_at),
                a.snapshot_path or "",
            ]
            for i, a in enumerate(incidents, start=1)
        ],
    )

    # Sheet 5: Nhật ký Phản hồi
    _write_styled_sheet(
        wb,
        "Nhật ký Phản hồi",
        [
            "STT",
            "ID Sự cố",
            "Kênh điều phối",
            "Chế độ",
            "Trạng thái",
            "Nội dung phản hồi",
            "Mã tham chiếu",
            "Thời gian",
        ],
        [
            [
                i,
                lg.incident_id or "",
                lg.channel,
                lg.mode.upper(),
                lg.status,
                lg.message,
                lg.external_ref or "",
                _fmt_dt(lg.created_at),
            ]
            for i, lg in enumerate(logs, start=1)
        ],
    )

    # Sheet 6: Danh sách Nguồn Video
    _write_styled_sheet(
        wb,
        "Danh sách Nguồn Video",
        [
            "STT",
            "Mã nguồn",
            "Tên hiển thị",
            "Loại nguồn",
            "Vị trí",
            "Tọa độ GPS",
            "FPS",
            "Đường dẫn / URL",
        ],
        [
            [
                i,
                c.code,
                c.name,
                c.source_type.upper(),
                c.location_name,
                f"{c.gps_lat:.4f}, {c.gps_lng:.4f}",
                c.fps,
                c.source,
            ]
            for i, c in enumerate(cameras, start=1)
        ],
    )

    return wb


def export_database_to_excel(output_path: str = DEFAULT_EXCEL_PATH, db: Optional[Session] = None) -> str:
    """Xuất toàn bộ dữ liệu từ SQLAlchemy ra file Excel `.xlsx` và trả về đường dẫn file."""
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    own_session = db is None
    session = db or SessionLocal()
    try:
        wb = build_excel_workbook(session)
        wb.save(output_path)
        return os.path.abspath(output_path)
    finally:
        if own_session:
            session.close()


def export_database_to_excel_bytes(db: Session) -> bytes:
    """Xuất file Excel ra bộ nhớ bytes để trả trực tiếp qua FastAPI download endpoint."""
    wb = build_excel_workbook(db)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.getvalue()


if __name__ == "__main__":
    init_db()
    db = SessionLocal()
    try:
        seed_default_data(db)
        out = export_database_to_excel(DEFAULT_EXCEL_PATH, db=db)
        print(f"Đã xuất file Excel thành công tại: {out}")
    finally:
        db.close()
