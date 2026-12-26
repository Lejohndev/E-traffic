"""
Module phát hiện vi phạm vượt đèn đỏ & nhận diện biển số xe (Red-Light Violation & License Plate Detector).
Thuộc thư mục: core/event_handlers/license_plate_detector/red_light_violation.py

Chức năng chính:
1. Nhận diện & phân loại trạng thái đèn giao thông (RED / YELLOW / GREEN):
   - Tự động phát hiện cụm đèn giao thông bằng YOLO (`classes=[9]`), tự lọc bỏ đèn quay ngang/tắt.
   - Phân loại chính xác ĐỎ / VÀNG / XANH bằng kết hợp vị trí 3 bóng (Trên=Đỏ, Giữa=Vàng, Dưới=Xanh)
     và không gian màu HSV + bộ lọc làm mượt theo thời gian (Temporal Majority Vote).
2. Vẽ vạch dừng (Stop Line) & Vùng được phép rẽ phải khi đèn đỏ cho MỌI video / camera:
   - Mở cửa sổ click chuột để vẽ vạch dừng (2 điểm, hỗ trợ cả vạch ngang lẫn vạch chéo theo góc camera).
   - Tùy chọn vẽ thêm Vùng được phép rẽ phải khi đèn đỏ (Right-Turn-On-Red Zone) để tự động loại bỏ
     các xe rẽ phải hợp lệ khỏi danh sách vi phạm.
   - Tự động lưu & nạp lại cấu hình vạch/vùng theo từng Video ID tại `data/draw_roi_id/`.
3. Loại bỏ xe rẽ phải khi đèn đỏ được phép (`--allow-right-turn`):
   - Cơ chế kép: Kiểm tra xe đi vào Vùng rẽ phải đã vẽ HOẶC phân tích hướng quỹ đạo rẽ phải sau khi qua vạch.
   - Xe rẽ phải hợp lệ sẽ gắn nhãn `RIGHT TURN OK` và KHÔNG bị ghi vào danh sách vi phạm.
4. Tối ưu nhận diện biển số cho xe vi phạm (Event-Driven + PaddleOCR GPU):
   - Chạy `license_plate_detector.pt` trực tiếp trên vùng crop phương tiện độ phân giải gốc.
   - Lưu danh sách xe vi phạm ra CSV tại `data/lincense_data/red_light_violations.csv`
     và ảnh bằng chứng tại `data/lincense_data/violations/`.

Cách chạy:
    # 1. Chạy có vẽ vạch dừng (và tùy chọn vùng rẽ phải) cho bất kỳ video nào:
    python core/event_handlers/license_plate_detector/red_light_violation.py --source "video.mp4" --draw-line --show

    # 2. Chạy kèm chế độ cho phép rẽ phải khi đèn đỏ (loại bỏ xe rẽ phải khỏi vi phạm):
    python core/event_handlers/license_plate_detector/red_light_violation.py --source "video.mp4" --draw-line --allow-right-turn --show
"""

import argparse
import csv
import datetime
import json
import os
import sys
import time
from collections import Counter, deque
from typing import Any, Dict, List, Optional, Set, Tuple, Union

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
CORE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(CURRENT_DIR)))
if CORE_DIR not in sys.path:
    sys.path.insert(0, CORE_DIR)
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from utils.config import (
    YOLO_VEHICLE_MODEL,
    LICENSE_PLATE_MODEL,
    BYTETRACK_CONFIG,
    DRAW_ROI_ID_DIR,
    LICENSE_DATA_DIR,
    RED_LIGHT_VIOLATIONS_CSV,
    SAMPLE_VIDEO_RED_LIGHT,
    VEHICLE_CLASSES,
)
from utils.video_stream import (
    VideoStream,
    VideoWriterHelper,
    resolve_video_source,
    is_live_stream,
)
from utils.roi_selector import get_video_roi_id

import cv2
import numpy as np
import torch
from ultralytics import YOLO

# Các class phương tiện giao thông COCO (car, motorcycle, bus, truck)
TARGET_VEHICLES = [2, 3, 5, 7]

LIGHT_COLORS_BGR = {
    "RED": (0, 0, 255),
    "YELLOW": (0, 215, 255),
    "GREEN": (0, 220, 0),
    "UNKNOWN": (180, 180, 180),
}


def _ccw(a: Tuple[float, float], b: Tuple[float, float], c: Tuple[float, float]) -> bool:
    return (c[1] - a[1]) * (b[0] - a[0]) > (b[1] - a[1]) * (c[0] - a[0])


def _segments_intersect(
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    q1: Tuple[float, float],
    q2: Tuple[float, float],
) -> bool:
    """Kiểm tra hai đoạn thẳng p1-p2 và q1-q2 có cắt nhau hay không."""
    return (_ccw(p1, q1, q2) != _ccw(p2, q1, q2)) and (_ccw(p1, p2, q1) != _ccw(p1, p2, q2))


def _point_in_polygon(pt: Tuple[float, float], polygon: Optional[np.ndarray]) -> bool:
    if polygon is None or len(polygon) < 3:
        return False
    return cv2.pointPolygonTest(polygon, (float(pt[0]), float(pt[1])), False) >= 0


def _get_red_light_config_path(video_source: Union[str, int]) -> str:
    os.makedirs(DRAW_ROI_ID_DIR, exist_ok=True)
    vid_id = get_video_roi_id(video_source)
    return os.path.join(DRAW_ROI_ID_DIR, f"red_light_{vid_id}.json")


def save_red_light_config(
    video_source: Union[str, int],
    stop_line: List[List[int]],
    right_turn_zone: Optional[List[List[int]]] = None,
    allow_right_turn: bool = False,
    frame_size: Tuple[int, int] = (1280, 720),
) -> str:
    """Lưu cấu hình vạch dừng và vùng rẽ phải theo ID riêng của video vào `data/draw_roi_id/`."""
    cfg_path = _get_red_light_config_path(video_source)
    payload = {
        "updated_at": datetime.datetime.now().isoformat(),
        "video_source": str(video_source),
        "frame_size": [int(frame_size[0]), int(frame_size[1])],
        "stop_line": [[int(p[0]), int(p[1])] for p in stop_line],
        "right_turn_zone": [[int(p[0]), int(p[1])] for p in (right_turn_zone or [])],
        "allow_right_turn": bool(allow_right_turn or (right_turn_zone and len(right_turn_zone) >= 3)),
    }
    with open(cfg_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=4, ensure_ascii=False)
    print(f"[RED LIGHT CONFIG] Saved stop-line config to: {cfg_path}")
    return cfg_path


def load_red_light_config(
    video_source: Union[str, int],
    target_size: Optional[Tuple[int, int]] = None,
) -> Optional[Dict[str, Any]]:
    """Nạp cấu hình vạch dừng & vùng rẽ phải đã lưu cho video (tự động scale theo độ phân giải)."""
    cfg_path = _get_red_light_config_path(video_source)
    if not os.path.exists(cfg_path):
        return None
    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        sl = data.get("stop_line", [])
        if len(sl) != 2:
            return None
        rtz = data.get("right_turn_zone", [])
        saved_size = data.get("frame_size")
        sx, sy = 1.0, 1.0
        if target_size and saved_size and len(saved_size) == 2 and saved_size[0] > 0 and saved_size[1] > 0:
            sx = float(target_size[0]) / float(saved_size[0])
            sy = float(target_size[1]) / float(saved_size[1])

        stop_line = [(int(round(p[0] * sx)), int(round(p[1] * sy))) for p in sl]
        rt_poly = (
            np.array([[int(round(p[0] * sx)), int(round(p[1] * sy))] for p in rtz], dtype=np.int32)
            if len(rtz) >= 3
            else None
        )
        print(f"[RED LIGHT CONFIG] Loaded saved stop-line config from: {cfg_path}")
        return {
            "stop_line": stop_line,
            "right_turn_zone": rt_poly,
            "allow_right_turn": bool(data.get("allow_right_turn", rt_poly is not None)),
        }
    except Exception as exc:
        print(f"[RED LIGHT CONFIG] Warning: failed to load {cfg_path}: {exc}")
        return None


def select_red_light_config_interactive(
    video_source: Union[str, int],
    force_redraw: bool = False,
) -> Optional[Dict[str, Any]]:
    """
    Cửa sổ vẽ trực quan vạch dừng (Stop Line) & vùng được phép rẽ phải khi đèn đỏ (Right-Turn Zone)
    cho bất kỳ video / camera stream nào.

    Hướng dẫn thao tác trên cửa sổ:
    - Chế độ 1 (STOP LINE - mặc định): Click chuột trái 2 điểm đầu-cuối của vạch dừng.
    - Nhấn phím 'R'                  : Chuyển sang vẽ Vùng được phép rẽ phải khi đèn đỏ (click >= 3 điểm).
    - Chuột phải / phím 'U'          : Hoàn tác điểm vừa chấm.
    - Phím 'C'                       : Xóa vẽ lại từ đầu.
    - Phím 'ENTER' / 'S' / SPACE     : Lưu cấu hình và bắt đầu chạy.
    - Phím 'ESC' / 'Q'               : Hủy.
    """
    stream = VideoStream(video_source)
    ret, base_frame = stream.read()
    width, height = stream.width, stream.height
    stream.release()
    if not ret or base_frame is None:
        raise IOError(f"Không thể đọc khung hình đầu tiên từ nguồn: {video_source}")

    if not force_redraw:
        existing = load_red_light_config(video_source, target_size=(width, height))
        if existing is not None:
            return existing

    # Thu nhỏ cửa sổ hiển thị nếu video > 1280px để dễ click chuột, rồi quy đổi lại tọa độ gốc
    disp_scale = min(1.0, 1280.0 / float(max(1, width)))
    disp_w, disp_h = int(width * disp_scale), int(height * disp_scale)

    stop_pts: List[Tuple[int, int]] = []
    rt_pts: List[Tuple[int, int]] = []
    mode = "STOP_LINE"  # "STOP_LINE" hoặc "RIGHT_TURN_ZONE"
    window_name = "Draw Stop Line & Right-Turn Zone"

    def mouse_cb(event, x, y, flags, param):
        orig_x = int(round(x / disp_scale))
        orig_y = int(round(y / disp_scale))
        if event == cv2.EVENT_LBUTTONDOWN:
            if mode == "STOP_LINE":
                if len(stop_pts) < 2:
                    stop_pts.append((orig_x, orig_y))
                else:
                    stop_pts[1] = (orig_x, orig_y)
            else:
                rt_pts.append((orig_x, orig_y))
        elif event == cv2.EVENT_RBUTTONDOWN:
            if mode == "STOP_LINE" and stop_pts:
                stop_pts.pop()
            elif mode == "RIGHT_TURN_ZONE" and rt_pts:
                rt_pts.pop()

    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(window_name, disp_w, disp_h)
    cv2.setMouseCallback(window_name, mouse_cb)

    print("=" * 72)
    print("  DRAW STOP LINE & RIGHT-TURN-ON-RED ZONE")
    print("  + Left-click 2 points : Draw Stop Line (Vạch dừng)")
    print("  + Press [R]           : Switch to draw Right-Turn-Allowed Zone (>= 3 pts)")
    print("  + Press [L]           : Switch back to Stop Line")
    print("  + Right-click / [U]   : Undo last point  |  [C]: Clear all")
    print("  + Press [ENTER] / [S] : Save and Start   |  [Q] / [ESC]: Cancel")
    print("=" * 72)

    saved_cfg: Optional[Dict[str, Any]] = None
    while True:
        vis = cv2.resize(base_frame, (disp_w, disp_h)) if disp_scale < 1.0 else base_frame.copy()

        # Vẽ vùng được phép rẽ phải (màu xanh ngọc bán trong suốt)
        if len(rt_pts) >= 2:
            scaled_rt = np.array([[int(p[0] * disp_scale), int(p[1] * disp_scale)] for p in rt_pts], dtype=np.int32)
            if len(rt_pts) >= 3:
                ov = vis.copy()
                cv2.fillPoly(ov, [scaled_rt], (255, 200, 0))
                cv2.addWeighted(ov, 0.25, vis, 0.75, 0, vis)
                cv2.polylines(vis, [scaled_rt], True, (255, 220, 0), 2, cv2.LINE_AA)
            else:
                cv2.polylines(vis, [scaled_rt], False, (255, 220, 0), 2, cv2.LINE_AA)
        for idx_p, p in enumerate(rt_pts):
            sp = (int(p[0] * disp_scale), int(p[1] * disp_scale))
            cv2.circle(vis, sp, 5, (255, 220, 0), -1)
            cv2.putText(vis, f"R{idx_p+1}", (sp[0] + 6, sp[1] - 6), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 220, 0), 1)

        # Vẽ vạch dừng (màu đỏ nổi bật)
        for idx_p, p in enumerate(stop_pts):
            sp = (int(p[0] * disp_scale), int(p[1] * disp_scale))
            cv2.circle(vis, sp, 6, (0, 0, 255), -1)
            cv2.circle(vis, sp, 9, (255, 255, 255), 1)
            cv2.putText(vis, f"S{idx_p+1}", (sp[0] + 8, sp[1] - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 255), 2)
        if len(stop_pts) == 2:
            p1 = (int(stop_pts[0][0] * disp_scale), int(stop_pts[0][1] * disp_scale))
            p2 = (int(stop_pts[1][0] * disp_scale), int(stop_pts[1][1] * disp_scale))
            cv2.line(vis, p1, p2, (0, 0, 255), 3, cv2.LINE_AA)

        # Thanh HUD hướng dẫn ngắn gọn tiếng Anh
        hud = vis.copy()
        cv2.rectangle(hud, (0, 0), (disp_w, 46), (20, 20, 20), -1)
        cv2.addWeighted(hud, 0.78, vis, 0.22, 0, vis)
        hud_txt = (
            f"MODE: {mode} | StopPts: {len(stop_pts)}/2 | RightZonePts: {len(rt_pts)} | "
            f"[R]: Right-Turn Zone | [L]: Stop Line | [U]: Undo | [C]: Clear | [ENTER/S]: Save"
        )
        cv2.putText(vis, hud_txt, (12, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (0, 240, 255), 1, cv2.LINE_AA)

        cv2.imshow(window_name, vis)
        key = cv2.waitKey(20) & 0xFF

        if key in (ord("r"), ord("R")):
            mode = "RIGHT_TURN_ZONE"
        elif key in (ord("l"), ord("L")):
            mode = "STOP_LINE"
        elif key in (ord("u"), ord("U")):
            if mode == "STOP_LINE" and stop_pts:
                stop_pts.pop()
            elif mode == "RIGHT_TURN_ZONE" and rt_pts:
                rt_pts.pop()
        elif key in (ord("c"), ord("C")):
            stop_pts.clear()
            rt_pts.clear()
            mode = "STOP_LINE"
        elif key in (13, 32, ord("s"), ord("S")):
            if len(stop_pts) < 2:
                print("[Warning] Please click 2 points to draw the Stop Line first!")
                continue
            rt_poly = np.array(rt_pts, dtype=np.int32) if len(rt_pts) >= 3 else None
            save_red_light_config(
                video_source=video_source,
                stop_line=[[p[0], p[1]] for p in stop_pts],
                right_turn_zone=[[p[0], p[1]] for p in rt_pts] if rt_poly is not None else [],
                allow_right_turn=(rt_poly is not None),
                frame_size=(width, height),
            )
            saved_cfg = {
                "stop_line": list(stop_pts),
                "right_turn_zone": rt_poly,
                "allow_right_turn": (rt_poly is not None),
            }
            break
        elif key in (27, ord("q"), ord("Q")):
            break

    cv2.destroyWindow(window_name)
    return saved_cfg


class TrafficLightDetector:
    """
    Bộ phát hiện và nhận diện màu đèn giao thông (RED / YELLOW / GREEN).
    Kết hợp YOLO phát hiện cụm đèn + phân tích 3 vùng đèn (Top=RED, Mid=YELLOW, Bot=GREEN)
    trên không gian màu HSV và bộ lọc làm mượt theo thời gian.
    """

    def __init__(
        self,
        vehicle_model: YOLO,
        device: Union[int, str] = 0,
        manual_box: Optional[Tuple[int, int, int, int]] = None,
        smooth_window: int = 5,
        redetect_interval: int = 60,
    ):
        self.model = vehicle_model
        self.device = device
        self.manual_box = manual_box
        self.active_box: Optional[Tuple[int, int, int, int]] = manual_box
        self.candidate_boxes: List[Tuple[int, int, int, int]] = []
        self.state_history: deque = deque(maxlen=max(1, smooth_window))
        self.redetect_interval = max(10, redetect_interval)
        self.current_state: str = "UNKNOWN"
        self.current_scores: Dict[str, int] = {"RED": 0, "YELLOW": 0, "GREEN": 0}

    @staticmethod
    def classify_crop(crop: np.ndarray) -> Tuple[str, int, Dict[str, int]]:
        """
        Phân loại màu đèn trên 1 vùng ảnh đèn giao thông bằng kết hợp vị trí 3 bóng + HSV.
        - Đèn dọc (H >= W): Trên = ĐỎ, Giữa = VÀNG, Dưới = XANH.
        - Đèn ngang (W > H * 1.25): Trái = ĐỎ, Giữa = VÀNG, Phải = XANH.
        """
        if crop is None or crop.size == 0:
            return "UNKNOWN", 0, {"RED": 0, "YELLOW": 0, "GREEN": 0}

        h, w = crop.shape[:2]
        if h < 12 or w < 8:
            return "UNKNOWN", 0, {"RED": 0, "YELLOW": 0, "GREEN": 0}

        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)

        mx = max(1, int(w * 0.10))
        my = max(1, int(h * 0.05))
        inner = hsv[my : max(my + 3, h - my), mx : max(mx + 3, w - mx)]
        ih, iw = inner.shape[:2]

        if iw > ih * 1.25:
            t1, t2 = iw // 3, (2 * iw) // 3
            z_red, z_yel, z_grn = inner[:, :t1], inner[:, t1:t2], inner[:, t2:]
        else:
            t1, t2 = ih // 3, (2 * ih) // 3
            z_red, z_yel, z_grn = inner[:t1, :], inner[t1:t2, :], inner[t2:, :]

        red_mask = cv2.inRange(z_red, (0, 80, 120), (14, 255, 255)) | cv2.inRange(
            z_red, (165, 80, 120), (180, 255, 255)
        )
        yel_mask = cv2.inRange(z_yel, (5, 80, 120), (40, 255, 255))
        grn_mask = cv2.inRange(z_grn, (38, 60, 100), (98, 255, 255))

        r_score = int(np.count_nonzero(red_mask))
        y_score = int(np.count_nonzero(yel_mask))
        g_score = int(np.count_nonzero(grn_mask))

        scores = {"RED": r_score, "YELLOW": y_score, "GREEN": g_score}
        best_state = max(scores, key=scores.get)
        best_val = scores[best_state]

        min_pixels = max(12, int((ih * iw) * 0.015))
        if best_val < min_pixels:
            return "UNKNOWN", 0, scores

        return best_state, best_val, scores

    def _detect_traffic_light_boxes(self, frame: np.ndarray) -> List[Tuple[int, int, int, int]]:
        res = self.model(
            frame, device=self.device, conf=0.15, classes=[9], verbose=False
        )[0]
        boxes: List[Tuple[int, int, int, int]] = []
        if res.boxes is not None and len(res.boxes) > 0:
            h_f, w_f = frame.shape[:2]
            for b in res.boxes:
                x1, y1, x2, y2 = [int(v) for v in b.xyxy[0].cpu().numpy().tolist()]
                x1, y1 = max(0, x1), max(0, y1)
                x2, y2 = min(w_f, x2), min(h_f, y2)
                if (x2 - x1) >= 12 and (y2 - y1) >= 20:
                    boxes.append((x1, y1, x2, y2))
        return boxes

    def update(self, frame: np.ndarray, frame_idx: int) -> Dict[str, Any]:
        if self.manual_box is not None:
            self.candidate_boxes = [self.manual_box]
            self.active_box = self.manual_box
        elif not self.candidate_boxes or (frame_idx % self.redetect_interval == 1):
            detected = self._detect_traffic_light_boxes(frame)
            if detected:
                self.candidate_boxes = detected

        best_state = "UNKNOWN"
        best_strength = 0
        best_box = self.active_box
        best_scores = {"RED": 0, "YELLOW": 0, "GREEN": 0}

        for bx in self.candidate_boxes:
            x1, y1, x2, y2 = bx
            crop = frame[y1:y2, x1:x2]
            state, strength, scores = self.classify_crop(crop)
            if state != "UNKNOWN" and strength > best_strength:
                best_state = state
                best_strength = strength
                best_box = bx
                best_scores = scores

        if best_box is not None:
            self.active_box = best_box

        if best_state != "UNKNOWN":
            self.state_history.append(best_state)
            self.current_state = Counter(self.state_history).most_common(1)[0][0]
            self.current_scores = best_scores
        elif not self.state_history:
            self.current_state = "UNKNOWN"

        return {
            "state": self.current_state,
            "raw_state": best_state,
            "box": self.active_box,
            "color": LIGHT_COLORS_BGR.get(self.current_state, LIGHT_COLORS_BGR["UNKNOWN"]),
            "scores": self.current_scores,
        }


