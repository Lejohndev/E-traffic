"""
Dịch vụ gửi cảnh báo, ảnh hiện trường & thông báo phân luồng tới 3 Bot / 3 tài khoản Telegram riêng biệt:
1. `congestion` (Lưu lượng & Mật độ xe cao / cực kì cao) -> TELEGRAM_FLOW_BOT_TOKEN / TELEGRAM_FLOW_CHAT_ID
2. `violations` (Vi phạm vượt đèn đỏ & Biển số)           -> TELEGRAM_VIOLATION_BOT_TOKEN / TELEGRAM_VIOLATION_CHAT_ID
3. `accidents`  (Tai nạn giao thông & SOS 115)           -> TELEGRAM_ACCIDENT_BOT_TOKEN / TELEGRAM_ACCIDENT_CHAT_ID

Hỗ trợ cấu hình trực tiếp từ giao diện Web (lưu bền vững vào `Core/.env` + áp dụng tức thì),
tự động dò Chat ID từng Bot qua `getUpdates`, và tự động fallback Demo/Mock khi Bot chưa cấu hình.
Thuộc thư mục: backend/services/telegram_notify.py
"""

import html
import logging
import os
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

from backend.settings import CORE_DIR, settings

logger = logging.getLogger("etraffic.telegram")

_ENV_PATH = Path(CORE_DIR) / ".env"
_cfg_lock = threading.Lock()

# Ánh xạ 3 loại cảnh báo -> tên biến môi trường & tên hiển thị
TELEGRAM_CHANNELS_META: Dict[str, Dict[str, str]] = {
    "congestion": {
        "label": "Lưu lượng & Mật độ xe",
        "token_attr": "TELEGRAM_FLOW_BOT_TOKEN",
        "chat_attr": "TELEGRAM_FLOW_CHAT_ID",
    },
    "violations": {
        "label": "Vi phạm Vượt đèn đỏ & Biển số",
        "token_attr": "TELEGRAM_VIOLATION_BOT_TOKEN",
        "chat_attr": "TELEGRAM_VIOLATION_CHAT_ID",
    },
    "accidents": {
        "label": "Tai nạn giao thông & Cảnh báo khẩn",
        "token_attr": "TELEGRAM_ACCIDENT_BOT_TOKEN",
        "chat_attr": "TELEGRAM_ACCIDENT_CHAT_ID",
    },
}

# Công tắc bật/tắt tự động gửi Telegram riêng cho từng phân hệ AI
_channel_enabled: Dict[str, bool] = {
    "congestion": True,
    "violations": True,
    "accidents": True,
}


def resolve_category_from_channel(channel: str) -> str:
    """Chuyển đổi tên channel log (`TELEGRAM_FLOW`, `TELEGRAM_VIOLATION`, `TELEGRAM_CSGT`, `REROUTE_ALERT`) sang category."""
    ch = (channel or "").upper()
    if "FLOW" in ch or "REROUTE" in ch or "CONGESTION" in ch:
        return "congestion"
    if "VIOLATION" in ch or "RED_LIGHT" in ch or "LPR" in ch:
        return "violations"
    return "accidents"


def _mask_token(token: str) -> str:
    if not token:
        return ""
    if len(token) <= 12:
        return "*" * len(token)
    return f"{token[:6]}...{token[-6:]}"


