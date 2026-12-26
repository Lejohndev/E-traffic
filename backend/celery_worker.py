"""
Quản lý hàng đợi tác vụ nặng bất đồng bộ (Celery + Redis) với cơ chế tự động fallback
sang FastAPI BackgroundTasks / ThreadPool khi chưa bật Redis server (tiện lợi cho demo trên Windows).
Thuộc thư mục: backend/celery_worker.py
"""

import html as html_lib
import logging
import re
import threading
from typing import Any, Callable, Dict, Optional

try:
    from celery import Celery
except ImportError:
    Celery = None  # Cho phép chạy mượt bằng FastAPI BackgroundTasks khi chưa cài celery

from backend.database import SessionLocal
from backend.models import DispatchLog
from backend.services.telegram_notify import resolve_category_from_channel, send_telegram_alert
from backend.settings import settings

logger = logging.getLogger("etraffic.celery")

if Celery is not None:
    celery_app = Celery(
        "etraffic_worker",
        broker=settings.CELERY_BROKER_URL,
        backend=settings.CELERY_RESULT_BACKEND,
    )
    celery_app.conf.update(
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="Asia/Ho_Chi_Minh",
        enable_utc=True,
        broker_connection_retry_on_startup=False,
    )
else:
    celery_app = None


def _task_decorator(name: str):
    """Decorator tương thích cả khi đã cài Celery lẫn khi chạy chế độ fallback không cần Celery."""
    if celery_app is not None:
        return celery_app.task(name=name)

    def _wrapper(fn: Callable[..., Any]) -> Callable[..., Any]:
        fn.run = fn  # type: ignore[attr-defined]
        return fn

    return _wrapper


def is_redis_available() -> bool:
    """Kiểm tra nhanh Celery + Redis Broker có sẵn sàng hay không (timeout 0.5s)."""
    if not settings.USE_CELERY or celery_app is None:
        return False
    try:
        import redis

        r = redis.from_url(settings.CELERY_BROKER_URL, socket_connect_timeout=0.5, socket_timeout=0.5)
        r.ping()
        return True
    except Exception:
        return False


def _strip_html(text: str) -> str:
    clean = re.sub(r"<[^>]+>", "", text or "")
    clean = html_lib.unescape(clean)
    clean = re.sub(r"\s*\n+\s*", " · ", clean)
    return re.sub(r"\s{2,}", " ", clean).strip()


def _save_dispatch_log(
    channel: str,
    message: str,
    status: str,
    mode: str,
    incident_id: Optional[int] = None,
    external_ref: Optional[str] = None,
) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        log = DispatchLog(
            incident_id=incident_id,
            channel=channel,
            message=_strip_html(message),
            status=status,
            mode=mode,
            external_ref=external_ref,
        )
        db.add(log)
        db.commit()
        db.refresh(log)
        return {
            "id": log.id,
            "channel": log.channel,
            "message": log.message,
            "status": log.status,
            "mode": log.mode,
            "created_at": log.created_at.isoformat(),
        }
    finally:
        db.close()


# -------------------- CELERY TASKS --------------------

@_task_decorator(name="etraffic.dispatch_telegram_alert")
def task_dispatch_telegram_alert(
    incident_id: Optional[int],
    text: str,
    image_path: Optional[str] = None,
    channel: str = "TELEGRAM_CSGT",
) -> Dict[str, Any]:
    """Tác vụ bất đồng bộ: Gửi ảnh/cảnh báo tới đúng Bot Telegram của từng phân hệ & lưu DispatchLog."""
    category = resolve_category_from_channel(channel)
    res = send_telegram_alert(text=text, image_path=image_path, category=category)
    return _save_dispatch_log(
        channel=channel,
        message=res["message"],
        status=res["status"],
        mode=res["mode"],
        incident_id=incident_id,
        external_ref=res.get("external_ref"),
    )


def dispatch_async_task(
    celery_task: Any,
    background_tasks: Optional[Any] = None,
    *args: Any,
    **kwargs: Any,
) -> str:
    """
    Bộ điều phối thông minh:
    - Nếu Redis + Celery sẵn sàng -> gửi vào Celery queue (.delay).
    - Nếu Redis chưa bật -> tự động fallback sang FastAPI BackgroundTasks (hoặc daemon Thread).
    """
    if is_redis_available():
        try:
            async_res = celery_task.delay(*args, **kwargs)
            return f"celery:{async_res.id}"
        except Exception as exc:
            logger.warning("Celery enqueue failed, falling back to BackgroundTasks: %s", exc)

    fn: Callable[..., Any] = celery_task.run
    if background_tasks is not None:
        background_tasks.add_task(fn, *args, **kwargs)
        return "background_tasks"

    t = threading.Thread(target=fn, args=args, kwargs=kwargs, daemon=True)
    t.start()
    return "thread_fallback"