def _safe_read_plate_ocr(plate_crop: np.ndarray) -> Tuple[Optional[str], float]:
    try:
        from core.event_handlers.license_plate_detector.util import read_license_plate

        text, score = read_license_plate(plate_crop)
        return text, float(score or 0.0)
    except Exception as exc:
        if not getattr(_safe_read_plate_ocr, "_warned", False):
            print(f"[OCR WARNING] PaddleOCR unavailable ({exc}). Violation frames & plate crops will still be saved.")
            setattr(_safe_read_plate_ocr, "_warned", True)
        return None, 0.0


def _detect_plate_on_vehicle(
    frame: np.ndarray,
    veh_bbox: List[float],
    plate_model: YOLO,
    device: Union[int, str],
    conf_plate: float = 0.20,
    veh_type: str = "vehicle",
    other_vehicle_boxes: Optional[List[List[float]]] = None,
) -> Optional[Dict[str, Any]]:
    """
    Phát hiện biển số trực tiếp trên vùng ảnh cắt của phương tiện ở độ phân giải gốc.
    Chống cướp nhầm biển số của xe máy/xe khác chạy sát bên hông ô tô bằng 3 lớp lọc:
    1. Không nới rộng ngang (pad_x=0) cho ô tô/xe tải/xe buýt để không ôm sang xe bên cạnh.
    2. Loại bỏ ứng viên biển số có tâm nằm bên trong khung của xe khác có diện tích nhỏ hơn (như xe máy).
    3. Ưu tiên ứng viên nằm gần trục tâm ngang thân xe (loại bỏ box rìa sát mép hoặc quá hẹp).
    """
    h_f, w_f = frame.shape[:2]
    vx1, vy1, vx2, vy2 = [int(v) for v in veh_bbox]
    vw = max(1.0, float(vx2 - vx1))
    vh = max(1.0, float(vy2 - vy1))
    veh_area = vw * vh

    is_large_veh = veh_type in ("car", "bus", "truck")
    pad_x = 0 if is_large_veh else max(6, int(vw * 0.08))
    pad_y = max(4, int(vh * 0.04)) if is_large_veh else max(8, int(vh * 0.08))

    rx1 = max(0, vx1 - pad_x)
    ry1 = max(0, vy1 - pad_y)
    rx2 = min(w_f, vx2 + pad_x)
    ry2 = min(h_f, vy2 + pad_y)

    veh_crop = frame[ry1:ry2, rx1:rx2]
    if veh_crop.size == 0 or (rx2 - rx1) < 20 or (ry2 - ry1) < 20:
        return None

    res = plate_model(
        veh_crop, device=device, conf=conf_plate, iou=0.45, verbose=False
    )[0]
    if res.boxes is None or len(res.boxes) == 0:
        return None

    best_candidate = None
    best_rank = -1.0

    for b in res.boxes:
        c = float(b.conf[0].cpu().numpy())
        px1, py1, px2, py2 = [int(v) for v in b.xyxy[0].cpu().numpy().tolist()]
        abs_x1 = max(0, rx1 + px1)
        abs_y1 = max(0, ry1 + py1)
        abs_x2 = min(w_f, rx1 + px2)
        abs_y2 = min(h_f, ry1 + py2)

        pw = max(1, abs_x2 - abs_x1)
        ph = max(1, abs_y2 - abs_y1)
        # Loại bỏ khung biển số méo/quá dẹt dọc (như khe sát mép ảnh)
        if (pw / float(ph)) < 0.65:
            continue

        pcx = (abs_x1 + abs_x2) / 2.0
        pcy = (abs_y1 + abs_y2) / 2.0
        rel_cx = (pcx - vx1) / vw
        rel_cy = (pcy - vy1) / vh

        # Đối với ô tô/xe tải/xe buýt: biển số phải nằm gọn bên trong bề ngang thân xe (không ở rìa ngoài)
        if is_large_veh and (rel_cx < 0.14 or rel_cx > 0.86 or rel_cy < 0.25):
            continue

        # Chống cướp biển số của xe máy/xe khác nằm đè hoặc sát bên:
        # Nếu tâm biển số nằm trong bbox của một xe khác có diện tích nhỏ hơn -> bỏ qua!
        if other_vehicle_boxes:
            belongs_to_smaller = False
            for ob in other_vehicle_boxes:
                ox1, oy1, ox2, oy2 = ob
                oarea = max(1.0, (ox2 - ox1) * (oy2 - oy1))
                if oarea < veh_area * 0.90 and (ox1 <= pcx <= ox2) and (oy1 <= pcy <= oy2):
                    belongs_to_smaller = True
                    break
            if belongs_to_smaller:
                continue

        # Chấm điểm ưu tiên ứng viên nằm gần trục giữa ngang thân xe (0.50)
        center_bonus = max(0.2, 1.0 - abs(rel_cx - 0.50) * 1.4)
        rank = c * center_bonus
        if rank > best_rank:
            best_rank = rank
            best_candidate = (abs_x1, abs_y1, abs_x2, abs_y2, c)

    if best_candidate is None:
        return None

    abs_x1, abs_y1, abs_x2, abs_y2, best_conf = best_candidate

    margin = 4
    cx1, cy1 = max(0, abs_x1 - margin), max(0, abs_y1 - margin)
    cx2, cy2 = min(w_f, abs_x2 + margin), min(h_f, abs_y2 + margin)
    plate_crop = frame[cy1:cy2, cx1:cx2]
    if plate_crop.size == 0:
        return None

    text, text_score = _safe_read_plate_ocr(plate_crop)
    rel_bbox = (
        max(0.0, min(1.0, (abs_x1 - vx1) / vw)),
        max(0.0, min(1.0, (abs_y1 - vy1) / vh)),
        max(0.0, min(1.0, (abs_x2 - vx1) / vw)),
        max(0.0, min(1.0, (abs_y2 - vy1) / vh)),
    )
    return {
        "bbox": [abs_x1, abs_y1, abs_x2, abs_y2],
        "rel_bbox": rel_bbox,
        "bbox_score": round(best_conf, 4),
        "text": text,
        "text_score": round(text_score, 4),
        "crop": plate_crop,
    }


def _project_plate_bbox(
    veh_bbox: List[float],
    rel_bbox: Optional[Tuple[float, float, float, float]],
) -> Optional[List[int]]:
    """Chiếu lại tọa độ khung biển số theo tỷ lệ tương đối lên bbox hiện tại của xe (chống rớt khung về phía sau)."""
    if rel_bbox is None:
        return None
    vx1, vy1, vx2, vy2 = veh_bbox
    vw = max(1.0, float(vx2 - vx1))
    vh = max(1.0, float(vy2 - vy1))
    px1 = int(round(vx1 + rel_bbox[0] * vw))
    py1 = int(round(vy1 + rel_bbox[1] * vh))
    px2 = int(round(vx1 + rel_bbox[2] * vw))
    py2 = int(round(vy1 + rel_bbox[3] * vh))
    if px2 <= px1 or py2 <= py1:
        return None
    return [px1, py1, px2, py2]