def _persist_env_values(updates: Dict[str, str]) -> None:
    """Cập nhật hoặc thêm mới các biến cấu hình vào file `Core/.env` mà không làm mất biến cũ."""
    lines: List[str] = []
    if _ENV_PATH.exists():
        lines = _ENV_PATH.read_text(encoding="utf-8").splitlines()
    elif (Path(CORE_DIR) / ".env.example").exists():
        lines = (Path(CORE_DIR) / ".env.example").read_text(encoding="utf-8").splitlines()

    handled = set()
    new_lines: List[str] = []
    for line in lines:
        stripped = line.strip()
        replaced = False
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k = stripped.split("=", 1)[0].strip()
            if k in updates:
                new_lines.append(f"{k}={updates[k]}")
                handled.add(k)
                replaced = True
        if not replaced:
            new_lines.append(line)

    for k, v in updates.items():
        if k not in handled:
            new_lines.append(f"{k}={v}")

    _ENV_PATH.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def _get_channel_credentials(category: str) -> Tuple[str, str]:
    """Lấy (bot_token, chat_id) riêng của category; chỉ fallback sang legacy nếu chưa cấu hình riêng."""
    meta = TELEGRAM_CHANNELS_META.get(category)
    if meta:
        tok = (getattr(settings, meta["token_attr"], "") or "").strip()
        cid = (getattr(settings, meta["chat_attr"], "") or "").strip()
        if tok and cid:
            return tok, cid
        # Fallback về cấu hình chung cũ nếu người dùng đã điền TELEGRAM_BOT_TOKEN/CHAT_ID trước đó
        leg_tok = (settings.TELEGRAM_BOT_TOKEN or "").strip()
        leg_cid = (settings.TELEGRAM_CHAT_ID or "").strip()
        return tok or leg_tok, cid or leg_cid
    return (settings.TELEGRAM_BOT_TOKEN or "").strip(), (settings.TELEGRAM_CHAT_ID or "").strip()


def get_telegram_config() -> Dict[str, Any]:
    """Trả về cấu hình đầy đủ của cả 3 Bot Telegram (ẩn bớt token để an toàn)."""
    with _cfg_lock:
        channels: Dict[str, Any] = {}
        configured_count = 0
        for cat, meta in TELEGRAM_CHANNELS_META.items():
            raw_tok = (getattr(settings, meta["token_attr"], "") or "").strip()
            raw_cid = (getattr(settings, meta["chat_attr"], "") or "").strip()
            eff_tok, eff_cid = _get_channel_credentials(cat)
            is_conf = bool(eff_tok and eff_cid)
            if is_conf:
                configured_count += 1
            channels[cat] = {
                "category": cat,
                "label": meta["label"],
                "configured": is_conf,
                "using_legacy_fallback": bool(is_conf and not (raw_tok and raw_cid)),
                "mode": "live" if is_conf else "mock",
                "has_bot_token": bool(raw_tok or eff_tok),
                "bot_token_masked": _mask_token(raw_tok or eff_tok),
                "chat_id": raw_cid or eff_cid,
                "enabled": bool(_channel_enabled.get(cat, True)),
            }

        return {
            "configured": configured_count > 0,
            "configured_count": configured_count,
            "total_channels": len(TELEGRAM_CHANNELS_META),
            "mode": "live" if configured_count > 0 else "mock",
            "channels": channels,
        }


def update_telegram_config(
    category: str = "congestion",
    bot_token: Optional[str] = None,
    chat_id: Optional[str] = None,
    enabled: Optional[bool] = None,
) -> Dict[str, Any]:
    """Cập nhật trực tiếp cấu hình Bot Token, Chat ID và công tắc cho 1 trong 3 loại cảnh báo."""
    if category not in TELEGRAM_CHANNELS_META:
        category = "congestion"
    meta = TELEGRAM_CHANNELS_META[category]

    with _cfg_lock:
        env_updates: Dict[str, str] = {}
        if bot_token is not None and bot_token.strip() and "..." not in bot_token:
            clean_tok = bot_token.strip()
            setattr(settings, meta["token_attr"], clean_tok)
            env_updates[meta["token_attr"]] = clean_tok
        if chat_id is not None:
            clean_cid = chat_id.strip()
            setattr(settings, meta["chat_attr"], clean_cid)
            env_updates[meta["chat_attr"]] = clean_cid
        if enabled is not None:
            _channel_enabled[category] = bool(enabled)

        if env_updates:
            try:
                _persist_env_values(env_updates)
            except Exception as exc:
                logger.warning("Could not persist .env: %s", exc)

    return get_telegram_config()


