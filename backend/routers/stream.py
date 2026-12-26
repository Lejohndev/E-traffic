"""
Router điều khiển luồng Video AI Live và phát MJPEG Stream lên Frontend React/Electron.
Thuộc thư mục: backend/routers/stream.py
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import Camera
from backend.schemas import StreamStartRequest, StreamStatusOut
from backend.services.stream_manager import stream_manager

router = APIRouter(prefix="/api/stream", tags=["Live Video Stream (MJPEG)"])


@router.get("/status", response_model=StreamStatusOut)
def get_stream_status():
    """Trả về trạng thái luồng AI hiện tại (FPS, phân hệ đang chạy, nguồn đầu vào, Overlay)."""
    return stream_manager.get_status()


@router.post("/start", response_model=StreamStatusOut)
def start_stream(payload: StreamStartRequest, db: Session = Depends(get_db)):
    """Khởi động hoặc chuyển đổi phân hệ AI (`overview`, `traffic_flow`, `violations`, `accident_sos`)."""
    import os

    resolved_source = payload.source
    cam_code = payload.camera_code or "cam_nga_tu_a"
    resolved_location = (payload.location_name or "").strip()

    cam = None
    if resolved_source:
        abs_src = os.path.abspath(resolved_source) if os.path.exists(resolved_source) else resolved_source
        cam = db.query(Camera).filter(Camera.source == abs_src).first() or db.query(Camera).filter(Camera.source == resolved_source).first()
    if cam is None:
        cam = db.query(Camera).filter(Camera.code == cam_code).first()

    if not resolved_source:
        if not cam:
            raise HTTPException(status_code=404, detail=f"Không tìm thấy camera '{cam_code}'.")
        resolved_source = cam.source

    if not resolved_location and cam and cam.location_name:
        resolved_location = cam.location_name

    return stream_manager.start(
        source=resolved_source,
        mode=payload.mode,
        camera_code=cam.code if cam else cam_code,
        location_name=resolved_location or None,
        conf_threshold=payload.conf_threshold,
        allow_right_turn=payload.allow_right_turn,
        loop_video=payload.loop_video,
        skip_frames=payload.skip_frames,
        youtube_max_height=payload.youtube_max_height,
    )


@router.post("/pause", response_model=StreamStatusOut)
def pause_stream():
    """Tạm dừng khung hình video hiện tại."""
    return stream_manager.pause()


@router.post("/resume", response_model=StreamStatusOut)
def resume_stream():
    """Tiếp tục phát video sau khi tạm dừng."""
    return stream_manager.resume()


@router.post("/stop", response_model=StreamStatusOut)
def stop_stream(next_mode: str | None = None):
    """Dừng luồng AI đang chạy và chuyển trạng thái chờ sang phân hệ `next_mode` (nếu có)."""
    return stream_manager.stop(next_mode=next_mode)


@router.get("/video")
async def stream_video_mjpeg(request: Request):
    """
    Endpoint phát Video Live kèm đầy đủ lớp nhận diện AI theo giao thức MJPEG (async + Content-Length).
    """
    return StreamingResponse(
        stream_manager.mjpeg_async_generator(request),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/frame")
def get_single_frame():
    """Trả về 1 ảnh JPEG khung hình nhận diện mới nhất (dùng cho snapshot hoặc fallback)."""
    return Response(
        content=stream_manager.get_current_jpeg(),
        media_type="image/jpeg",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )
