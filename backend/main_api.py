"""
API Server chính (FastAPI) cho hệ thống giám sát giao thông thông minh e-Traffic AI.
Kết nối trực tiếp với tầng Core (`core/detection`, `core/analytics`, `core/event_handlers`),
phát luồng Video Live MJPEG, đẩy dữ liệu Telemetry qua WebSocket và điều phối cảnh báo SOS (Twilio/Telegram).

Chạy server từ thư mục `Core/`:
    uvicorn backend.main_api:app --host 0.0.0.0 --port 8000 --reload
"""

import asyncio
import logging
import os
import sys
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Dict

from fastapi import Depends, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

# Đảm bảo import chuẩn từ thư mục gốc Core
BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
CORE_DIR = os.path.dirname(BACKEND_DIR)
if CORE_DIR not in sys.path:
    sys.path.insert(0, CORE_DIR)

from backend.celery_worker import is_redis_available
from backend.database import SessionLocal, get_db, init_db
from backend.routers import cameras, emergency, notifications, overview, stream, traffic, violations
from backend.services.csv_sync import seed_default_data
from backend.services.excel_export import export_database_to_excel_bytes
from backend.services.stream_manager import stream_manager
from backend.settings import settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("etraffic.api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Khởi tạo SQLite DB, đồng bộ CSV bằng chứng vi phạm từ Core và dọn dẹp luồng khi tắt server."""
    init_db()
    db = SessionLocal()
    try:
        seed_default_data(db)
    finally:
        db.close()

    logger.info(
        "e-Traffic AI Backend started | DB=%s | Redis=%s | Telegram=%s",
        settings.DATABASE_URL,
        "ONLINE" if is_redis_available() else "FALLBACK(BackgroundTasks)",
        "LIVE" if settings.telegram_configured else "MOCK",
    )
    yield
    stream_manager.stop()
    logger.info("e-Traffic AI Backend stopped cleanly.")


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description=(
        "Backend API cho hệ thống giám sát giao thông thông minh e-Traffic AI "
        "(YOLO26 + ByteTrack + PaddleOCR + RF-DETR + Telegram Bot)."
    ),
    lifespan=lifespan,
)

# CORS mở cho React Dev Server (localhost:5173/3000) & Electron Desktop App
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount StaticFiles phục vụ ảnh bằng chứng vi phạm & ảnh hiện trường tai nạn
app.mount("/static/violations", StaticFiles(directory=settings.EVIDENCE_DIR), name="static_violations")
app.mount("/static/accidents", StaticFiles(directory=settings.ACCIDENT_EVIDENCE_DIR), name="static_accidents")

# Đăng ký 6 nhóm Routers tương ứng Sidebar + 4 màn hình Dashboard
app.include_router(cameras.router)
app.include_router(stream.router)
app.include_router(overview.router)
app.include_router(traffic.router)
app.include_router(violations.router)
app.include_router(emergency.router)
app.include_router(notifications.router)


@app.get("/api/health", tags=["System"])
def health_check() -> Dict[str, Any]:
    """Kiểm tra trạng thái Server, Database, Redis/Celery và chế độ Telegram."""
    return {
        "status": "online",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "stream_running": stream_manager.running,
        "stream_fps": round(stream_manager.fps, 1),
        "redis_celery": "connected" if is_redis_available() else "fallback_background_tasks",
        "telegram_mode": "live" if settings.telegram_configured else "mock",
    }


@app.get("/api/export/excel", tags=["System"])
def download_excel_report(db: Session = Depends(get_db)):
    """Xuất toàn bộ 5 bảng dữ liệu SQLAlchemy thành 1 file Excel (.xlsx) gồm 6 sheet chuẩn báo cáo."""
    excel_bytes = export_database_to_excel_bytes(db)
    filename = f"etraffic_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    return StreamingResponse(
        iter([excel_bytes]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.websocket("/ws/video")
async def websocket_video(websocket: WebSocket):
    """
    Binary WebSocket phát trực tiếp khung hình JPEG nhận diện AI (chống nghẽn socket MJPEG khi đổi nhiều video).
    Chỉ gửi frame khi `frame_seq` thay đổi hoặc mỗi 0.5s khi ở trạng thái chờ.
    """
    await websocket.accept()
    last_seq = -1
    idle_ticks = 0
    try:
        while True:
            seq, jpeg_bytes = stream_manager.get_current_jpeg_with_seq()
            if seq != last_seq or idle_ticks >= 15:
                await websocket.send_bytes(jpeg_bytes)
                last_seq = seq
                idle_ticks = 0
            else:
                idle_ticks += 1
            await asyncio.sleep(0.033)
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.debug("WebSocket video closed: %s", exc)


@app.websocket("/ws/telemetry")
async def websocket_telemetry(websocket: WebSocket):
    """
    WebSocket đẩy dữ liệu thời gian thực (mỗi 0.5s) lên giao diện React/Electron:
    - FPS, số lượng xe từng loại, mật độ %, vận tốc TB, trạng thái đèn tín hiệu
    - Live Event Feed mới nhất
    - Trạng thái cảnh báo tai nạn SOS
    """
    await websocket.accept()
    try:
        while True:
            await websocket.send_json(stream_manager.get_snapshot())
            await asyncio.sleep(0.5)
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        logger.debug("WebSocket telemetry closed: %s", exc)


# Serve bản build Frontend (frontend/dist) khi chạy qua Electron hoặc chế độ Production
FRONTEND_DIST_DIR = os.path.abspath(
    os.environ.get("ETRAFFIC_FRONTEND_DIST", os.path.join(CORE_DIR, "frontend", "dist"))
)
FRONTEND_ASSETS_DIR = os.path.join(FRONTEND_DIST_DIR, "assets")
if os.path.isdir(FRONTEND_ASSETS_DIR):
    app.mount("/assets", StaticFiles(directory=FRONTEND_ASSETS_DIR), name="frontend_assets")


@app.get("/{full_path:path}", include_in_schema=False)
def serve_frontend_spa(full_path: str):
    """Phục vụ tệp tĩnh trong frontend/dist và fallback về index.html cho SPA React."""
    if full_path.startswith(("api/", "static/", "ws/")) or full_path in ("api", "static", "ws"):
        raise HTTPException(status_code=404, detail="Not Found")

    index_file = os.path.join(FRONTEND_DIST_DIR, "index.html")
    if not os.path.isfile(index_file):
        raise HTTPException(
            status_code=404,
            detail="Frontend build (frontend/dist) chưa tồn tại. Hãy chạy `npm run build` trong thư mục frontend.",
        )

    if full_path:
        candidate = os.path.abspath(os.path.join(FRONTEND_DIST_DIR, full_path))
        if candidate.startswith(FRONTEND_DIST_DIR + os.sep) and os.path.isfile(candidate):
            return FileResponse(candidate)

    return FileResponse(index_file)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "backend.main_api:app",
        host=settings.API_HOST,
        port=settings.API_PORT,
        reload=True,
    )
