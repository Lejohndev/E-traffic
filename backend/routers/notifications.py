"""
Router cấu hình & kiểm thử 3 Bot Telegram độc lập cho 3 loại cảnh báo:
- `congestion`: Lưu lượng & Mật độ xe cao / cực kì cao
- `violations`: Vi phạm vượt đèn đỏ & Biển số
- `accidents` : Tai nạn giao thông & SOS 115
Thuộc thư mục: backend/routers/notifications.py
"""

from datetime import datetime
from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter
from pydantic import BaseModel

from backend.services.telegram_notify import (
    TELEGRAM_CHANNELS_META,
    detect_telegram_chat_id,
    get_telegram_config,
    send_telegram_alert,
    update_telegram_config,
)

router = APIRouter(prefix="/api/notifications/telegram", tags=["Telegram Notifications"])

TelegramCategory = Literal["congestion", "violations", "accidents"]


class TelegramConfigUpdate(BaseModel):
    category: TelegramCategory = "congestion"
    bot_token: Optional[str] = None
    chat_id: Optional[str] = None
    enabled: Optional[bool] = None


class TelegramDetectRequest(BaseModel):
    category: TelegramCategory = "congestion"
    bot_token: Optional[str] = None


class TelegramTestRequest(BaseModel):
    category: TelegramCategory = "congestion"
    message: Optional[str] = None


@router.get("/config")
def get_config() -> Dict[str, Any]:
    """Lấy trạng thái cấu hình của cả 3 Bot Telegram."""
    return get_telegram_config()


@router.put("/config")
def save_config(payload: TelegramConfigUpdate) -> Dict[str, Any]:
    """Lưu cấu hình Bot Token, Chat ID và công tắc cho đúng phân hệ `category`."""
    return update_telegram_config(
        category=payload.category,
        bot_token=payload.bot_token,
        chat_id=payload.chat_id,
        enabled=payload.enabled,
    )


@router.post("/detect-chat-id")
def detect_chat(payload: TelegramDetectRequest) -> Dict[str, Any]:
    """Tự động dò Chat ID của tài khoản Telegram vừa nhắn /start cho Bot của `category`."""
    return detect_telegram_chat_id(payload.bot_token, category=payload.category)


@router.post("/test")
def send_test(payload: TelegramTestRequest) -> Dict[str, Any]:
    """Gửi tin nhắn kiểm thử ngay lập tức tới đúng Bot & Tài khoản Telegram của `category`."""
    now_str = datetime.now().strftime("%H:%M:%S %d/%m/%Y")
    label = TELEGRAM_CHANNELS_META[payload.category]["label"]
    msg = (
        payload.message.strip()
        if payload.message and payload.message.strip()
        else (
            f"✅ <b>KẾT NỐI THÀNH CÔNG — e-Traffic AI</b>\n"
            f"• <b>Kênh nhận cảnh báo:</b> {label}\n"
            f"• <b>Trạng thái:</b> Đã sẵn sàng nhận thông báo tự động từ hệ thống.\n"
            f"• <b>Thời gian kiểm thử:</b> {now_str}"
        )
    )
    return send_telegram_alert(msg, category=payload.category)