def should_notify_telegram(stream_kind: str) -> bool:
    """Kiểm tra phân hệ (`congestion` | `violations` | `accidents`) có đang bật gửi Telegram không."""
    with _cfg_lock:
        return bool(_channel_enabled.get(stream_kind, True))


def detect_telegram_chat_id(bot_token: Optional[str] = None, category: str = "congestion") -> Dict[str, Any]:
    """
    Gọi Telegram `getUpdates` để tự động lấy `chat_id` của tài khoản / nhóm vừa nhắn `/start` cho Bot tương ứng.
    """
    token = (bot_token or "").strip()
    if not token or "..." in token:
        eff_tok, _ = _get_channel_credentials(category)
        token = eff_tok
    if not token:
        return {"ok": False, "error": "Vui lòng nhập Bot Token từ @BotFather cho kênh này trước."}

    try:
        resp = requests.get(
            f"https://api.telegram.org/bot{token}/getUpdates",
            params={"limit": 20, "timeout": 3},
            timeout=8,
        )
        data = resp.json()
        if not data.get("ok"):
            return {"ok": False, "error": data.get("description") or "Bot Token không hợp lệ."}

        chats: List[Dict[str, str]] = []
        seen = set()
        for upd in reversed(data.get("result") or []):
            msg = upd.get("message") or upd.get("channel_post") or upd.get("my_chat_member", {})
            chat = msg.get("chat") if isinstance(msg, dict) else None
            if not chat or "id" not in chat:
                continue
            cid = str(chat["id"])
            if cid in seen:
                continue
            seen.add(cid)
            label = (
                chat.get("title")
                or " ".join(p for p in [chat.get("first_name"), chat.get("last_name")] if p)
                or chat.get("username")
                or cid
            )
            chats.append({
                "chat_id": cid,
                "type": str(chat.get("type", "private")),
                "label": str(label),
                "username": str(chat.get("username") or ""),
            })

        if not chats:
            return {
                "ok": False,
                "error": "Chưa thấy tin nhắn nào tới Bot này. Hãy mở Telegram, nhắn /start cho Bot rồi bấm thử lại.",
            }
        return {"ok": True, "latest_chat_id": chats[0]["chat_id"], "chats": chats}
    except Exception as exc:
        return {"ok": False, "error": f"Lỗi kết nối Telegram API: {exc}"}


# -------------------- HTML ALERT TEMPLATES --------------------


def format_congestion_alert(
    level_label: str,
    lanes: str,
    location_name: str,
    pcu_score: float,
    threshold: int,
    vehicle_count: int,
    window_seconds: int,
) -> str:
    now_str = datetime.now().strftime("%H:%M:%S %d/%m/%Y")
    icon = "🔴" if "cực kì cao" in level_label.lower() else "🟡"
    return (
        f"{icon} <b>CẢNH BÁO {html.escape(level_label.upper())}</b>\n"
        f"• <b>Địa chỉ:</b> {html.escape(location_name)}\n"
        f"• <b>Làn đường:</b> {html.escape(lanes)}\n"
        f"• <b>Tải trọng:</b> <code>{pcu_score:.1f} / {threshold} PCU</code> ({vehicle_count} xe / {window_seconds}s)\n"
        f"• <b>Thời gian:</b> {now_str}\n"
        f"<i>Hệ thống giám sát giao thông e-Traffic AI</i>"
    )


def format_violation_alert(
    license_plate: str,
    vehicle_type: str,
    ocr_confidence: float,
    location_name: str,
) -> str:
    now_str = datetime.now().strftime("%H:%M:%S %d/%m/%Y")
    return (
        f"🚦 <b>VI PHẠM VƯỢT ĐÈN ĐỎ</b>\n"
        f"• <b>Biển số:</b> <code>{html.escape(license_plate)}</code>\n"
        f"• <b>Loại xe:</b> {html.escape(vehicle_type)}\n"
        f"• <b>Độ tin cậy OCR:</b> {round(ocr_confidence * 100, 1)}%\n"
        f"• <b>Địa chỉ:</b> {html.escape(location_name)}\n"
        f"• <b>Thời gian:</b> {now_str}\n"
        f"<i>Hệ thống giám sát giao thông e-Traffic AI</i>"
    )