def _draw_vehicle_and_plate(
    frame: np.ndarray,
    veh_bbox: List[float],
    plate_bbox: Optional[List[int]],
    status_label: str,
    plate_text: Optional[str],
    box_color: Tuple[int, int, int],
    is_violator: bool = False,
    txt_color: Tuple[int, int, int] = (255, 255, 255),
) -> None:
    """
    Vẽ khung xe gọn đẹp, dễ nhìn (khung viền mảnh + 4 góc nhấn đậm + nhãn biển số tách riêng rõ nét).
    """
    h_f, w_f = frame.shape[:2]
    x1, y1, x2, y2 = [int(round(v)) for v in veh_bbox]
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(w_f - 1, x2), min(h_f - 1, y2)
    if x2 <= x1 or y2 <= y1:
        return

    # Nếu là xe vi phạm: phủ lớp đỏ mờ rất nhẹ bên trong khung để nổi bật ngay lập tức
    if is_violator:
        roi = frame[y1:y2, x1:x2]
        if roi.size > 0:
            tint = np.full_like(roi, (0, 0, 220))
            cv2.addWeighted(tint, 0.16, roi, 0.84, 0, roi)

    # Khung viền chính mảnh + 4 góc chữ L đậm nét (hiện đại, không che khuất xe)
    base_thick = 2 if is_violator else 1
    corner_thick = 4 if is_violator else 3
    corner_len = max(12, min(28, int(min(x2 - x1, y2 - y1) * 0.22)))

    cv2.rectangle(frame, (x1, y1), (x2, y2), box_color, base_thick, cv2.LINE_AA)
    # 4 góc nhấn
    cv2.line(frame, (x1, y1), (x1 + corner_len, y1), box_color, corner_thick, cv2.LINE_AA)
    cv2.line(frame, (x1, y1), (x1, y1 + corner_len), box_color, corner_thick, cv2.LINE_AA)
    cv2.line(frame, (x2, y1), (x2 - corner_len, y1), box_color, corner_thick, cv2.LINE_AA)
    cv2.line(frame, (x2, y1), (x2, y1 + corner_len), box_color, corner_thick, cv2.LINE_AA)
    cv2.line(frame, (x1, y2), (x1 + corner_len, y2), box_color, corner_thick, cv2.LINE_AA)
    cv2.line(frame, (x1, y2), (x1, y2 - corner_len), box_color, corner_thick, cv2.LINE_AA)
    cv2.line(frame, (x2, y2), (x2 - corner_len, y2), box_color, corner_thick, cv2.LINE_AA)
    cv2.line(frame, (x2, y2), (x2, y2 - corner_len), box_color, corner_thick, cv2.LINE_AA)

    # (Đã ẩn khung chữ nhật bao quanh biển số để khung hình gọn gàng hơn)

    font = cv2.FONT_HERSHEY_SIMPLEX
    scale_status = 0.62 if w_f >= 1920 else 0.48
    scale_plate = 0.72 if w_f >= 1920 else 0.56
    thick_status = 2 if w_f >= 1920 else 1
    thick_plate = 2

    # Nhãn trạng thái / loại xe ngay trên đỉnh khung xe
    (sw, sh), _ = cv2.getTextSize(status_label, font, scale_status, thick_status)
    pad_x, pad_y = 6, 5
    st_y2 = max(sh + pad_y * 2 + 2, y1 - 4)
    st_y1 = st_y2 - sh - pad_y * 2
    st_x2 = min(w_f - 1, x1 + sw + pad_x * 2)
    cv2.rectangle(frame, (x1, st_y1), (st_x2, st_y2), box_color, -1)
    cv2.putText(
        frame,
        status_label,
        (x1 + pad_x, st_y2 - pad_y),
        font,
        scale_status,
        txt_color,
        thick_status,
        cv2.LINE_AA,
    )

    # Thẻ biển số màu trắng viền đậm nổi bật ngay phía trên nhãn trạng thái (giống biển số thật, rất dễ đọc)
    if plate_text and plate_text != "UNREAD":
        (pw, ph), _ = cv2.getTextSize(plate_text, font, scale_plate, thick_plate)
        pl_y2 = max(ph + pad_y * 2 + 2, st_y1 - 3)
        pl_y1 = pl_y2 - ph - pad_y * 2
        pl_x2 = min(w_f - 1, x1 + pw + pad_x * 2 + 4)
        cv2.rectangle(frame, (x1, pl_y1), (pl_x2, pl_y2), (255, 255, 255), -1)
        cv2.rectangle(frame, (x1, pl_y1), (pl_x2, pl_y2), box_color, 2)
        cv2.putText(
            frame,
            plate_text,
            (x1 + pad_x + 2, pl_y2 - pad_y),
            font,
            scale_plate,
            (15, 15, 15),
            thick_plate,
            cv2.LINE_AA,
        )


def _deduplicate_nested_vehicles(
    raw_items: List[Dict[str, Any]],
    plate_cache: Optional[Dict[int, Dict[str, Any]]] = None,
    violators: Optional[Dict[int, Dict[str, Any]]] = None,
    iou_thresh: float = 0.40,
    contain_thresh: float = 0.70,
) -> List[Dict[str, Any]]:
    """
    Loại bỏ các khung xe bị nhận diện trùng / lồng nhau trên cùng 1 phương tiện
    (đặc biệt là xe máy bị YOLO bắt thành 2 khung: 1 khung ôm cả người+xe và 1 khung nhỏ ôm riêng đuôi xe).
    - Nếu 2 khung cùng loại (hoặc đều thuộc nhóm xe 2 bánh) có IoU >= 0.40 HOẶC tỷ lệ lồng nhau >= 70%:
      gộp thành 1 khung duy nhất (lấy khung bao lớn hơn, đồng thời giữ lại track_id/biển số tốt nhất).
    """
    if len(raw_items) <= 1:
        return raw_items

    def _area(b: List[float]) -> float:
        return max(1.0, (b[2] - b[0]) * (b[3] - b[1]))

    def _inter(a: List[float], b: List[float]) -> float:
        ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
        ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
        return max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)

    two_wheelers = {"motorcycle", "bicycle"}

    # Ưu tiên giữ khung lớn hơn (ôm trọn cả người và xe) trước
    ordered = sorted(raw_items, key=lambda d: _area(d["bbox"]), reverse=True)
    kept: List[Dict[str, Any]] = []

    for item in ordered:
        b = item["bbox"]
        vt = item["vehicle_type"]
        tid = item["track_id"]
        merged = False

        for k in kept:
            kb = k["bbox"]
            kvt = k["vehicle_type"]
            same_group = (vt == kvt) or (vt in two_wheelers and kvt in two_wheelers)
            if not same_group:
                continue

            inter = _inter(b, kb)
            if inter <= 0.0:
                continue
            a1, a2 = _area(b), _area(kb)
            iou = inter / max(1.0, a1 + a2 - inter)
            containment = inter / min(a1, a2)

            if iou >= iou_thresh or containment >= contain_thresh:
                # Gộp sang khung bao lớn hơn `k`: nếu khung nhỏ `item` có biển số tốt hơn -> chuyển sang `k`
                ktid = k["track_id"]
                if plate_cache is not None and tid in plate_cache:
                    p_small = plate_cache[tid]
                    p_big = plate_cache.get(ktid)
                    if p_big is None or (
                        p_small.get("text")
                        and p_small.get("text_score", 0.0) > p_big.get("text_score", -1.0)
                    ):
                        plate_cache[ktid] = p_small
                # Nếu khung nhỏ đã là violator và khung lớn chưa -> giữ track_id của violator với bbox lớn
                if violators is not None and tid in violators and ktid not in violators:
                    k["track_id"] = tid
                merged = True
                break

        if not merged:
            kept.append(item)

    return kept


def _fast_vehicle_in_zone(
    bbox: List[float],
    polygon: Optional[np.ndarray],
    zone_aabb: Optional[Tuple[int, int, int, int]],
) -> bool:
    """
    Kiểm tra siêu nhanh (O(1) AABB pre-filter + tối đa 3 điểm) xem xe đang xem xét vi phạm
    có đi vào vùng cho vượt hay không — đảm bảo giữ FPS cao.
    """
    if polygon is None or zone_aabb is None:
        return False
    x1, y1, x2, y2 = bbox
    zx1, zy1, zx2, zy2 = zone_aabb
    if x2 < zx1 or x1 > zx2 or y2 < zy1 or y1 > zy2:
        return False
    cx, cy = (x1 + x2) * 0.5, (y1 + y2) * 0.5
    if cv2.pointPolygonTest(polygon, (cx, cy), False) >= 0:
        return True
    if cv2.pointPolygonTest(polygon, (cx, y2), False) >= 0:
        return True
    return cv2.pointPolygonTest(polygon, (cx, y1), False) >= 0


def _is_turning_right(
    cross_pt: Tuple[float, float],
    curr_pt: Tuple[float, float],
    direction: str,
    frame_width: int,
) -> bool:
    """
    Kiểm tra quỹ đạo xe sau khi vượt vạch dừng có đang rẽ phải hay không:
    - direction='up'   (xe đi từ dưới lên trên): rẽ phải là dịch chuyển mạnh sang PHẢI (+X).
    - direction='down' (xe đi từ trên xuống dưới): rẽ phải (theo chiều tài xế) là dịch chuyển mạnh sang TRÁI màn hình (-X).
    """
    dx = curr_pt[0] - cross_pt[0]
    dy = curr_pt[1] - cross_pt[1]
    min_dx = max(45.0, frame_width * 0.045)

    if direction == "up":
        return dx >= min_dx and dx >= abs(dy) * 0.70
    if direction == "down":
        return dx <= -min_dx and abs(dx) >= abs(dy) * 0.70
    # direction == "both": kiểm tra theo chiều di chuyển thực tế dy
    if dy < 0:
        return dx >= min_dx and dx >= abs(dy) * 0.70
    return dx <= -min_dx and abs(dx) >= abs(dy) * 0.70


