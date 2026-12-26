"""
Router quản lý Camera RTSP/Webcam, Upload Video kiểm thử, công tắc Overlay & cấu hình ROI / Vạch đèn đỏ.
Thuộc thư mục: backend/routers/cameras.py
"""

import base64
import json
import os
import shutil
from datetime import datetime
from typing import Any, Dict, List, Optional

import cv2
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import Camera
from backend.schemas import (
    CameraCreate,
    CameraOut,
    LocalVideoItem,
    OverlaySettings,
    RedLightLinePayload,
    ROIConfigPayload,
    YouTubeSourceRequest,
)
from backend.services.stream_manager import stream_manager
from backend.settings import CORE_DIR, settings
from utils.config import PROJECT_ROOT
from utils.video_stream import is_youtube_url, resolve_youtube_stream_url

router = APIRouter(prefix="/api/cameras", tags=["Cameras & Input Selector"])


@router.get("", response_model=List[CameraOut])
def list_cameras(db: Session = Depends(get_db)):
    """Lấy danh sách Camera RTSP / Tuyến đường / Video kiểm thử cho Left Sidebar."""
    return db.query(Camera).order_by(Camera.id.asc()).all()


@router.post("", response_model=CameraOut, status_code=201)
def create_camera(payload: CameraCreate, db: Session = Depends(get_db)):
    """Thêm nguồn camera RTSP / Webcam / HTTP mới."""
    if db.query(Camera).filter(Camera.code == payload.code).first():
        raise HTTPException(status_code=400, detail=f"Camera code '{payload.code}' đã tồn tại.")
    cam = Camera(**payload.model_dump())
    db.add(cam)
    db.commit()
    db.refresh(cam)
    return cam