def format_accident_alert(location_name: str, confidence: float = 0.0) -> str:
    now_str = datetime.now().strftime("%H:%M:%S %d/%m/%Y")
    return (
        f"🚨 <b>CẢNH BÁO TAI NẠN GIAO THÔNG KHẨN CẤP</b>\n"
        f"• <b>Địa chỉ:</b> {html.escape(location_name)}\n"
        f"• <b>Thời gian:</b> {now_str}\n"
        f"• <b>Hành động:</b> Đã gửi cảnh báo khẩn cấp kèm ảnh hiện trường rõ nhất.\n"
        f"<i>Hệ thống giám sát giao thông e-Traffic AI</i>"
    )


# -------------------- SENDER --------------------


def send_telegram_alert(
    text: str,
    image_path: Optional[str] = None,
    chat_id: Optional[str] = None,
    bot_token: Optional[str] = None,
    category: str = "accidents",
) -> Dict[str, Any]:
    """
    Gửi tin nhắn hoặc ảnh hiện trường tới đúng Bot & Tài khoản Telegram của phân hệ `category`
    (`congestion` | `violations` | `accidents`).
    """
    eff_tok, eff_cid = _get_channel_credentials(category)
    token = (bot_token or eff_tok or "").strip()
    target_chat = (chat_id or eff_cid or "").strip()

    if not (token and target_chat):
        mock_id = f"TG_MOCK_{uuid.uuid4().hex[:10].upper()}"
        logger.info("[TELEGRAM MOCK · %s] %s (image=%s)", category, text, image_path)
        return {
            "ok": True,
            "mode": "mock",
            "status": "success",
            "external_ref": mock_id,
            "message": f"{text} (Chế độ Demo/Mock — chưa cấu hình Bot cho mục {category}).",
        }

    base_url = f"https://api.telegram.org/bot{token}"
    try:
        if image_path and os.path.exists(image_path):
            with open(image_path, "rb") as photo_file:
                resp = requests.post(
                    f"{base_url}/sendPhoto",
                    data={"chat_id": target_chat, "caption": text[:1024], "parse_mode": "HTML"},
                    files={"photo": photo_file},
                    timeout=12,
                )
        else:
            resp = requests.post(
                f"{base_url}/sendMessage",
                json={"chat_id": target_chat, "text": text, "parse_mode": "HTML"},
                timeout=12,
            )

        payload = resp.json()
        if not resp.ok or not payload.get("ok"):
            err_desc = payload.get("description") or f"HTTP {resp.status_code}"
            low = err_desc.lower()
            if "chat not found" in low or "bot can't initiate conversation" in low:
                err_desc = (
                    f"{err_desc} — Tài khoản/nhóm ({target_chat}) chưa bấm /start với Bot này. "
                    "Hãy mở Telegram, tìm đúng Bot và bấm Start (/start) trước khi gửi!"
                )
            elif "unauthorized" in low:
                err_desc = f"{err_desc} — Bot Token không hợp lệ hoặc đã bị thu hồi trên @BotFather."
            raise RuntimeError(err_desc)

        msg_id = str(payload.get("result", {}).get("message_id", ""))
        return {
            "ok": True,
            "mode": "live",
            "status": "success",
            "external_ref": msg_id,
            "message": text,
        }
    except Exception as exc:
        logger.exception("Telegram alert failed (%s): %s", category, exc)
        return {
            "ok": False,
            "mode": "live",
            "status": "failed",
            "external_ref": None,
            "message": f"Lỗi gửi Telegram ({category}): {exc}",
        }
