"""
Công cụ vẽ và cấu hình nhiều vùng lưới nhận diện trực quan theo ID từng video (Per-Video Multi-Zone ROI Grid Selector).
Thuộc thư mục: utils/roi_selector.py

Chức năng:
- Mỗi video khi vẽ vùng ROI (--draw-roi) ở bất kỳ module nào (flow_counter, accident_check, vehicle_detect, tracker...)
  đều được gán một mã định danh duy nhất (Video ROI ID) đi kèm với video đó.
- Toàn bộ thông tin các khung ROI của video được lưu tự động vào thư mục:
  D:\\ĐỒ ÁN TỐT NGHIỆP\\Core\\data\\draw_roi_id\\<roi_id>.json (kèm bảng chỉ mục roi_index.json).
- Khi chạy lại video đó ở bất kỳ module nào (dù có hay không có --draw-roi), hệ thống sẽ tự động
  nhận diện ID của video và nạp ngay các khung ROI đã lưu mà KHÔNG phải vẽ lại nữa.
- Nếu muốn chủ động vẽ đè lại khung mới cho video đã có ID, dùng cờ --redraw-roi (hoặc chạy trực tiếp roi_selector.py --redraw).
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import sys
from typing import Any, Dict, List, Optional, Tuple, Union
import cv2
import numpy as np

# Đảm bảo đường dẫn import
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
CORE_DIR = os.path.dirname(CURRENT_DIR)
if CORE_DIR not in sys.path:
    sys.path.insert(0, CORE_DIR)

from utils.config import (
    DRAW_ROI_ID_DIR,
    DRAW_ROI_INDEX_FILE,
    ROI_CONFIG_FILE,
    SAMPLE_VIDEO_HIGHWAY,
    SAMPLE_VIDEO_VEHICLES,
)
from utils.video_stream import VideoStream, is_live_stream
from utils.visualizer import Visualizer

# Bảng màu đại diện cho các vùng (BGR)
ZONE_COLORS = [
    (0, 255, 255),    # Vàng chanh / Cyan (Zone 1)
    (255, 191, 0),    # Xanh lơ (Zone 2)
    (255, 0, 255),    # Hồng tím / Magenta (Zone 3)
    (50, 205, 50),    # Xanh lá vôi (Zone 4)
    (0, 140, 255),    # Cam neon (Zone 5)
    (255, 255, 0),    # Xanh lam nhạt (Zone 6)
]


def _slugify_name(name: str) -> str:
    """Chuẩn hóa tên file video thành chuỗi slug an toàn cho tên file và ID."""
    base = os.path.splitext(os.path.basename(str(name)))[0].lower()
    # Bỏ dấu tiếng Việt cơ bản để ID gọn đẹp
    viet_map = {
        "àáạảãâầấậẩẫăằắặẳẵ": "a",
        "èéẹẻẽêềếệểễ": "e",
        "ìíịỉĩ": "i",
        "òóọỏõôồốộổỗơờớợởỡ": "o",
        "ùúụủũưừứựửữ": "u",
        "ỳýỵỷỹ": "y",
        "đ": "d",
    }
    for chars, ascii_char in viet_map.items():
        for c in chars:
            base = base.replace(c, ascii_char)
    slug = re.sub(r"[^a-z0-9]+", "_", base).strip("_")
    return slug or "video"


def _extract_youtube_id(url: str) -> Optional[str]:
    """Trích xuất YouTube Video ID 11 ký tự chuẩn từ mọi dạng link YouTube / YouTube Live."""
    m = re.search(
        r"(?:youtube\.com/(?:watch\?.*v=|live/|shorts/|embed/)|youtu\.be/)([A-Za-z0-9_-]{11})",
        url,
    )
    return m.group(1) if m else None


def get_video_roi_id(video_source: Optional[Union[str, int]]) -> str:
    """
    Tạo mã định danh ROI duy nhất (Video ROI ID) gắn liền với video hoặc link YouTube.
    - File cục bộ: dựa trên tên file gốc và kích thước byte (`basename|size`).
    - Link YouTube / YouTube Live: chuẩn hóa theo Video ID 11 ký tự để luôn khớp 100%
      giữa lúc vẽ ROI trên Web và lúc chạy stream đã giải mã qua yt-dlp.
    """
    if video_source is None or isinstance(video_source, np.ndarray):
        return "roi_default_frame"

    src_str = str(video_source).strip()
    if not src_str:
        return "roi_default_video"

    yt_id = _extract_youtube_id(src_str)
    if yt_id:
        sig = f"youtube|{yt_id}"
        short_hash = hashlib.md5(sig.encode("utf-8")).hexdigest()[:8]
        return f"roi_yt_{yt_id.lower()}_{short_hash}"

    slug = _slugify_name(src_str)[:40]
    if is_live_stream(video_source):
        slug = f"stream_{slug}"
        sig = f"live|{src_str}"
    elif os.path.exists(src_str) and os.path.isfile(src_str):
        file_size = os.path.getsize(src_str)
        bname = os.path.basename(src_str).lower()
        sig = f"{bname}|{file_size}"
    else:
        norm_path = os.path.normcase(os.path.abspath(src_str))
        sig = norm_path

    short_hash = hashlib.md5(sig.encode("utf-8")).hexdigest()[:8]
    return f"roi_{slug}_{short_hash}"


def get_video_roi_path(video_source: Optional[Union[str, int]], roi_id: Optional[str] = None) -> str:
    """Lấy đường dẫn file JSON lưu ROI của riêng video trong thư mục data/draw_roi_id/."""
    os.makedirs(DRAW_ROI_ID_DIR, exist_ok=True)
    vid_id = roi_id or get_video_roi_id(video_source)
    return os.path.join(DRAW_ROI_ID_DIR, f"{vid_id}.json")


def _update_roi_index(payload: Dict[str, Any], roi_file_path: str) -> None:
    """Cập nhật bảng chỉ mục trung tâm data/draw_roi_id/roi_index.json."""
    os.makedirs(DRAW_ROI_ID_DIR, exist_ok=True)
    index_data: Dict[str, Any] = {"updated_at": "", "total_videos": 0, "videos": {}}
    if os.path.exists(DRAW_ROI_INDEX_FILE):
        try:
            with open(DRAW_ROI_INDEX_FILE, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                if isinstance(loaded, dict) and "videos" in loaded:
                    index_data = loaded
        except Exception:
            pass

    roi_id = payload["roi_id"]
    index_data["updated_at"] = payload["updated_at"]
    index_data["videos"][roi_id] = {
        "roi_id": roi_id,
        "video_name": payload.get("video_name", ""),
        "video_source": payload.get("video_source", ""),
        "frame_size": payload.get("frame_size", []),
        "total_zones": payload.get("total_zones", 0),
        "zone_ids": [z.get("roi_uid", z.get("id", "")) for z in payload.get("zones", [])],
        "roi_file": os.path.abspath(roi_file_path),
        "updated_at": payload["updated_at"],
    }
    index_data["total_videos"] = len(index_data["videos"])

    with open(DRAW_ROI_INDEX_FILE, "w", encoding="utf-8") as f:
        json.dump(index_data, f, indent=4, ensure_ascii=False)


def has_saved_roi_for_video(video_source: Optional[Union[str, int]]) -> Tuple[bool, str, str]:
    """
    Kiểm tra xem video này đã từng được vẽ và lưu ROI theo ID trong data/draw_roi_id hay chưa.
    :return: (exists, roi_id, roi_path)
    """
    if not video_source or isinstance(video_source, np.ndarray):
        return False, "", ""

    roi_id = get_video_roi_id(video_source)
    roi_path = get_video_roi_path(video_source, roi_id=roi_id)
    if os.path.exists(roi_path) and os.path.getsize(roi_path) > 20:
        return True, roi_id, roi_path

    # Kiểm tra tương thích ngược: nếu data/roi_config.json đang lưu đúng video_source này thì tự động đồng bộ sang draw_roi_id
    if os.path.exists(ROI_CONFIG_FILE):
        try:
            with open(ROI_CONFIG_FILE, "r", encoding="utf-8") as f:
                legacy = json.load(f)
            legacy_src = str(legacy.get("video_source", "")).strip()
            if legacy_src and os.path.basename(legacy_src).lower() == os.path.basename(str(video_source)).lower():
                zones = legacy.get("zones", [])
                fsize = legacy.get("frame_size", None)
                if zones:
                    save_roi_to_file(
                        zones_data=zones,
                        file_path=ROI_CONFIG_FILE,
                        video_source=str(video_source),
                        frame_size=tuple(fsize) if fsize and len(fsize) == 2 else None,
                    )
                    if os.path.exists(roi_path):
                        return True, roi_id, roi_path
        except Exception:
            pass

    return False, roi_id, roi_path


def save_roi_to_file(
    zones_data: Union[List[Dict[str, Any]], List[Tuple[int, int]], np.ndarray],
    file_path: str = ROI_CONFIG_FILE,
    video_source: Optional[str] = None,
    frame_size: Optional[Tuple[int, int]] = None,
) -> bool:
    """
    Lưu danh sách các vùng đa giác ROI (Multi-Zone) kèm ID định danh của video:
    1. Lưu vào thư mục chuyên biệt: D:\\ĐỒ ÁN TỐT NGHIỆP\\Core\\data\\draw_roi_id\\<roi_id>.json
    2. Cập nhật bảng chỉ mục: D:\\ĐỒ ÁN TỐT NGHIỆP\\Core\\data\\draw_roi_id\\roi_index.json
    3. Đồng bộ ra file_path (data/roi_config.json) để tương thích ngược.
    """
    os.makedirs(DRAW_ROI_ID_DIR, exist_ok=True)
    if file_path:
        os.makedirs(os.path.dirname(os.path.abspath(file_path)), exist_ok=True)

    roi_id = get_video_roi_id(video_source)
    formatted_zones: List[Dict[str, Any]] = []
    max_x = 0
    max_y = 0

    if isinstance(zones_data, list) and len(zones_data) > 0 and isinstance(zones_data[0], dict):
        for idx, z in enumerate(zones_data):
            pts = [[int(p[0]), int(p[1])] for p in z.get("points", [])]
            for p in pts:
                if p[0] > max_x:
                    max_x = p[0]
                if p[1] > max_y:
                    max_y = p[1]
            color = z.get("color", ZONE_COLORS[idx % len(ZONE_COLORS)])
            if isinstance(color, (list, tuple)):
                color = [int(c) for c in color]
            zone_short_id = z.get("id", f"zone_{idx + 1}")
            formatted_zones.append({
                "id": zone_short_id,
                "roi_uid": f"{roi_id}_{zone_short_id}",
                "video_roi_id": roi_id,
                "name": z.get("name", f"Zone {idx + 1}"),
                "color": color,
                "points": pts,
            })
    else:
        pts = [[int(p[0]), int(p[1])] for p in zones_data]
        for p in pts:
            if p[0] > max_x:
                max_x = p[0]
            if p[1] > max_y:
                max_y = p[1]
        formatted_zones.append({
            "id": "zone_1",
            "roi_uid": f"{roi_id}_zone_1",
            "video_roi_id": roi_id,
            "name": "Zone 1",
            "color": [0, 255, 255],
            "points": pts,
        })

    # Xác định kích thước chuẩn của frame
    resolved_frame_size = None
    if frame_size is not None and len(frame_size) == 2:
        resolved_frame_size = [int(frame_size[0]), int(frame_size[1])]
    elif video_source and os.path.exists(str(video_source)):
        try:
            cap_tmp = cv2.VideoCapture(str(video_source))
            if cap_tmp.isOpened():
                vw = int(cap_tmp.get(cv2.CAP_PROP_FRAME_WIDTH))
                vh = int(cap_tmp.get(cv2.CAP_PROP_FRAME_HEIGHT))
                if vw > 0 and vh > 0:
                    resolved_frame_size = [vw, vh]
            cap_tmp.release()
        except Exception:
            pass
    if resolved_frame_size is None:
        resolved_frame_size = (
            [3840, 2160]
            if max_x > 1920 or max_y > 1080
            else ([1920, 1080] if max_x > 1280 or max_y > 720 else [1280, 720])
        )

    abs_video_src = os.path.abspath(str(video_source)) if video_source and os.path.exists(str(video_source)) else str(video_source or "")
    video_name = os.path.basename(abs_video_src) if abs_video_src else "unknown_video"
    now_iso = datetime.datetime.now().isoformat()

    payload = {
        "roi_id": roi_id,
        "updated_at": now_iso,
        "video_name": video_name,
        "video_source": abs_video_src,
        "frame_size": resolved_frame_size,
        "total_zones": len(formatted_zones),
        "zones": formatted_zones,
        "points": formatted_zones[0]["points"] if formatted_zones else [],
    }

    # 1. Lưu file ROI theo ID riêng của video vào D:\ĐỒ ÁN TỐT NGHIỆP\Core\data\draw_roi_id\<roi_id>.json
    per_video_roi_path = get_video_roi_path(video_source, roi_id=roi_id)
    with open(per_video_roi_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=4, ensure_ascii=False)

    # 2. Cập nhật chỉ mục D:\ĐỒ ÁN TỐT NGHIỆP\Core\data\draw_roi_id\roi_index.json
    _update_roi_index(payload, per_video_roi_path)

    # 3. Lưu bản đồng bộ vào file_path (data/roi_config.json) nếu khác đường dẫn
    if file_path and os.path.abspath(file_path) != os.path.abspath(per_video_roi_path):
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=4, ensure_ascii=False)

    print(f"[ROI Selector] Đã gắn ID '{roi_id}' cho video '{video_name}' và lưu {len(formatted_zones)} khung ROI tại:")
    print(f"  -> {per_video_roi_path}")
    for z in formatted_zones:
        print(f"  + {z['name']} (ID khung: {z['roi_uid']}): {len(z['points'])} đỉnh")
    return True


def load_roi_from_file(
    file_path: str = ROI_CONFIG_FILE,
    target_size: Optional[Tuple[int, int]] = None,
    video_source: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Đọc danh sách các khung đa giác ROI (Multi-Zone).
    Ưu tiên tìm theo ID của `video_source` trong `D:\\ĐỒ ÁN TỐT NGHIỆP\\Core\\data\\draw_roi_id\\<roi_id>.json`
    để mỗi video tự động dùng đúng khung đã vẽ của riêng nó mà không cần vẽ lại.
    """
    resolved_path = file_path

    if video_source:
        exists, roi_id, per_video_path = has_saved_roi_for_video(video_source)
        if exists:
            resolved_path = per_video_path
        elif file_path and os.path.abspath(file_path) == os.path.abspath(ROI_CONFIG_FILE):
            # Nếu đang dùng đường dẫn mặc định roi_config.json nhưng file đó là của video KHÁC,
            # không nạp nhầm khung của video khác.
            if os.path.exists(ROI_CONFIG_FILE):
                try:
                    with open(ROI_CONFIG_FILE, "r", encoding="utf-8") as f:
                        tmp_data = json.load(f)
                    saved_src = str(tmp_data.get("video_source", "")).strip()
                    if saved_src and os.path.basename(saved_src).lower() != os.path.basename(str(video_source)).lower():
                        return []
                except Exception:
                    return []

    if not resolved_path or not os.path.exists(resolved_path):
        return []

    try:
        with open(resolved_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        roi_id = data.get("roi_id", get_video_roi_id(video_source or data.get("video_source", "")))
        zones_raw = data.get("zones", [])
        saved_frame_size = data.get("frame_size", None)

        raw_list = []
        if zones_raw:
            for idx, z in enumerate(zones_raw):
                pts = z.get("points", [])
                if len(pts) >= 3:
                    color = tuple(z.get("color", ZONE_COLORS[idx % len(ZONE_COLORS)]))
                    z_short_id = z.get("id", f"zone_{idx + 1}")
                    raw_list.append({
                        "id": z_short_id,
                        "roi_uid": z.get("roi_uid", f"{roi_id}_{z_short_id}"),
                        "video_roi_id": roi_id,
                        "name": z.get("name", f"Zone {idx + 1}"),
                        "color": color,
                        "points": np.array(pts, dtype=np.float32),
                    })
        else:
            pts = data.get("points", [])
            if len(pts) >= 3:
                raw_list.append({
                    "id": "zone_1",
                    "roi_uid": f"{roi_id}_zone_1",
                    "video_roi_id": roi_id,
                    "name": "Zone 1",
                    "color": (0, 255, 255),
                    "points": np.array(pts, dtype=np.float32),
                })

        if not raw_list:
            return []

        if target_size is not None and len(target_size) == 2:
            tw, th = target_size
            orig_w, orig_h = None, None
            if saved_frame_size and len(saved_frame_size) == 2:
                orig_w, orig_h = saved_frame_size[0], saved_frame_size[1]
            else:
                all_pts = np.vstack([z["points"] for z in raw_list])
                max_x = float(np.max(all_pts[:, 0]))
                max_y = float(np.max(all_pts[:, 1]))
                if max_x > 1920 or max_y > 1080:
                    orig_w, orig_h = 3840, 2160
                elif max_x > 1280 or max_y > 720:
                    orig_w, orig_h = 1920, 1080
                else:
                    orig_w, orig_h = 1280, 720

            if orig_w and orig_h and (orig_w != tw or orig_h != th):
                scale_x = float(tw) / float(orig_w)
                scale_y = float(th) / float(orig_h)
                print(f"[ROI Selector] Tự động co giãn tọa độ ROI ({orig_w}x{orig_h}) -> ({tw}x{th}) để khớp video.")
                for z in raw_list:
                    z["points"][:, 0] = np.clip(np.round(z["points"][:, 0] * scale_x), 0, tw)
                    z["points"][:, 1] = np.clip(np.round(z["points"][:, 1] * scale_y), 0, th)

        loaded_zones: List[Dict[str, Any]] = []
        for z in raw_list:
            loaded_zones.append({
                "id": z["id"],
                "roi_uid": z["roi_uid"],
                "video_roi_id": z["video_roi_id"],
                "name": z["name"],
                "color": z["color"],
                "points": z["points"].astype(np.int32),
            })

        print(f"[ROI Selector] Đã nạp cấu hình ROI (ID: {roi_id}, {len(loaded_zones)} khung) từ: {resolved_path}")
        return loaded_zones
    except Exception as e:
        print(f"[Cảnh báo] Lỗi khi nạp file cấu hình ROI {resolved_path}: {e}")
        return []


def select_roi_interactive(
    video_source: Union[str, np.ndarray],
    save_path: Optional[str] = ROI_CONFIG_FILE,
    window_name: str = "CONG CU VE NHIEU VUNG LUOI ROI (Multi-Zone)",
    force_redraw: bool = False,
) -> List[Dict[str, Any]]:
    """
    Mở cửa sổ đồ họa cho phép người dùng vẽ 1 hoặc nhiều vùng đa giác (Multi-Zone) cho video.
    Nếu video đã có sẵn cấu hình ROI theo ID trong `data/draw_roi_id` và `force_redraw=False`,
    hệ thống sẽ tự động nạp lại khung ROI đã lưu của video đó mà không bắt vẽ lại.
    """
    if isinstance(video_source, np.ndarray):
        base_frame = video_source.copy()
        src_name = "Frame"
        h, w = base_frame.shape[:2]
    else:
        src_name = str(video_source)
        stream = VideoStream(video_source)
        w, h = stream.width, stream.height
        # Kiểm tra xem video này đã có ROI theo ID trong data/draw_roi_id chưa
        if not force_redraw:
            exists, roi_id, roi_path = has_saved_roi_for_video(src_name)
            if exists:
                stream.release()
                print(f"[ROI Selector] Video '{os.path.basename(src_name)}' đã có sẵn ROI (ID: {roi_id}) tại:")
                print(f"  -> {roi_path} (Tự động sử dụng, không cần vẽ lại. Dùng --redraw-roi nếu muốn vẽ mới).")
                return load_roi_from_file(roi_path, target_size=(w, h), video_source=src_name)

        ret, frame = stream.read()
        stream.release()
        if not ret or frame is None:
            print(f"[LỖI] Không thể đọc frame từ: {video_source}")
            return []
        base_frame = frame
        h, w = base_frame.shape[:2]

    roi_id = get_video_roi_id(src_name)
    visualizer = Visualizer()

    completed_zones: List[Dict[str, Any]] = []
    current_points: List[Tuple[int, int]] = []

    def mouse_callback(event, x, y, flags, param):
        nonlocal current_points
        if event == cv2.EVENT_LBUTTONDOWN:
            current_points.append((x, y))
        elif event == cv2.EVENT_RBUTTONDOWN:
            if current_points:
                current_points.pop()

    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(window_name, min(1366, w), min(768, h))
    cv2.setMouseCallback(window_name, mouse_callback)

    print("=" * 75)
    print(f"   HƯỚNG DẪN VẼ KHUNG ROI CHO VIDEO (ID: {roi_id})")
    print("=" * 75)
    print("  + Click CHUỘT TRÁI     : Thêm điểm chốt góc cho khung hiện tại.")
    print("  + Click CHUỘT PHẢI / U : Hoàn tác (Undo) điểm vừa click.")
    print("  + Phím 'N' (Next Zone) : Hoàn tất khung hiện tại và chuyển sang vẽ khung tiếp theo!")
    print("  + Phím 'D' (Del Zone)  : Xóa khung vừa hoàn thành gần nhất.")
    print("  + Phím 'R' hoặc 'C'    : Xóa làm lại khung đang vẽ.")
    print("  + Phím 'ENTER' / 'S'   : Lưu TẤT CẢ khung theo ID video vào data/draw_roi_id và chạy.")
    print("  + Phím 'ESC' hoặc 'Q'  : Thoát hủy bỏ.")
    print("=" * 75)

    while True:
        display_frame = base_frame.copy()

        # 1. Vẽ tất cả các vùng đã hoàn thành
        for idx, z in enumerate(completed_zones):
            poly = z["points"]
            color = z["color"]
            name = z["name"]
            grid_step = max(30, int(min(w, h) * 0.05))
            display_frame = visualizer.draw_roi_grid(
                frame=display_frame,
                roi_polygon=poly,
                grid_step=grid_step,
                color=color,
                alpha=0.22,
                label=f"{name.upper()} [{z['roi_uid']}]",
            )

        # 2. Vẽ vùng đang vẽ hiện tại
        curr_idx = len(completed_zones)
        curr_color = ZONE_COLORS[curr_idx % len(ZONE_COLORS)]

        if len(current_points) >= 3:
            poly_curr = np.array(current_points, dtype=np.int32)
            grid_step = max(30, int(min(w, h) * 0.05))
            display_frame = visualizer.draw_roi_grid(
                frame=display_frame,
                roi_polygon=poly_curr,
                grid_step=grid_step,
                color=curr_color,
                alpha=0.25,
                label=f"ZONE {curr_idx + 1} (DANG VE: {len(current_points)} DIEM)",
            )

        for i, pt in enumerate(current_points):
            cv2.circle(display_frame, pt, 6, (0, 0, 255), -1)
            cv2.circle(display_frame, pt, 8, (255, 255, 255), 2)
            cv2.putText(
                display_frame,
                f"P{i+1}",
                (pt[0] + 8, pt[1] - 8),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                curr_color,
                2,
                cv2.LINE_AA,
            )
            if i > 0:
                cv2.line(display_frame, current_points[i - 1], pt, curr_color, 2, cv2.LINE_AA)

        if len(current_points) >= 3:
            cv2.line(display_frame, current_points[-1], current_points[0], curr_color, 2, cv2.LINE_AA)

        # 3. Thanh HUD hướng dẫn trên đỉnh màn hình
        hud_bar = display_frame.copy()
        cv2.rectangle(hud_bar, (0, 0), (w, 50), (20, 20, 20), -1)
        cv2.addWeighted(hud_bar, 0.75, display_frame, 0.25, 0, display_frame)

        instr_text = (
            f"ID: {roi_id} | Khung {curr_idx + 1} ({len(current_points)} diem) | Da xong: {len(completed_zones)} | "
            f"[N]: Them khung | [ENTER/S]: Luu ID & Chay"
        )
        cv2.putText(
            display_frame,
            instr_text,
            (15, 32),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.50,
            (0, 240, 255),
            1,
            cv2.LINE_AA,
        )

        cv2.imshow(window_name, display_frame)
        key = cv2.waitKey(20) & 0xFF

        if key in [ord('n'), ord('N')]:
            if len(current_points) < 3:
                print(f"[Cảnh báo] Khung {curr_idx + 1} cần ít nhất 3 điểm để tạo thành vùng kín!")
            else:
                z_short_id = f"zone_{curr_idx + 1}"
                completed_zones.append({
                    "id": z_short_id,
                    "roi_uid": f"{roi_id}_{z_short_id}",
                    "video_roi_id": roi_id,
                    "name": f"Zone {curr_idx + 1}",
                    "color": curr_color,
                    "points": np.array(current_points, dtype=np.int32),
                })
                print(f"[ROI Selector] Đã hoàn thành Zone {curr_idx + 1} (ID: {roi_id}_{z_short_id}) với {len(current_points)} điểm.")
                current_points = []

        elif key in [ord('d'), ord('D')]:
            if completed_zones:
                removed = completed_zones.pop()
                print(f"[ROI Selector] Đã xóa: {removed['name']} ({removed['roi_uid']}).")

        elif key in [13, 32, ord('s'), ord('S')]:
            if len(current_points) >= 3:
                z_short_id = f"zone_{curr_idx + 1}"
                completed_zones.append({
                    "id": z_short_id,
                    "roi_uid": f"{roi_id}_{z_short_id}",
                    "video_roi_id": roi_id,
                    "name": f"Zone {curr_idx + 1}",
                    "color": curr_color,
                    "points": np.array(current_points, dtype=np.int32),
                })
                current_points = []

            if not completed_zones:
                print("[Cảnh báo] Chưa có khung nào được vẽ! Hãy chấm ít nhất 3 điểm rồi nhấn Enter.")
            else:
                save_roi_to_file(
                    zones_data=completed_zones,
                    file_path=save_path or ROI_CONFIG_FILE,
                    video_source=src_name,
                    frame_size=(w, h),
                )
                break

        elif key in [ord('u'), ord('U')]:
            if current_points:
                current_points.pop()

        elif key in [ord('r'), ord('R'), ord('c'), ord('C')]:
            current_points.clear()

        elif key in [27, ord('q'), ord('Q')]:
            print("[INFO] Đã hủy thao tác vẽ lưới.")
            break

    cv2.destroyWindow(window_name)
    return completed_zones


def main():
    parser = argparse.ArgumentParser(description="Công cụ tự vẽ nhiều vùng lưới ROI theo ID từng video (Multi-Zone Selector)")
    parser.add_argument("--video", type=str, default=None, help="Đường dẫn file video")
    parser.add_argument("--output", type=str, default=ROI_CONFIG_FILE, help="Đường dẫn lưu file JSON đồng bộ")
    parser.add_argument("--redraw", action="store_true", default=True, help="Vẽ mới hoặc cập nhật lại ROI cho video")
    args = parser.parse_args()

    video_input = args.video
    if not video_input or not os.path.exists(video_input):
        video_input = SAMPLE_VIDEO_HIGHWAY if os.path.exists(SAMPLE_VIDEO_HIGHWAY) else SAMPLE_VIDEO_VEHICLES

    if not os.path.exists(video_input):
        print(f"[LỖI] Không tìm thấy video tại: {video_input}")
        return

    zones = select_roi_interactive(video_source=video_input, save_path=args.output, force_redraw=args.redraw)
    if zones:
        print(f"[HOÀN TẤT] Đã thiết lập {len(zones)} khung ROI thành công!")


if __name__ == "__main__":
    main()
