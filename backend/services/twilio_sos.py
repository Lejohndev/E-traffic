"""
Tích hợp API Twilio gọi cấp cứu 115 (Text-to-Speech tiếng Việt) khi xác nhận tai nạn nghiêm trọng.
Tự động chuyển sang chế độ Mock/Demo (ghi log thành công, không tốn phí) khi chưa cấu hình key trong .env.
Thuộc thư mục: backend/services/twilio_sos.py
"""

import logging
import uuid
from typing import Any, Dict, Optional

from backend.settings import settings

logger = logging.getLogger("etraffic.twilio")

SEVERITY_LABELS = {
    1: "Mức 1 - Nhẹ",
    2: "Mức 2 - Trung bình",
    3: "Mức 3 - Nghiêm trọng",
}


def build_sos_twiml(location_name: str, gps_lat: float, gps_lng: float, severity_level: int) -> str:
    """Tạo nội dung TwiML Text-to-Speech tiếng Việt cho cuộc gọi khẩn cấp 115."""
    sev_text = SEVERITY_LABELS.get(severity_level, f"Mức {severity_level}")
    message = (
        f"Cảnh báo khẩn cấp từ hệ thống giám sát giao thông e-Traffic AI. "
        f"Phát hiện tai nạn giao thông {sev_text} tại {location_name}. "
        f"Tọa độ GPS: {gps_lat:.4f} vĩ độ Bắc, {gps_lng:.4f} kinh độ Đông. "
        f"Đề nghị điều động xe cấp cứu 115 ngay lập tức."
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f'<Say voice="Google.vi-VN-Standard-A" language="vi-VN">{message}</Say>'
        '<Pause length="1"/>'
        f'<Say voice="Google.vi-VN-Standard-A" language="vi-VN">{message}</Say>'
        "</Response>"
    )


def place_emergency_115_call(
    location_name: str,
    gps_lat: float,
    gps_lng: float,
    severity_level: int = 3,
    to_number: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Thực hiện cuộc gọi tự động Text-to-Speech tới 115 qua Twilio.
    Nếu chưa điền TWILIO_* trong .env -> tự động chạy chế độ Mock/Demo.
    """
    target_number = to_number or settings.EMERGENCY_TO_NUMBER or "115"
    twiml = build_sos_twiml(location_name, gps_lat, gps_lng, severity_level)

    if not settings.twilio_configured:
        mock_sid = f"CA_MOCK_{uuid.uuid4().hex[:12].upper()}"
        logger.info("[TWILIO MOCK] Simulated TTS call to %s at %s (SID=%s)", target_number, location_name, mock_sid)
        return {
            "ok": True,
            "mode": "mock",
            "status": "connected",
            "external_ref": mock_sid,
            "message": f"Đã thực hiện cuộc gọi tự động (Text-to-Speech) tới 115 tại {location_name} — Trạng thái: Đã kết nối (Chế độ Demo/Mock).",
        }

    try:
        from twilio.rest import Client

        client = Client(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
        call = client.calls.create(
            twiml=twiml,
            to=target_number,
            from_=settings.TWILIO_FROM_NUMBER,
        )
        return {
            "ok": True,
            "mode": "live",
            "status": "connected",
            "external_ref": call.sid,
            "message": f"Đã thực hiện cuộc gọi tự động (Text-to-Speech) tới {target_number} — Trạng thái: Đã kết nối (SID: {call.sid}).",
        }
    except Exception as exc:
        logger.exception("Twilio SOS call failed: %s", exc)
        return {
            "ok": False,
            "mode": "live",
            "status": "failed",
            "external_ref": None,
            "message": f"Lỗi gọi Twilio tới {target_number}: {exc}",
        }