@router.post("/upload-video")
async def upload_test_video(
    file: UploadFile = File(...),
    location_name: str = Form(""),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Upload video kiểm thử (.mp4/.avi/.mov/.mkv) kèm địa chỉ camera (`location_name`)
    để mọi cảnh báo tai nạn / SOS / vi phạm tự động gắn đúng địa chỉ đã thiết lập.
    """
    from core.event_handlers.license_plate_detector.red_light_violation import load_red_light_config
    from utils.roi_selector import has_saved_roi_for_video, load_roi_from_file

    orig_name = os.path.basename(file.filename or "test.mp4").strip()
    ext = os.path.splitext(orig_name)[1].lower()
    if ext not in {".mp4", ".avi", ".mov", ".mkv", ".webm"}:
        raise HTTPException(status_code=400, detail="Định dạng video không hỗ trợ. Dùng .mp4, .avi, .mov, .mkv.")

    # Giữ nguyên tên file gốc (chỉ loại bỏ ký tự đường dẫn nguy hiểm) để `get_video_roi_id` khớp 100%
    safe_name = orig_name.replace("/", "_").replace("\\", "_")
    dest_path = os.path.abspath(os.path.join(settings.UPLOAD_DIR, safe_name))
    clean_location = location_name.strip()

    with open(dest_path, "wb") as out:
        shutil.copyfileobj(file.file, out)

    # Kiểm tra video này đã từng được vẽ & lưu ROI hay Vạch đèn đỏ trước đó chưa
    has_roi, roi_id, _roi_path = has_saved_roi_for_video(dest_path)
    zones_count = 0
    if has_roi:
        try:
            zones_count = len(load_roi_from_file(settings.ROI_CONFIG_PATH, video_source=dest_path))
        except Exception:
            zones_count = 0
    red_cfg = load_red_light_config(dest_path)
    has_red_light = bool(red_cfg and red_cfg.get("stop_line"))

    # Tái sử dụng bản ghi Camera nếu video cùng tên đã có trong SQLite và cập nhật địa chỉ mới nhất
    existing_cam = db.query(Camera).filter(Camera.source == dest_path).first()
    if existing_cam:
        cam = existing_cam
        if clean_location:
            cam.location_name = clean_location
            db.commit()
            db.refresh(cam)
    else:
        cam_code = f"vid_{roi_id}"
        if db.query(Camera).filter(Camera.code == cam_code).first():
            cam_code = f"vid_{roi_id}_{datetime.utcnow().strftime('%H%M%S')}"
        cam = Camera(
            code=cam_code,
            name=f"Video · {safe_name}",
            source=dest_path,
            source_type="video",
            location_name=clean_location or f"Khu vực giám sát ({safe_name})",
            is_active=True,
        )
        db.add(cam)
        db.commit()
        db.refresh(cam)

    return {
        "ok": True,
        "camera_code": cam.code,
        "filename": safe_name,
        "saved_path": dest_path,
        "location_name": cam.location_name,
        "roi_id": roi_id,
        "has_saved_roi": has_roi,
        "zones_count": zones_count,
        "has_red_light_line": has_red_light,
    }


@router.get("/local-videos", response_model=List[LocalVideoItem])
def scan_local_videos(db: Session = Depends(get_db)) -> List[LocalVideoItem]:
    """
    Tự động quét danh sách Video cục bộ (.mp4/.avi/.mov/.mkv) trong thư mục
    `Core/data/raw_videos/` và `Video mẫu/`, kèm trạng thái ROI và địa chỉ đã lưu.
    """
    from utils.roi_selector import has_saved_roi_for_video

    cam_locations = {
        os.path.abspath(c.source).lower(): c.location_name
        for c in db.query(Camera).all()
        if c.source and c.location_name
    }

    exts = {".mp4", ".avi", ".mov", ".mkv", ".webm"}
    search_roots = [
        os.path.join(str(CORE_DIR), "data", "raw_videos"),
        os.path.join(PROJECT_ROOT, "Video mẫu"),
    ]
    found: List[LocalVideoItem] = []
    seen = set()

    for root in search_roots:
        if not os.path.exists(root):
            continue
        for dirpath, _, filenames in os.walk(root):
            for fname in sorted(filenames):
                if os.path.splitext(fname)[1].lower() not in exts:
                    continue
                full_path = os.path.abspath(os.path.join(dirpath, fname))
                if full_path in seen:
                    continue
                seen.add(full_path)
                size_mb = round(os.path.getsize(full_path) / (1024 * 1024), 2)
                has_roi, roi_id, _ = has_saved_roi_for_video(full_path)
                found.append(
                    LocalVideoItem(
                        filename=fname,
                        folder=os.path.basename(dirpath),
                        path=full_path,
                        size_mb=size_mb,
                        roi_id=roi_id,
                        has_saved_roi=has_roi,
                        location_name=cam_locations.get(full_path.lower(), ""),
                    )
                )
    return found


@router.post("/youtube")
def add_youtube_live_source(
    payload: YouTubeSourceRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Thêm & kiểm tra nguồn YouTube / URL (sử dụng yt-dlp giới hạn mặc định 720p).
    Tùy chọn tự động khởi động stream AI ngay nếu `auto_start=True`.
    """
    url = payload.url.strip()
    if not is_youtube_url(url):
        raise HTTPException(
            status_code=400,
            detail="Đường dẫn không phải link YouTube / URL hợp lệ (youtube.com hoặc youtu.be).",
        )

    is_live = False
    resolved_preview = None
    yt_warning = None
    try:
        direct_url, is_live = resolve_youtube_stream_url(url, max_height=payload.max_height)
        resolved_preview = direct_url[:90] + "..." if len(direct_url) > 90 else direct_url
    except ImportError as exc:
        yt_warning = str(exc)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Không thể trích xuất luồng YouTube: {exc}")

    ts = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    cam_code = f"yt_{ts}"
    cam_name = payload.name or (f"YT Live · {ts[-6:]}" if is_live else f"YouTube · {ts[-6:]}")

    cam = Camera(
        code=cam_code,
        name=cam_name,
        source=url,
        source_type="youtube",
        location_name=payload.location_name,
        is_active=True,
        fps=30.0,
    )
    db.add(cam)
    db.commit()
    db.refresh(cam)

    stream_status = None
    if payload.auto_start and not yt_warning:
        stream_status = stream_manager.start(
            source=url,
            mode=payload.mode,
            camera_code=cam.code,
            youtube_max_height=payload.max_height,
        )

    return {
        "ok": True,
        "camera_code": cam.code,
        "name": cam.name,
        "is_live": is_live,
        "max_height": payload.max_height,
        "resolved_preview": resolved_preview,
        "warning": yt_warning,
        "stream_status": stream_status,
    }


@router.get("/overlays", response_model=OverlaySettings)
def get_overlays():
    """Lấy trạng thái bảng công tắc lớp hiển thị (Bounding Box, ByteTrack ID, ROI / Vạch đèn đỏ)."""
    return stream_manager.overlays


@router.put("/overlays", response_model=OverlaySettings)
def set_overlays(payload: OverlaySettings):
    """Bật/tắt các lớp hiển thị AI theo thời gian thực từ Left Sidebar."""
    return stream_manager.update_overlays(payload)


@router.get("/preview-frame")
def get_preview_frame(
    source: str = Query(..., description="Đường dẫn video cục bộ hoặc link URL"),
) -> Dict[str, Any]:
    """
    Trích xuất 1 khung hình đầu tiên từ Video cục bộ hoặc URL dưới dạng Base64 JPEG
    kèm kích thước gốc (width, height) để vẽ Polygon ROI / Stop Line chính xác trên trình duyệt.
    """
    runtime_src = source.strip()
    if is_youtube_url(runtime_src):
        try:
            runtime_src, _ = resolve_youtube_stream_url(runtime_src, max_height=720)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Không thể lấy khung hình từ YouTube: {exc}")
    elif not os.path.exists(runtime_src) and not runtime_src.isdigit():
        raise HTTPException(status_code=404, detail=f"Không tìm thấy nguồn video: {runtime_src}")

    cap = cv2.VideoCapture(int(runtime_src) if runtime_src.isdigit() else runtime_src)
    if not cap.isOpened():
        raise HTTPException(status_code=400, detail="Không thể mở luồng video để lấy ảnh khung hình.")

    ok, frame = cap.read()
    cap.release()
    if not ok or frame is None:
        raise HTTPException(status_code=400, detail="Không đọc được khung hình từ video này.")

    h, w = frame.shape[:2]
    # Nén ảnh preview vừa phải để truyền nhanh lên Web, vẫn giữ nguyên width/height gốc để scale tọa độ
    preview = frame
    if w > 1280:
        scale = 1280.0 / w
        preview = cv2.resize(frame, (1280, int(h * scale)), interpolation=cv2.INTER_AREA)

    enc_ok, buf = cv2.imencode(".jpg", preview, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    if not enc_ok:
        raise HTTPException(status_code=500, detail="Lỗi mã hóa ảnh khung hình.")

    b64 = base64.b64encode(buf.tobytes()).decode("ascii")
    return {
        "width": int(w),
        "height": int(h),
        "image_base64": f"data:image/jpeg;base64,{b64}",
    }


@router.get("/roi-config")
def get_roi_config(
    source: str = Query(..., description="Đường dẫn video để nạp ROI & Vạch đèn đỏ đã lưu theo Video ID"),
    width: int = Query(1280, ge=100),
    height: int = Query(720, ge=100),
) -> Dict[str, Any]:
    """Nạp danh sách Polygon ROI (từ `data/draw_roi_id/`) và cấu hình Vạch dừng đèn đỏ cho video hiện tại."""
    from core.event_handlers.license_plate_detector.red_light_violation import load_red_light_config
    from utils.roi_selector import get_video_roi_id, has_saved_roi_for_video, load_roi_from_file

    exists, roi_id, roi_path = has_saved_roi_for_video(source)
    zones_out: List[Dict[str, Any]] = []
    if exists:
        loaded_zones = load_roi_from_file(
            file_path=settings.ROI_CONFIG_PATH,
            target_size=(width, height),
            video_source=source,
        )
        for idx, z in enumerate(loaded_zones):
            pts = z.get("points")
            if pts is not None:
                pts_list = [[int(p[0]), int(p[1])] for p in pts]
            else:
                pts_list = []
            zones_out.append({
                "id": z.get("id", f"zone_{idx + 1}"),
                "name": z.get("name", f"Zone {idx + 1}"),
                "points": pts_list,
            })

    red_cfg = load_red_light_config(source, target_size=(width, height))
    sl_out = None
    rt_out = None
    if red_cfg:
        raw_sl = red_cfg.get("stop_line")
        if raw_sl is not None:
            sl_out = [[int(p[0]), int(p[1])] for p in raw_sl]
        raw_rt = red_cfg.get("right_turn_zone")
        if raw_rt is not None:
            pts_iter = raw_rt.tolist() if hasattr(raw_rt, "tolist") else raw_rt
            rt_out = [[int(p[0]), int(p[1])] for p in pts_iter]

    return {
        "roi_id": roi_id,
        "has_saved_roi": exists,
        "roi_path": roi_path if exists else None,
        "zones": zones_out,
        "red_light": {
            "stop_line": sl_out,
            "right_turn_zone": rt_out,
            "allow_right_turn": bool(red_cfg.get("allow_right_turn", False)) if red_cfg else False,
        },
    }


@router.post("/roi-config")
def save_roi_config(payload: ROIConfigPayload) -> Dict[str, Any]:
    """
    Lưu đa giác vùng kiểm soát (Multi-Zone Polygon ROI) bằng đúng hàm `save_roi_to_file` của Core:
    - Lưu theo Video ID tại `data/draw_roi_id/<roi_id>.json`
    - Cập nhật `data/draw_roi_id/roi_index.json`
    - Đồng bộ ra `data/roi_config.json`
    """
    from utils.roi_selector import get_video_roi_id, save_roi_to_file

    if not payload.zones:
        raise HTTPException(status_code=400, detail="Cần ít nhất 1 vùng ROI có tối thiểu 3 điểm.")

    fsize = (
        (int(payload.frame_size[0]), int(payload.frame_size[1]))
        if payload.frame_size and len(payload.frame_size) == 2
        else None
    )
    ok = save_roi_to_file(
        zones_data=payload.zones,
        file_path=settings.ROI_CONFIG_PATH,
        video_source=payload.video_source,
        frame_size=fsize,
    )
    return {
        "ok": ok,
        "roi_id": get_video_roi_id(payload.video_source),
        "path": settings.ROI_CONFIG_PATH,
        "zones_count": len(payload.zones),
    }


@router.post("/red-light-line")
def save_red_light_line(payload: RedLightLinePayload) -> Dict[str, Any]:
    """Lưu tọa độ Vạch dừng đèn đỏ (Stop Line) & Vùng rẽ phải trực tiếp từ UI (thay thế OpenCV mouse click)."""
    from core.event_handlers.license_plate_detector.red_light_violation import save_red_light_config

    cfg_path = save_red_light_config(
        video_source=payload.video_source,
        stop_line=payload.stop_line,
        right_turn_zone=payload.right_turn_zone,
        allow_right_turn=payload.allow_right_turn,
        frame_size=(payload.frame_size[0], payload.frame_size[1]),
    )
    return {"ok": True, "config_path": cfg_path}