def stream_red_light_violation(
    source: Optional[Union[str, int]] = None,
    roi_source: Optional[Union[str, int]] = None,
    stop_line: Optional[List[Tuple[int, int]]] = None,
    stop_line_ratio: float = 0.594,
    stop_line_y: Optional[int] = None,
    right_turn_zone: Optional[np.ndarray] = None,
    allow_right_turn: bool = False,
    right_turn_confirm_sec: float = 0.8,
    draw_line: bool = False,
    redraw_line: bool = False,
    direction: str = "up",
    tl_box: Optional[Tuple[int, int, int, int]] = None,
    vehicle_model_path: str = YOLO_VEHICLE_MODEL,
    plate_model_path: str = LICENSE_PLATE_MODEL,
    tracker_config: str = BYTETRACK_CONFIG,
    conf_vehicle: float = 0.25,
    conf_plate: float = 0.20,
    violations_csv_path: str = RED_LIGHT_VIOLATIONS_CSV,
    snapshot_dir: str = os.path.join(LICENSE_DATA_DIR, "violations"),
    skip_frames: int = 0,
    max_frames: int = 0,
    threaded: bool = False,
):
    """
    Generator stream phát hiện vượt đèn đỏ & nhận diện biển số từ MỌI nguồn đầu vào
    (File video, Webcam, RTSP, HTTP/HLS, YouTube).

    - Hỗ trợ vẽ vạch dừng tùy ý (`draw_line=True` hoặc tự động nạp cấu hình đã lưu theo Video ID).
    - Hỗ trợ loại bỏ xe rẽ phải khi đèn đỏ được phép (`allow_right_turn=True` và/hoặc `right_turn_zone`).
    """
    resolved_src = resolve_video_source(source, fallback=SAMPLE_VIDEO_RED_LIGHT)
    live_mode = is_live_stream(resolved_src)
    device = 0 if torch.cuda.is_available() else "cpu"

    # Nạp hoặc vẽ vạch dừng & vùng rẽ phải theo Video ID (ưu tiên roi_source gốc cho link YouTube)
    roi_key_src = roi_source if roi_source is not None else resolved_src
    cfg_loaded = None
    if draw_line or redraw_line:
        cfg_loaded = select_red_light_config_interactive(roi_key_src, force_redraw=redraw_line)

    vehicle_model = YOLO(vehicle_model_path)
    plate_model = YOLO(plate_model_path)
    stream = VideoStream(resolved_src, reconnect=live_mode, threaded=threaded and live_mode)

    width, height = stream.width, stream.height
    fps = stream.fps

    if cfg_loaded is None and stop_line is None and stop_line_y is None:
        cfg_loaded = load_red_light_config(roi_key_src, target_size=(width, height))

    if stop_line is not None and len(stop_line) == 2:
        sl_p1, sl_p2 = (int(stop_line[0][0]), int(stop_line[0][1])), (int(stop_line[1][0]), int(stop_line[1][1]))
    elif cfg_loaded is not None:
        sl_p1, sl_p2 = cfg_loaded["stop_line"][0], cfg_loaded["stop_line"][1]
    else:
        ly = int(stop_line_y) if stop_line_y is not None else int(height * stop_line_ratio)
        sl_p1, sl_p2 = (0, ly), (width, ly)

    if right_turn_zone is None and cfg_loaded is not None:
        right_turn_zone = cfg_loaded.get("right_turn_zone")

    has_exempt_zone = right_turn_zone is not None and len(right_turn_zone) >= 3
    exempt_zone_aabb: Optional[Tuple[int, int, int, int]] = None
    if has_exempt_zone and right_turn_zone is not None:
        exempt_zone_aabb = (
            int(right_turn_zone[:, 0].min()),
            int(right_turn_zone[:, 1].min()),
            int(right_turn_zone[:, 0].max()),
            int(right_turn_zone[:, 1].max()),
        )
    effective_allow_rt = bool(allow_right_turn or has_exempt_zone)
    # Nếu có vẽ vùng cho vượt (rẽ trái / rẽ phải), chờ tối đa 5.0s trước khi chốt vi phạm
    # để chắc chắn xe không đi vào vùng cho vượt rồi mới ghi DB & gửi thông báo Telegram
    effective_confirm_sec = max(float(right_turn_confirm_sec), 5.0) if has_exempt_zone else float(right_turn_confirm_sec)
    confirm_delay_frames = max(3, int(fps * effective_confirm_sec)) if effective_allow_rt else 0

    tl_detector = TrafficLightDetector(
        vehicle_model=vehicle_model,
        device=device,
        manual_box=tl_box,
        smooth_window=5,
        redetect_interval=60,
    )

    # Trạng thái theo dõi phương tiện
    prev_foot_pt: Dict[int, Tuple[float, float]] = {}
    plate_cache: Dict[int, Dict[str, Any]] = {}
    plate_votes: Dict[int, Dict[str, float]] = {}       # Bầu chọn đa khung hình: tid -> {plate_text: total_weight}
    plate_read_counts: Dict[int, int] = {}              # Số lần đã đọc OCR thành công của từng tid
    last_ocr_frame: Dict[int, int] = {}                 # Giãn cách khung hình chạy OCR để giữ FPS cao
    pending_violators: Dict[int, Dict[str, Any]] = {}  # Chờ xác nhận có đi vào vùng cho vượt không
    exempted_right_turn: Set[int] = set()              # Xe đã được miễn trừ do đi vào vùng cho vượt
    violators: Dict[int, Dict[str, Any]] = {}
    violation_counter = 0

    def _plate_rank(text: Optional[str], score: float, v_type: str) -> float:
        if not text or text == "UNREAD":
            return 0.0
        alnum = "".join(c for c in text if c.isascii() and c.isalnum())
        n = len(alnum)
        # Xe máy VN luôn có 8 ký tự (biển 4 số: 75-H18965) hoặc 9 ký tự (biển 5 số: 75-G107682)
        if v_type == "motorcycle":
            if n == 9:
                return score * 1.30
            if n == 8:
                return score * 1.15
            return score * 0.55
        if n in (8, 9):
            return score * 1.20
        if n == 7:
            return score * 1.05
        return score * 0.60

    os.makedirs(snapshot_dir, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(violations_csv_path)), exist_ok=True)

    line_mid_y = (sl_p1[1] + sl_p2[1]) / 2.0
    plate_zone_top = max(0, int(line_mid_y - height * 0.35))
    plate_zone_bot = min(height, int(line_mid_y + height * 0.35))

    csv_fieldnames = [
        "violation_id",
        "frame_nmr",
        "time_sec",
        "track_id",
        "vehicle_type",
        "light_state",
        "license_number",
        "license_score",
        "vehicle_bbox",
        "plate_bbox",
        "snapshot_path",
    ]

    def _flush_violations_csv() -> None:
        with open(violations_csv_path, "w", newline="", encoding="utf-8") as f:
            writer_csv = csv.DictWriter(f, fieldnames=csv_fieldnames, extrasaction="ignore")
            writer_csv.writeheader()
            for rec in violators.values():
                writer_csv.writerow(rec)

    def _revoke_violation(tid: int) -> bool:
        """Hủy sai phạm của xe đã vượt đèn đỏ nhưng sau đó đi vào vùng cho vượt (rẽ trái/rẽ phải)."""
        rec = violators.pop(tid, None)
        exempted_right_turn.add(tid)
        if rec is None:
            return False
        snap_path = rec.get("snapshot_path")
        if snap_path and os.path.exists(snap_path):
            try:
                os.remove(snap_path)
            except OSError:
                pass
            plate_snap = snap_path.replace(f"_f{rec.get('frame_nmr')}.jpg", "_plate.jpg")
            if plate_snap != snap_path and os.path.exists(plate_snap):
                try:
                    os.remove(plate_snap)
                except OSError:
                    pass
        _flush_violations_csv()
        return True

    def _plate_crop_quality(crop: Optional[np.ndarray]) -> float:
        """Đo chất lượng ảnh crop biển số (diện tích × độ nét Laplacian) để ưu tiên frame gần/rõ nét nhất."""
        if crop is None or crop.size == 0:
            return 0.2
        ch, cw = crop.shape[:2]
        area_factor = min(3.5, max(0.25, (ch * cw) / 2500.0))
        try:
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
            sharp = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        except Exception:
            sharp = 100.0
        sharp_factor = min(2.5, max(0.25, sharp / 150.0))
        return area_factor * sharp_factor

    def _commit_violation(tid: int, cand: Dict[str, Any]) -> Dict[str, Any]:
        nonlocal violation_counter
        violation_counter += 1
        c_plate = plate_cache.get(tid) or cand.get("plate_info")
        plate_text = (c_plate.get("text") if c_plate else None) or "UNREAD"
        plate_score = (c_plate.get("text_score") if c_plate else 0.0) or 0.0
        # Ưu tiên kết quả OCR đọc trực tiếp từ chính ảnh crop nét nhất (best_quality) nếu đạt độ tin cậy >= 0.88
        if c_plate and c_plate.get("best_text") and float(c_plate.get("best_text_score", 0.0)) >= 0.88:
            plate_text = str(c_plate["best_text"])
            plate_score = float(c_plate["best_text_score"])
        plate_bbox = (c_plate.get("bbox") if c_plate else [0, 0, 0, 0])
        vx1, vy1, vx2, vy2 = cand["vehicle_bbox"]
        f_idx = cand["frame_nmr"]

        snap_name = f"violation_{violation_counter:03d}_id{tid}_f{f_idx}.jpg"
        snap_path = os.path.join(snapshot_dir, snap_name)
        ev_img = cand["raw_frame"].copy()
        cv2.line(ev_img, sl_p1, sl_p2, (0, 0, 255), 4)
        cv2.rectangle(ev_img, (int(vx1), int(vy1)), (int(vx2), int(vy2)), (0, 0, 255), 4)
        cv2.putText(
            ev_img,
            f"RED LIGHT VIOLATION | ID #{tid} | {plate_text}",
            (int(vx1), max(40, int(vy1) - 15)),
            cv2.FONT_HERSHEY_SIMPLEX,
            1.0,
            (0, 0, 255),
            3,
        )
        ok_ev, ev_buf = cv2.imencode(".jpg", ev_img, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        if ok_ev:
            with open(snap_path, "wb") as f_ev:
                f_ev.write(ev_buf.tobytes())

        if c_plate is not None and c_plate.get("crop") is not None:
            crop_name = f"violation_{violation_counter:03d}_id{tid}_plate.jpg"
            ok_cr, cr_buf = cv2.imencode(".jpg", c_plate["crop"], [int(cv2.IMWRITE_JPEG_QUALITY), 95])
            if ok_cr:
                with open(os.path.join(snapshot_dir, crop_name), "wb") as f_cr:
                    f_cr.write(cr_buf.tobytes())

        record = {
            "violation_id": violation_counter,
            "frame_nmr": f_idx,
            "time_sec": round(f_idx / max(1.0, fps), 2),
            "track_id": tid,
            "vehicle_type": cand["vehicle_type"],
            "light_state": "RED",
            "license_number": plate_text,
            "license_score": round(float(plate_score), 4),
            "best_quality": float(c_plate.get("best_quality", 0.0)) if c_plate else 0.0,
            "vehicle_bbox": f"[{int(vx1)} {int(vy1)} {int(vx2)} {int(vy2)}]",
            "plate_bbox": f"[{int(plate_bbox[0])} {int(plate_bbox[1])} {int(plate_bbox[2])} {int(plate_bbox[3])}]",
            "snapshot_path": snap_path,
        }
        violators[tid] = record
        _flush_violations_csv()
        return record

    try:
        for idx, frame in stream.iter_frames(skip_frames=skip_frames):
            t0 = time.time()
            raw_frame = frame.copy()
            new_violations: List[Dict[str, Any]] = []
            updated_violations: List[Dict[str, Any]] = []
            revoked_track_ids: List[int] = []
            active_tids_this_frame: Set[int] = set()

            # 1. Xác định trạng thái đèn giao thông (RED / YELLOW / GREEN)
            light_info = tl_detector.update(raw_frame, frame_idx=idx)
            light_state = light_info["state"]
            light_color = light_info["color"]

            # 2. Phát hiện & theo dõi phương tiện bằng ByteTrack (bật agnostic_nms chống trùng lặp đa class)
            track_kwargs = {
                "source": raw_frame,
                "device": device,
                "conf": conf_vehicle,
                "iou": 0.40,
                "agnostic_nms": True,
                "classes": TARGET_VEHICLES,
                "persist": True,
                "verbose": False,
            }
            if tracker_config and os.path.exists(tracker_config):
                track_kwargs["tracker"] = tracker_config

            tracked_res = vehicle_model.track(**track_kwargs)[0]

            # Vẽ vùng được phép rẽ phải khi đèn đỏ (nếu có)
            if right_turn_zone is not None and len(right_turn_zone) >= 3:
                ov = frame.copy()
                cv2.fillPoly(ov, [right_turn_zone], (255, 200, 0))
                cv2.addWeighted(ov, 0.22, frame, 0.78, 0, frame)
                cv2.polylines(frame, [right_turn_zone], True, (255, 220, 0), 2, cv2.LINE_AA)
                top_rt = right_turn_zone[int(np.argmin(right_turn_zone[:, 1]))]
                cv2.putText(
                    frame,
                    "EXEMPT ZONE (ALLOWED)",
                    (max(10, int(top_rt[0]) - 60), max(28, int(top_rt[1]) - 8)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.65,
                    (255, 220, 0),
                    2,
                    cv2.LINE_AA,
                )

            # Vẽ vạch dừng (Stop Line) đổi màu theo đèn giao thông
            cv2.line(frame, sl_p1, sl_p2, light_color, 4, cv2.LINE_AA)
            cv2.putText(
                frame,
                f"STOP LINE [{light_state}]",
                (min(sl_p1[0], sl_p2[0]) + 15, max(30, min(sl_p1[1], sl_p2[1]) - 12)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.85 if width >= 1920 else 0.55,
                light_color,
                2,
                cv2.LINE_AA,
            )

            # Vẽ khung đèn giao thông
            if light_info["box"] is not None:
                lx1, ly1, lx2, ly2 = light_info["box"]
                cv2.rectangle(frame, (lx1, ly1), (lx2, ly2), light_color, 3)
                cv2.putText(
                    frame,
                    f"LIGHT: {light_state}",
                    (max(10, lx1 - 120), max(30, ly1 - 10)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.8 if width >= 1920 else 0.55,
                    light_color,
                    2,
                    cv2.LINE_AA,
                )

            if tracked_res.boxes is not None and len(tracked_res.boxes) > 0:
                boxes_xyxy = tracked_res.boxes.xyxy.cpu().numpy()
                clss = tracked_res.boxes.cls.cpu().numpy().astype(int)
                ids = (
                    tracked_res.boxes.id.cpu().numpy().astype(int)
                    if tracked_res.boxes.id is not None
                    else np.arange(len(boxes_xyxy))
                )

                raw_veh_items = [
                    {
                        "bbox": [float(v) for v in xyxy],
                        "class_id": int(cls_id),
                        "vehicle_type": VEHICLE_CLASSES.get(int(cls_id), "vehicle"),
                        "track_id": int(tid),
                    }
                    for xyxy, cls_id, tid in zip(boxes_xyxy, clss, ids)
                ]
                dedup_veh_items = _deduplicate_nested_vehicles(
                    raw_veh_items,
                    plate_cache=plate_cache,
                    violators=violators,
                )
                all_frame_boxes = [(d["bbox"], d["track_id"]) for d in dedup_veh_items]

                for veh_item in dedup_veh_items:
                    tid = veh_item["track_id"]
                    active_tids_this_frame.add(tid)
                    x1, y1, x2, y2 = veh_item["bbox"]
                    v_type = veh_item["vehicle_type"]
                    foot_pt = ((x1 + x2) / 2.0, y2)
                    other_boxes = [b for b, otid in all_frame_boxes if otid != tid]

                    # Kiểm tra cắt vạch dừng (hỗ trợ mọi vạch ngang hoặc chéo)
                    crossed = False
                    prev_pt_before = prev_foot_pt.get(tid)
                    if prev_pt_before is not None:
                        if _segments_intersect(prev_pt_before, foot_pt, sl_p1, sl_p2):
                            dy = foot_pt[1] - prev_pt_before[1]
                            if direction == "up" and dy < 0:
                                crossed = True
                            elif direction == "down" and dy > 0:
                                crossed = True
                            elif direction == "both":
                                crossed = True

                    prev_foot_pt[tid] = foot_pt

                    # Event-Driven OCR đa khung hình: giữ nguyên độ chính xác cao nhất
                    cached_plate = plate_cache.get(tid)
                    current_plate_bbox: Optional[List[int]] = None
                    cached_txt = cached_plate.get("text") if cached_plate else None
                    cached_alnum_len = len("".join(c for c in (cached_txt or "") if c.isalnum()))
                    min_expected_len = 8 if v_type == "motorcycle" else 7
                    need_ocr = (
                        plate_zone_top <= foot_pt[1] <= plate_zone_bot
                        and (
                            cached_plate is None
                            or not cached_txt
                            or cached_alnum_len < min_expected_len
                            or plate_read_counts.get(tid, 0) < 3
                            or cached_plate.get("text_score", 0.0) < 0.92
                        )
                    )
                    if need_ocr or (crossed and light_state == "RED"):
                        p_info = _detect_plate_on_vehicle(
                            raw_frame,
                            [x1, y1, x2, y2],
                            plate_model,
                            device,
                            conf_plate=conf_plate,
                            veh_type=v_type,
                            other_vehicle_boxes=other_boxes,
                        )
                        if p_info is not None:
                            current_plate_bbox = p_info["bbox"]
                            new_txt = p_info.get("text")
                            new_score = float(p_info.get("text_score", 0.0)) if new_txt else 0.0

                            crop_q = _plate_crop_quality(p_info.get("crop"))
                            if new_txt:
                                plate_read_counts[tid] = plate_read_counts.get(tid, 0) + 1
                                votes = plate_votes.setdefault(tid, {})
                                # Bầu chọn có trọng số theo chất lượng ảnh crop (diện tích × độ nét):
                                # tránh các frame mờ ở xa (nhầm 8 -> 0) áp đảo frame cận cảnh rõ nét
                                votes[new_txt] = votes.get(new_txt, 0.0) + (_plate_rank(new_txt, new_score, v_type) * crop_q)

                            if cached_plate is None:
                                p_info["best_quality"] = crop_q if new_txt else 0.0
                                p_info["best_text"] = new_txt
                                p_info["best_text_score"] = new_score
                                plate_cache[tid] = p_info
                            else:
                                cached_plate["bbox"] = p_info["bbox"]
                                cached_plate["rel_bbox"] = p_info["rel_bbox"]
                                if new_txt:
                                    old_best_q = float(cached_plate.get("best_quality", 0.0))
                                    old_best_txt = cached_plate.get("best_text")
                                    old_best_len = len("".join(ch for ch in (old_best_txt or "") if ch.isalnum()))
                                    new_len = len("".join(ch for ch in new_txt if ch.isalnum()))
                                    new_rank = _plate_rank(new_txt, new_score, v_type)

                                    # Chọn ảnh crop tốt nhất dựa trên ĐỘ ĐẦY ĐỦ KÝ TỰ + CHẤT LƯỢNG ẢNH (crop_q),
                                    # KHÔNG để ảnh mờ có điểm score ảo (0.98 nhầm 8->0) đè ảnh cận cảnh rõ nét (0.91 đọc đúng 8)
                                    is_better_crop = (
                                        (new_len >= min_expected_len and old_best_len < min_expected_len and new_score >= 0.80)
                                        or (new_len >= old_best_len and new_score >= 0.85 and crop_q > old_best_q)
                                        or (not old_best_txt)
                                    )
                                    if is_better_crop:
                                        cached_plate["best_quality"] = crop_q
                                        cached_plate["best_text"] = new_txt
                                        cached_plate["best_text_score"] = new_score
                                        cached_plate["bbox_score"] = p_info["bbox_score"]
                                        cached_plate["crop"] = p_info["crop"]

                                    votes = plate_votes.get(tid, {})
                                    best_voted_txt = max(votes, key=votes.get) if votes else new_txt

                                    # Nếu ảnh crop nét nhất đạt độ tin cậy >= 0.88 & đủ ký tự -> ưu tiên tuyệt đối kết quả từ ảnh nét nhất
                                    best_crop_txt = cached_plate.get("best_text")
                                    best_crop_sc = float(cached_plate.get("best_text_score", 0.0))
                                    best_crop_len = len("".join(ch for ch in (best_crop_txt or "") if ch.isalnum()))
                                    if best_crop_txt and best_crop_sc >= 0.88 and best_crop_len >= min_expected_len:
                                        cached_plate["text"] = best_crop_txt
                                        cached_plate["text_score"] = best_crop_sc
                                    else:
                                        old_rank = _plate_rank(cached_plate.get("text"), float(cached_plate.get("text_score", 0.0)), v_type)
                                        if best_voted_txt == new_txt or new_rank >= old_rank:
                                            cached_plate["text"] = best_voted_txt
                                            cached_plate["text_score"] = (
                                                max(new_score, float(cached_plate.get("text_score", 0.0)))
                                                if best_voted_txt == cached_plate.get("text")
                                                else new_score
                                            )
                                elif not cached_plate.get("text") and p_info["bbox_score"] > cached_plate.get("bbox_score", 0.0):
                                    cached_plate["bbox_score"] = p_info["bbox_score"]
                                    cached_plate["crop"] = p_info["crop"]
                            cached_plate = plate_cache[tid]

                    # Nếu frame này không chạy lại detector biển số -> chiếu rel_bbox lên bbox HIỆN TẠI của xe
                    # giúp khung biển số KHÔNG BAO GIỜ bị rớt/trễ về phía sau khi xe di chuyển!
                    if current_plate_bbox is None and cached_plate is not None:
                        current_plate_bbox = _project_plate_bbox([x1, y1, x2, y2], cached_plate.get("rel_bbox"))
                        if current_plate_bbox is not None:
                            cached_plate["bbox"] = current_plate_bbox

                    # CHỈ xét vùng cho vượt đối với xe ĐANG TRONG QUÁ TRÌNH XEM XÉT vượt đèn đỏ
                    # (vừa vượt vạch khi đèn đỏ, đang ở hàng chờ pending_violators, hoặc đã bị đánh dấu violators).
                    # Các phương tiện khác KHÔNG kiểm tra vùng cho vượt và KHÔNG nhận EXEMPT OK.
                    if crossed and light_state == "RED" and tid not in violators and tid not in pending_violators and tid not in exempted_right_turn:
                        if effective_allow_rt and has_exempt_zone and _fast_vehicle_in_zone([x1, y1, x2, y2], right_turn_zone, exempt_zone_aabb):
                            exempted_right_turn.add(tid)
                            print(f"  [EXEMPT - ALLOWED ZONE] Frame {idx} | ID #{tid} ({v_type})")
                        elif effective_allow_rt and confirm_delay_frames > 0:
                            pending_violators[tid] = {
                                "frame_nmr": idx,
                                "last_seen_idx": idx,
                                "cross_pt": foot_pt,
                                "last_pt": foot_pt,
                                "vehicle_type": v_type,
                                "vehicle_bbox": [x1, y1, x2, y2],
                                "raw_frame": raw_frame.copy(),
                                "plate_info": cached_plate,
                            }
                        else:
                            rec = _commit_violation(tid, {
                                "frame_nmr": idx,
                                "vehicle_type": v_type,
                                "vehicle_bbox": [x1, y1, x2, y2],
                                "raw_frame": raw_frame,
                                "plate_info": cached_plate,
                            })
                            new_violations.append(rec)

                    # Chỉ kiểm tra vùng cho vượt cho các xe đang trong quá trình xem xét (pending_violators)
                    if tid in pending_violators:
                        cand = pending_violators[tid]
                        cand["last_seen_idx"] = idx
                        cand["last_pt"] = foot_pt
                        in_exempt = has_exempt_zone and _fast_vehicle_in_zone([x1, y1, x2, y2], right_turn_zone, exempt_zone_aabb)
                        exempt_by_dir = (not has_exempt_zone) and _is_turning_right(
                            cand["cross_pt"], foot_pt, direction, width
                        )
                        if in_exempt or exempt_by_dir:
                            exempted_right_turn.add(tid)
                            del pending_violators[tid]
                            print(f"  [CANCELLED - ENTERED EXEMPT ZONE] Frame {idx} | ID #{tid} ({v_type})")
                        elif (idx - cand["frame_nmr"]) >= confirm_delay_frames:
                            rec = _commit_violation(tid, cand)
                            new_violations.append(rec)
                            del pending_violators[tid]

                    # Hoặc xe đã lỡ đánh dấu vi phạm nhưng sau đó đi vào vùng cho vượt -> hủy sai phạm & xóa khỏi DB
                    elif tid in violators and has_exempt_zone:
                        if _fast_vehicle_in_zone([x1, y1, x2, y2], right_turn_zone, exempt_zone_aabb):
                            if _revoke_violation(tid):
                                revoked_track_ids.append(tid)
                                print(f"  [REVOKED VIOLATION - EXEMPT ZONE] Frame {idx} | ID #{tid} ({v_type})")

                    # Cập nhật biển số nét/đầy đủ hơn cho xe đã xác nhận vi phạm & đẩy lên Backend cập nhật DB
                    if tid in violators and cached_plate and cached_plate.get("text"):
                        cur_v_plate = violators[tid]["license_number"]
                        cur_v_score = float(violators[tid]["license_score"])
                        cur_v_q = float(violators[tid].get("best_quality", 0.0))
                        cand_txt = cached_plate["text"]
                        cand_score = float(cached_plate.get("text_score", 0.0))
                        cand_q = float(cached_plate.get("best_quality", 0.0))
                        cur_len = len("".join(ch for ch in cur_v_plate if ch.isalnum())) if cur_v_plate != "UNREAD" else 0
                        cand_len = len("".join(ch for ch in cand_txt if ch.isalnum()))
                        if cand_txt != cur_v_plate and (
                            cur_v_plate == "UNREAD"
                            or (cand_len > cur_len and cand_score >= 0.85)
                            or (cand_len >= cur_len and cand_q > cur_v_q and cand_score >= 0.88)
                        ):
                            violators[tid]["license_number"] = cand_txt
                            violators[tid]["license_score"] = round(cand_score, 4)
                            violators[tid]["best_quality"] = cand_q
                            _flush_violations_csv()
                            updated_violations.append(dict(violators[tid]))

                    # Vẽ khung phương tiện & khung biển số bám sát chuyển động xe
                    is_violator = tid in violators
                    is_exempt = tid in exempted_right_turn
                    is_pending = tid in pending_violators

                    if is_violator:
                        box_color, txt_color = (0, 0, 255), (255, 255, 255)
                        status_label = f"VI PHAM | {v_type.upper()}"
                    elif is_exempt:
                        box_color, txt_color = (255, 220, 0), (0, 0, 0)
                        status_label = "HOP LE"
                    elif is_pending:
                        box_color, txt_color = (0, 165, 255), (255, 255, 255)
                        status_label = f"ĐANG KIEM TRA | {v_type.upper()}"
                    else:
                        box_color, txt_color = (0, 220, 0), (255, 255, 255)
                        status_label = v_type.upper()

                    plate_disp = (
                        violators[tid]["license_number"]
                        if is_violator
                        else (cached_plate.get("text") if cached_plate else None)
                    )

                    _draw_vehicle_and_plate(
                        frame=frame,
                        veh_bbox=[x1, y1, x2, y2],
                        plate_bbox=current_plate_bbox,
                        status_label=status_label,
                        plate_text=plate_disp,
                        box_color=box_color,
                        is_violator=is_violator,
                        txt_color=txt_color,
                    )

            # Nếu xe pending rời khỏi khung hình quá lâu mà chưa rẽ phải -> xác nhận vi phạm
            for p_tid in list(pending_violators.keys()):
                if p_tid not in active_tids_this_frame and (idx - pending_violators[p_tid]["frame_nmr"]) >= confirm_delay_frames:
                    rec = _commit_violation(p_tid, pending_violators.pop(p_tid))
                    new_violations.append(rec)

            # 3. Vẽ bảng HUD gọn gàng góc trên trái
            curr_fps = 1.0 / max(1e-4, time.time() - t0)
            hud_w, hud_h = 440, 128
            overlay = frame.copy()
            cv2.rectangle(overlay, (15, 15), (15 + hud_w, 15 + hud_h), (20, 20, 20), -1)
            cv2.rectangle(overlay, (15, 15), (15 + hud_w, 15 + hud_h), light_color, 2)
            cv2.addWeighted(overlay, 0.78, frame, 0.22, 0, frame)

            cv2.putText(frame, "RED-LIGHT VIOLATION MONITOR", (28, 42), cv2.FONT_HERSHEY_SIMPLEX, 0.60, (0, 240, 255), 2, cv2.LINE_AA)
            cv2.circle(frame, (38, 68), 10, light_color, -1)
            rt_tag = " | Right-Turn: OK" if effective_allow_rt else ""
            cv2.putText(frame, f"SIGNAL: {light_state}{rt_tag}", (58, 75), cv2.FONT_HERSHEY_SIMPLEX, 0.52, light_color, 2, cv2.LINE_AA)
            cv2.putText(
                frame,
                f"Violations: {len(violators)} | Exempt(RT): {len(exempted_right_turn)} | FPS: {curr_fps:.1f}",
                (28, 108),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.48,
                (255, 255, 255),
                1,
                cv2.LINE_AA,
            )

            yield {
                "frame": frame,
                "light": light_info,
                "violations": violators,
                "new_violations": new_violations,
                "updated_violations": updated_violations,
                "revoked_track_ids": revoked_track_ids,
                "exempted_right_turn": exempted_right_turn,
                "frame_idx": idx,
                "fps": curr_fps,
                "stream": stream,
            }

            if 0 < max_frames <= idx:
                break
    finally:
        # Chốt các xe pending còn lại cuối video
        for p_tid in list(pending_violators.keys()):
            _commit_violation(p_tid, pending_violators.pop(p_tid))
        stream.release()

        _flush_violations_csv()
        print(
            f"[RED LIGHT] Saved {len(violators)} violation(s) to CSV: {violations_csv_path} "
            f"(Exempted allowed-zone: {len(exempted_right_turn)})"
        )


def main():
    parser = argparse.ArgumentParser(
        description="Phát hiện xe vượt đèn đỏ (Vẽ vạch dừng + Loại bỏ xe rẽ phải + Đọc biển số)"
    )
    parser.add_argument(
        "--source",
        "--video",
        dest="source",
        type=str,
        default=None,
        help="Nguồn đầu vào: file video (mặc định 2.mp4), webcam (0), RTSP, HTTP/HLS, YouTube",
    )
    parser.add_argument(
        "--draw-line",
        action="store_true",
        help="Mở cửa sổ click chuột vẽ vạch dừng (và tùy chọn vùng rẽ phải) nếu video chưa có cấu hình",
    )
    parser.add_argument(
        "--redraw-line",
        action="store_true",
        help="Bắt buộc mở cửa sổ vẽ lại vạch dừng & vùng rẽ phải mới cho video",
    )
    parser.add_argument(
        "--allow-right-turn",
        action="store_true",
        help="Cho phép rẽ phải khi đèn đỏ (tự động loại bỏ xe rẽ phải khỏi danh sách vi phạm)",
    )
    parser.add_argument(
        "--stop-line-y",
        type=int,
        default=None,
        help="Tọa độ Y (pixel) của vạch dừng (nếu không vẽ bằng chuột)",
    )
    parser.add_argument(
        "--stop-line-ratio",
        type=float,
        default=0.594,
        help="Tỷ lệ vị trí vạch dừng mặc định theo chiều cao khung hình (0.594)",
    )
    parser.add_argument(
        "--direction",
        type=str,
        choices=["up", "down", "both"],
        default="up",
        help="Hướng xe chạy qua vạch dừng: up (dưới lên trên), down (trên xuống dưới), both",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=os.path.join(CORE_DIR, "data", "test_red_light_output.mp4"),
        help="Đường dẫn lưu video kết quả",
    )
    parser.add_argument(
        "--csv",
        type=str,
        default=RED_LIGHT_VIOLATIONS_CSV,
        help="Đường dẫn lưu file CSV danh sách xe vi phạm",
    )
    parser.add_argument("--no-save", action="store_true", help="Không ghi file video đầu ra")
    parser.add_argument("--conf", type=float, default=0.25, help="Ngưỡng tự tin phát hiện xe")
    parser.add_argument("--plate-conf", type=float, default=0.20, help="Ngưỡng tự tin phát hiện biển số")
    parser.add_argument("--max-frames", type=int, default=0, help="Giới hạn số frame xử lý (0 = toàn bộ)")
    parser.add_argument("--skip-frames", type=int, default=0, help="Số frame bỏ qua giữa mỗi lần xử lý")
    parser.add_argument("--show", action="store_true", help="Hiển thị cửa sổ trực quan OpenCV")
    args = parser.parse_args()

    resolved_src = resolve_video_source(args.source, fallback=SAMPLE_VIDEO_RED_LIGHT)
    print("=" * 72)
    print("   PHÁT HIỆN VƯỢT ĐÈN ĐỎ & NHẬN DIỆN BIỂN SỐ XE VI PHẠM")
    print("=" * 72)
    print(f"-> Nguồn đầu vào          : {resolved_src} (Live={is_live_stream(resolved_src)})")
    print(f"-> Hướng di chuyển        : {args.direction}")
    print(f"-> Cho phép rẽ phải đèn đỏ: {args.allow_right_turn}")
    print(f"-> File CSV vi phạm       : {args.csv}")
    print("=" * 72)

    writer = None
    last_violations: Dict[int, Dict[str, Any]] = {}
    last_exempt: Set[int] = set()
    last_state = "UNKNOWN"
    frame_idx = 0
    t_start = time.time()

    try:
        for item in stream_red_light_violation(
            source=resolved_src,
            stop_line_ratio=args.stop_line_ratio,
            stop_line_y=args.stop_line_y,
            allow_right_turn=args.allow_right_turn,
            draw_line=args.draw_line,
            redraw_line=args.redraw_line,
            direction=args.direction,
            conf_vehicle=args.conf,
            conf_plate=args.plate_conf,
            violations_csv_path=args.csv,
            skip_frames=args.skip_frames,
            max_frames=args.max_frames,
        ):
            frame = item["frame"]
            light_state = item["light"]["state"]
            last_violations = item["violations"]
            last_exempt = item["exempted_right_turn"]
            frame_idx = item["frame_idx"]
            stream = item["stream"]

            if light_state != last_state:
                print(f"[Frame {frame_idx:04d}] TRAFFIC LIGHT CHANGED: {last_state} -> {light_state}")
                last_state = light_state

            for v in item["new_violations"]:
                print(
                    f"  >>> [VIOLATION #{v['violation_id']}] Frame {v['frame_nmr']} ({v['time_sec']}s) | "
                    f"ID #{v['track_id']} ({v['vehicle_type']}) | Plate: {v['license_number']} | "
                    f"Snapshot: {v['snapshot_path']}"
                )

            if writer is None and not args.no_save and args.output:
                out_w = min(1280, stream.width)
                out_h = int(stream.height * (out_w / float(stream.width))) if stream.width > 1280 else stream.height
                writer = VideoWriterHelper(output_path=args.output, fps=stream.fps, frame_size=(out_w, out_h))

            if writer is not None:
                if frame.shape[1] > 1280:
                    out_w = 1280
                    out_h = int(frame.shape[0] * (out_w / float(frame.shape[1])))
                    writer.write(cv2.resize(frame, (out_w, out_h), interpolation=cv2.INTER_AREA))
                else:
                    writer.write(frame)

            if args.show:
                disp = frame
                if disp.shape[1] > 1280:
                    disp = cv2.resize(disp, (1280, int(disp.shape[0] * 1280 / disp.shape[1])))
                cv2.imshow("Red-Light Violation Monitor", disp)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
    finally:
        if writer is not None:
            writer.release()
        if args.show:
            cv2.destroyAllWindows()

    print("=" * 72)
    print(f"[HOÀN TẤT] Xử lý {frame_idx} frames trong {time.time() - t_start:.2f}s.")
    print(f"-> Tổng số xe vượt đèn đỏ : {len(last_violations)} | Xe rẽ phải hợp lệ (miễn trừ): {len(last_exempt)}")
    for rec in last_violations.values():
        print(
            f"   + Violation #{rec['violation_id']}: ID #{rec['track_id']} ({rec['vehicle_type']}) | "
            f"Plate: {rec['license_number']} (Score: {rec['license_score']}) | Time: {rec['time_sec']}s"
        )
    print(f"-> File CSV vi phạm       : {args.csv}")
    if not args.no_save and args.output:
        print(f"-> Video kết quả          : {args.output}")
    print("=" * 72)


if __name__ == "__main__":
    main()
