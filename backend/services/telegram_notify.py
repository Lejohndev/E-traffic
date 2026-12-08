"""
Dịch vụ gửi cảnh báo, ảnh hiện trường & thông báo phân luồng tới nhóm Telegram CSGT.
Tự động chuyển sang chế độ Mock/Demo khi chưa cấu hình TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID trong .env.
Thuộc thư mục: backend/services/telegram_notify.py
"""

import logging
import os
import uuid
from typing import Any, Dict, Optional

import requests

from backend.settings import settings

logger = logging.getLogger("etraffic.telegram")


def send_telegram_alert(
    text: str,
    image_path: Optional[str] = None,
    chat_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Gửi tin nhắn hoặc ảnh hiện trường kèm chú thích tới nhóm Telegram CSGT.
    Trả về dict kết quả chuẩn hóa để ghi vào bảng DispatchLog.
    """
    target_chat = chat_id or settings.TELEGRAM_CHAT_ID

    if not settings.telegram_configured:
        mock_id = f"TG_MOCK_{uuid.uuid4().hex[:10].upper()}"
        logger.info("[TELEGRAM MOCK] %s (image=%s)", text, image_path)
        return {
            "ok": True,
            "mode": "mock",
            "status": "success",
            "external_ref": mock_id,
            "message": f"{text} (Chế độ Demo/Mock).",
        }

    base_url = f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}"
    try:
        if image_path and os.path.exists(image_path):
            with open(image_path, "rb") as photo_file:
                resp = requests.post(
                    f"{base_url}/sendPhoto",
                    data={"chat_id": target_chat, "caption": text, "parse_mode": "HTML"},
                    files={"photo": photo_file},
                    timeout=10,
                )
        else:
            resp = requests.post(
                f"{base_url}/sendMessage",
                json={"chat_id": target_chat, "text": text, "parse_mode": "HTML"},
                timeout=10,
            )

        resp.raise_for_status()
        payload = resp.json()
        msg_id = str(payload.get("result", {}).get("message_id", ""))
        return {
            "ok": True,
            "mode": "live",
            "status": "success",
            "external_ref": msg_id,
            "message": text,
        }
    except Exception as exc:
        logger.exception("Telegram alert failed: %s", exc)
        return {
            "ok": False,
            "mode": "live",
            "status": "failed",
            "external_ref": None,
            "message": f"Lỗi gửi Telegram CSGT: {exc}",
        }
