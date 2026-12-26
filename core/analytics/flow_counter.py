"""
Module phân tích lưu lượng giao thông (Traffic Flow Analytics).
Thuộc thư mục: core/analytics/flow_counter.py

Chức năng:
- Tích hợp trực tiếp công cụ `roi_selector`: Cho phép tự vẽ hoặc tự động nạp 2 hoặc nhiều đoạn đường (Multi-Zone ROI).
- Kiểm soát lưu lượng theo từng đoạn đường riêng biệt (Zone Flow Control):
  + Đếm chính xác số lượng xe đã đi qua từng đoạn đường (total_flow) phân loại theo loại xe (ô tô, xe tải, xe máy, xe buýt).
  + Giám sát mật độ xe hiện đang có mặt theo thời gian thực trên từng đoạn (active_occupancy).
  + Cơ chế xác thực và debounce: Chống nhảy ID, chống đếm trùng, lọc bỏ hoàn toàn các track nhiễu.
- Hỗ trợ thêm vạch đếm ảo (Tripwire Crossing) nếu muốn đếm xe cắt qua vạch.
- Có thể chạy trực tiếp module độc lập: python core/analytics/flow_counter.py --draw-roi
"""

import argparse
import os
import sys
import time
from typing import Any, Dict, List, Optional, Set, Tuple, Union
import cv2
import numpy as np

# Đảm bảo đường dẫn import
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
CORE_DIR = os.path.dirname(os.path.dirname(CURRENT_DIR))
if CORE_DIR not in sys.path:
    sys.path.insert(0, CORE_DIR)

from utils.config import (
    YOLO_VEHICLE_MODEL,
    DEFAULT_VEHICLE_CONF,
    DEFAULT_ROI_NORMALIZED,
    ROI_CONFIG_FILE,
    SAMPLE_VIDEO_HIGHWAY,
    SAMPLE_VIDEO_VEHICLES,
    DENSITY_MEDIUM_THRESHOLD,
    DENSITY_HEAVY_THRESHOLD,
    DENSITY_COLORS,
)
from utils.video_stream import (
    VideoStream,
    VideoWriterHelper,
    resolve_video_source,
    is_live_stream,
)
from utils.visualizer import Visualizer
from utils.roi_selector import select_roi_interactive, load_roi_from_file


# Hệ số quy đổi xe con chuẩn giao thông hỗn hợp Việt Nam (PCU - Passenger Car Unit)
VN_PCU_WEIGHTS: Dict[str, float] = {
    "motorcycle": 0.35,
    "car": 1.0,
    "truck": 2.0,
    "bus": 2.5,
}


def normalize_vehicle_class(cls_name: Optional[str]) -> str:
    """Chuẩn hóa tên class từ YOLO/Tracker về đúng 4 nhóm chuẩn: motorcycle, car, bus, truck."""
    c = str(cls_name or "").strip().lower()
    if c in ("motorcycle", "motorbike", "bicycle", "bike", "person", "two_wheeler"):
        return "motorcycle"
    if c == "bus":
        return "bus"
    if c == "truck":
        return "truck"
    return "car"


def _bbox_iou(b1: List[float], b2: List[float]) -> float:
    ix1, iy1 = max(b1[0], b2[0]), max(b1[1], b2[1])
    ix2, iy2 = min(b1[2], b2[2]), min(b1[3], b2[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0.0:
        return 0.0
    a1 = max(1.0, (b1[2] - b1[0]) * (b1[3] - b1[1]))
    a2 = max(1.0, (b2[2] - b2[0]) * (b2[3] - b2[1]))
    return inter / (a1 + a2 - inter)


def ccw(A: Tuple[float, float], B: Tuple[float, float], C: Tuple[float, float]) -> bool:
    """Kiểm tra 3 điểm có thứ tự ngược chiều kim đồng hồ (Counter-Clockwise) hay không."""
    return (C[1] - A[1]) * (B[0] - A[0]) > (B[1] - A[1]) * (C[0] - A[0])


def intersect(
    p1: Tuple[float, float],
    p2: Tuple[float, float],
    q1: Tuple[float, float],
    q2: Tuple[float, float],
) -> bool:
    """Kiểm tra hai đoạn thẳng p1-p2 và q1-q2 có cắt nhau hay không."""
    return (ccw(p1, q1, q2) != ccw(p2, q1, q2)) and (ccw(p1, p2, q1) != ccw(p1, p2, q2))


class FlowZone:
    """Đại diện cho 1 đoạn đường / làn đường cần kiểm soát lưu lượng (Zone Flow)."""

    def __init__(
        self,
        zone_id: str,
        name: str,
        polygon: np.ndarray,
        color: Tuple[int, int, int] = (0, 255, 255),
        min_presence_frames: int = 3,
        medium_threshold: int = DENSITY_MEDIUM_THRESHOLD,
        heavy_threshold: int = DENSITY_HEAVY_THRESHOLD,
        window_seconds: float = 60.0,
        confirm_hold_seconds: float = 1.0,
        pcu_weights: Optional[Dict[str, float]] = None,
    ):
        """
        Khởi tạo FlowZone.

        :param zone_id: Mã định danh vùng (ví dụ: 'zone_1')
        :param name: Tên hiển thị (ví dụ: 'Zone 1')
        :param polygon: Mảng numpy (N, 2) tọa độ các đỉnh của đoạn đường
        :param color: Màu sắc hiển thị BGR
        :param min_presence_frames: Số frame tối thiểu xe xuất hiện trong vùng để được tính lưu lượng (chống nhiễu)
        :param medium_threshold: Ngưỡng số lượng xe tối thiểu để chuyển sang mức mật độ Trung bình (MODERATE)
        :param heavy_threshold: Ngưỡng số lượng xe tối thiểu để chuyển sang mức mật độ Đông đúc (HEAVY)
        """
        self.zone_id = zone_id
        self.name = name
        self.polygon = np.array(polygon, dtype=np.int32)
        self.color = color
        self.min_presence_frames = min_presence_frames

        # Ngưỡng đánh giá mật độ giao thông (có thể thay đổi động từ UI)
        self.medium_threshold = max(1, int(medium_threshold))
        self.heavy_threshold = max(self.medium_threshold + 1, int(heavy_threshold))
        self.density_level: str = "CLEAR"
        self.density_color: Tuple[int, int, int] = DENSITY_COLORS["CLEAR"]

        # Thống kê lưu lượng
        self.total_flow = 0                      # Tổng số xe duy nhất đã đi qua (tích lũy)
        self.active_occupancy = 0               # Số xe hiện đang có mặt trong vùng
        self.class_counts: Dict[str, int] = {}  # Phân loại tích lũy theo loại xe
        self.counted_ids: Set[int] = set()      # Danh sách các ID xe đã đếm (chống đếm trùng)

        # Cửa sổ trượt chuẩn theo thời gian (mặc định đúng 60s = 1 phút):
        # giữ mỗi ID đúng `window_seconds` kể từ lúc được tính vào PCU rồi tự động loại bỏ
        self.window_seconds: float = max(5.0, float(window_seconds))
        self.window_vehicles: Dict[int, Dict[str, Any]] = {}  # track_id -> {"class_name", "counted_at", ...}
        self.window_total: int = 0
        self.window_by_class: Dict[str, int] = {}

        # Bộ đếm số frame hiện diện trong zone của từng xe: track_id -> frames_inside
        self.presence_tracker: Dict[int, int] = {}

        # Hàng đợi xác thực (mặc định 1.0 giây): giữ ID đủ thời gian để bầu chọn đúng loại xe rồi mới tính vào trọng số
        self.confirm_hold_seconds: float = max(0.0, float(confirm_hold_seconds))
        self.pending_vehicles: Dict[int, Dict[str, Any]] = {}  # tid -> {"first_seen_ts", "votes", "last_seen_ts"}

        # Trọng số quy đổi PCU cho từng loại xe (có thể chỉnh trực tiếp từ UI)
        self.pcu_weights: Dict[str, float] = dict(VN_PCU_WEIGHTS)
        if pcu_weights:
            for k, v in pcu_weights.items():
                if k in self.pcu_weights:
                    self.pcu_weights[k] = max(0.05, float(v))

        # Chỉ số đánh giá mật độ theo từng làn thuần túy bằng Trọng số quy đổi (PCU)
        # Kết hợp Hysteresis (vùng trễ hạ ngưỡng) + Hold Debounce để KHÔNG nhảy qua nhảy lại giữa các ngưỡng
        self.pcu_score: float = 0.0
        self.congestion_reason: str = "Lưu thông thông thoáng"
        self._pending_level: Optional[str] = None
        self._pending_level_since: Optional[float] = None
        self.upgrade_hold_sec: float = 2.0    # Duy trì >= 2.0s để tăng mức cảnh báo
        self.downgrade_hold_sec: float = 3.5  # Duy trì >= 3.5s dưới ngưỡng trễ mới hạ mức cảnh báo

    def set_density_thresholds(self, medium_threshold: int, heavy_threshold: int) -> None:
        """
        Cập nhật động ngưỡng mật độ giao thông cho đoạn đường (dùng cho cấu hình từ UI).

        :param medium_threshold: Ngưỡng chuyển sang mức Mật độ xe cao (MODERATE)
        :param heavy_threshold: Ngưỡng chuyển sang mức Mật độ xe cực kì cao (HEAVY)
        """
        self.medium_threshold = max(1, int(medium_threshold))
        self.heavy_threshold = max(self.medium_threshold + 1, int(heavy_threshold))
        self._pending_level = None
        self._pending_level_since = None
        if self.pcu_score >= self.heavy_threshold:
            self.density_level = "HEAVY"
        elif self.pcu_score >= self.medium_threshold:
            self.density_level = "MODERATE"
        else:
            self.density_level = "CLEAR"
        self.density_color = DENSITY_COLORS.get(self.density_level, DENSITY_COLORS["CLEAR"])

    def set_confirm_hold_seconds(self, seconds: float) -> None:
        self.confirm_hold_seconds = max(0.0, min(5.0, float(seconds)))

    def set_pcu_weights(self, weights: Dict[str, float]) -> None:
        for k, v in weights.items():
            if k in self.pcu_weights:
                self.pcu_weights[k] = max(0.05, min(10.0, float(v)))

    def evaluate_density(self, occupancy: int) -> Tuple[str, Tuple[int, int, int]]:
        """
        Đánh giá mức độ mật độ giao thông dựa trên số lượng xe hiện diện trong đoạn đường:
        - CLEAR    (Thông thoáng)       : occupancy < medium_threshold
        - MODERATE (Mật độ trung bình)  : medium_threshold <= occupancy < heavy_threshold
        - HEAVY    (Mật độ đông)        : occupancy >= heavy_threshold
        """
        if occupancy >= self.heavy_threshold:
            return "HEAVY", DENSITY_COLORS["HEAVY"]
        if occupancy >= self.medium_threshold:
            return "MODERATE", DENSITY_COLORS["MODERATE"]
        return "CLEAR", DENSITY_COLORS["CLEAR"]

    def is_point_inside(self, point: Tuple[float, float]) -> bool:
        """Kiểm tra điểm (x, y) có nằm trong vùng đoạn đường không."""
        return cv2.pointPolygonTest(self.polygon, (float(point[0]), float(point[1])), False) >= 0

    def is_vehicle_inside(self, bbox: List[float], centroid: Tuple[float, float]) -> bool:
        """
        Kiểm tra đa điểm (đồng bộ 100% với tracker.check_vehicle_in_zones):
        tâm xe, chân giữa, góc dưới trái/phải — đảm bảo mọi xe được vẽ trong ROI đều được đếm khớp.
        """
        cx, cy = centroid
        x1, y1, x2, y2 = bbox
        check_pts = [
            (cx, cy),
            (cx, y2),
            (x1 + (x2 - x1) * 0.25, y2),
            (x1 + (x2 - x1) * 0.75, y2),
            (cx, y1 + (y2 - y1) * 0.75),
        ]
        return any(self.is_point_inside(pt) for pt in check_pts)

    def update(self, active_vehicles: List[Any], current_ts: Optional[float] = None) -> List[Dict[str, Any]]:
        """
        Cập nhật trạng thái phương tiện trong đoạn đường.

        :param active_vehicles: Danh sách xe đang theo dõi (TrackedVehicle hoặc dict)
        :param current_ts: Dấu thời gian chuẩn (giây video với file cục bộ, hoặc monotonic với live stream)
        :return: Danh sách sự kiện xe mới được ghi nhận vào lưu lượng đoạn đường
        """
        current_zone_ids = set()
        events = []
        current_active = 0
        now_ts = float(current_ts) if current_ts is not None else time.monotonic()
        active_tids = {
            (v.track_id if hasattr(v, "track_id") else v["track_id"])
            for v in active_vehicles
        }

        for veh in active_vehicles:
            tid = veh.track_id if hasattr(veh, "track_id") else veh["track_id"]
            if tid is None or tid < 0:
                continue
            cx, cy = veh.centroid if hasattr(veh, "centroid") else veh["centroid"]
            bbox = veh.bbox if hasattr(veh, "bbox") else veh["bbox"]
            conf = float(getattr(veh, "confidence", 0.5) if hasattr(veh, "confidence") else veh.get("confidence", 0.5))
            raw_cls = getattr(veh, "confirmed_class", None) or (
                veh.class_name if hasattr(veh, "class_name") else veh.get("class_name", "car")
            )
            norm_cls = normalize_vehicle_class(raw_cls)

            # Kiểm tra đồng bộ đa điểm hoặc khớp zone_id từ tracker
            veh_zone = getattr(veh, "zone_id", None)
            in_zone = (veh_zone == self.name) or self.is_vehicle_inside(bbox, (cx, cy))

            if in_zone:
                current_zone_ids.add(tid)
                current_active += 1
                self.presence_tracker[tid] = self.presence_tracker.get(tid, 0) + 1

                # Nếu ID đã xác thực & đang nằm trong cửa sổ PCU -> chỉ cập nhật vị trí mới nhất
                if tid in self.window_vehicles:
                    self.window_vehicles[tid]["last_bbox"] = list(bbox)
                    self.window_vehicles[tid]["last_centroid"] = (float(cx), float(cy))
                    self.window_vehicles[tid]["last_seen_ts"] = now_ts
                elif tid in self.counted_ids:
                    # ID này đã từng được đếm đủ 1 vòng window_seconds và đã được loại bỏ -> không tái đếm lặp lại gây giật PCU
                    continue
                else:
                    # BƯỚC GIỮ XÁC THỰC (confirm_hold_seconds): tích lũy điểm tin cậy theo từng loại xe trước khi tính trọng số
                    p_info = self.pending_vehicles.get(tid)
                    if p_info is None:
                        p_info = {
                            "first_seen_ts": now_ts,
                            "last_seen_ts": now_ts,
                            "votes": {norm_cls: conf},
                        }
                        self.pending_vehicles[tid] = p_info
                    else:
                        p_info["last_seen_ts"] = now_ts
                        p_info["votes"][norm_cls] = p_info["votes"].get(norm_cls, 0.0) + conf

                    # Chỉ chốt loại xe & cộng trọng số PCU khi đã giữ đủ >= confirm_hold_seconds
                    if (now_ts - p_info["first_seen_ts"]) >= self.confirm_hold_seconds:
                        voted_cls = max(p_info["votes"], key=p_info["votes"].get)
                        del self.pending_vehicles[tid]

                        # Kiểm tra Spatial Anti-ID-Jump: có trùng vị trí với 1 ID vừa mất dấu <= 1.5s không?
                        diag = max(20.0, ((bbox[2] - bbox[0]) ** 2 + (bbox[3] - bbox[1]) ** 2) ** 0.5)
                        reid_old_tid = None
                        for old_tid, old_info in self.window_vehicles.items():
                            if old_tid in active_tids:
                                continue
                            if (now_ts - old_info.get("last_seen_ts", 0.0)) > 1.5:
                                continue
                            old_bbox = old_info.get("last_bbox")
                            old_c = old_info.get("last_centroid")
                            if old_bbox and _bbox_iou(bbox, old_bbox) >= 0.35:
                                reid_old_tid = old_tid
                                break
                            if old_c:
                                dist = ((cx - old_c[0]) ** 2 + (cy - old_c[1]) ** 2) ** 0.5
                                if dist <= diag * 0.45:
                                    reid_old_tid = old_tid
                                    break

                        if reid_old_tid is not None:
                            # Kế thừa ID cũ bị nhảy -> KHÔNG tăng bộ đếm, giữ nguyên thời điểm bắt đầu tính PCU
                            old_entry = self.window_vehicles.pop(reid_old_tid)
                            self.window_vehicles[tid] = {
                                "class_name": old_entry["class_name"],
                                "entered_at": old_entry["entered_at"],
                                "last_bbox": list(bbox),
                                "last_centroid": (float(cx), float(cy)),
                                "last_seen_ts": now_ts,
                            }
                            self.counted_ids.add(tid)
                        else:
                            # Ghi nhận chính xác thời điểm bắt đầu tính vào PCU -> giữ đúng `window_seconds` (mặc định 60s)
                            self.window_vehicles[tid] = {
                                "class_name": voted_cls,
                                "entered_at": now_ts,
                                "last_bbox": list(bbox),
                                "last_centroid": (float(cx), float(cy)),
                                "last_seen_ts": now_ts,
                            }
                            self.counted_ids.add(tid)
                            self.total_flow += 1
                            self.class_counts[voted_cls] = self.class_counts.get(voted_cls, 0) + 1
                            events.append({
                                "type": "ZONE_ENTRY",
                                "zone_id": self.zone_id,
                                "zone_name": self.name,
                                "track_id": tid,
                                "class_name": voted_cls,
                            })

        # Dọn dẹp các xe đang chờ xác thực nhưng đã biến mất quá 1.0s
        stale_pending = [
            tid for tid, p_info in self.pending_vehicles.items()
            if (now_ts - p_info["last_seen_ts"]) > 1.0
        ]
        for tid in stale_pending:
            del self.pending_vehicles[tid]

        # Loại bỏ các ID xe đã đủ đúng cửa sổ thời gian đếm (mặc định 60.0s = 1 phút kể từ lúc được đếm)
        expired_win = [
            tid for tid, info in self.window_vehicles.items()
            if (now_ts - info["entered_at"]) >= self.window_seconds
        ]
        for tid in expired_win:
            del self.window_vehicles[tid]

        win_counts: Dict[str, int] = {"motorcycle": 0, "car": 0, "bus": 0, "truck": 0}
        for info in self.window_vehicles.values():
            c_name = normalize_vehicle_class(info["class_name"])
            win_counts[c_name] = win_counts.get(c_name, 0) + 1
        self.window_total = len(self.window_vehicles)
        self.window_by_class = win_counts

        # Dọn dẹp presence của các xe đã rời khỏi zone
        expired_tids = [tid for tid in self.presence_tracker if tid not in current_zone_ids or tid not in active_tids]
        for tid in expired_tids:
            del self.presence_tracker[tid]

        self.active_occupancy = current_active

        # Tính tổng trọng số quy đổi (PCU) của các xe đang nằm trong cửa sổ 1 phút
        pcu_total = 0.0
        for cls_k, cnt_v in win_counts.items():
            pcu_total += cnt_v * self.pcu_weights.get(cls_k, VN_PCU_WEIGHTS.get(cls_k, 1.0))
        self.pcu_score = round(pcu_total, 1)

        # Đánh giá mật độ theo từng làn bằng Ngưỡng PCU kết hợp:
        # 1) Hysteresis (vùng trễ hạ ngưỡng ~10%, tối thiểu 2 PCU) chống dao động quanh biên 30 / 60
        # 2) Hold Debounce (2.0s khi tăng mức, 3.5s khi hạ mức) để KHÔNG chuyển qua chuyển lại liên tục
        prev_level = self.density_level
        hyst_heavy = max(2.0, min(5.0, round(self.heavy_threshold * 0.10, 1)))
        hyst_med = max(2.0, min(4.0, round(self.medium_threshold * 0.10, 1)))

        if prev_level == "HEAVY":
            if self.pcu_score >= (self.heavy_threshold - hyst_heavy):
                target_level = "HEAVY"
            elif self.pcu_score >= (self.medium_threshold - hyst_med):
                target_level = "MODERATE"
            else:
                target_level = "CLEAR"
        elif prev_level == "MODERATE":
            if self.pcu_score >= self.heavy_threshold:
                target_level = "HEAVY"
            elif self.pcu_score >= (self.medium_threshold - hyst_med):
                target_level = "MODERATE"
            else:
                target_level = "CLEAR"
        else:  # CLEAR
            if self.pcu_score >= self.heavy_threshold:
                target_level = "HEAVY"
            elif self.pcu_score >= self.medium_threshold:
                target_level = "MODERATE"
            else:
                target_level = "CLEAR"

        level_rank = {"CLEAR": 0, "MODERATE": 1, "HEAVY": 2}
        if target_level == prev_level:
            self._pending_level = None
            self._pending_level_since = None
            new_level = prev_level
        else:
            if self._pending_level != target_level:
                self._pending_level = target_level
                self._pending_level_since = now_ts
            req_hold = (
                self.upgrade_hold_sec
                if level_rank[target_level] > level_rank[prev_level]
                else self.downgrade_hold_sec
            )
            if self._pending_level_since is not None and (now_ts - self._pending_level_since) >= req_hold:
                new_level = target_level
                self._pending_level = None
                self._pending_level_since = None
            else:
                new_level = prev_level

        if new_level == "HEAVY":
            reason = f"Mật độ xe cực kì cao ({self.pcu_score:.1f} / {self.heavy_threshold} PCU · {self.window_total} xe)"
        elif new_level == "MODERATE":
            reason = f"Mật độ xe cao ({self.pcu_score:.1f} / {self.heavy_threshold} PCU · {self.window_total} xe)"
        else:
            reason = f"Lưu thông thông thoáng ({self.pcu_score:.1f} PCU · {self.window_total} xe)"

        self.density_level = new_level
        self.density_color = DENSITY_COLORS.get(new_level, DENSITY_COLORS["CLEAR"])
        self.congestion_reason = reason

        if new_level != prev_level:
            events.append({
                "type": "DENSITY_CHANGED",
                "zone_id": self.zone_id,
                "zone_name": self.name,
                "previous_level": prev_level,
                "density_level": new_level,
                "active_occupancy": self.active_occupancy,
                "thresholds": {
                    "medium": self.medium_threshold,
                    "heavy": self.heavy_threshold,
                },
            })

        return events


class Tripwire:
    """Đại diện cho 1 vạch đếm ảo cắt ngang làn đường."""

    def __init__(
        self,
        name: str,
        start_point: Tuple[int, int],
        end_point: Tuple[int, int],
        color: Tuple[int, int, int] = (0, 255, 255),
    ):
        self.name = name
        self.p1 = start_point
        self.p2 = end_point
        self.color = color

        self.in_count = 0
        self.out_count = 0
        self.counted_ids: Set[int] = set()
        self.class_counts: Dict[str, int] = {}

    def check_crossing(
        self,
        track_id: int,
        trajectory: List[Tuple[float, float]],
        class_name: str = "vehicle",
    ) -> Optional[str]:
        if track_id in self.counted_ids or len(trajectory) < 2:
            return None

        prev_point = trajectory[-2]
        curr_point = trajectory[-1]

        if intersect(prev_point, curr_point, self.p1, self.p2):
            lx = self.p2[0] - self.p1[0]
            ly = self.p2[1] - self.p1[1]
            mx = curr_point[0] - prev_point[0]
            my = curr_point[1] - prev_point[1]

            cross = lx * my - ly * mx
            direction = "IN" if cross > 0 else "OUT"

            if direction == "IN":
                self.in_count += 1
            else:
                self.out_count += 1

            self.counted_ids.add(track_id)
            self.class_counts[class_name] = self.class_counts.get(class_name, 0) + 1
            return direction

        return None


class FlowCounter:
    """Hệ thống kiểm soát lưu lượng giao thông toàn diện hỗ trợ Đa vùng (Multi-Zone), Ngưỡng mật độ và Vạch đếm (Tripwire)."""

    def __init__(
        self,
        medium_threshold: int = DENSITY_MEDIUM_THRESHOLD,
        heavy_threshold: int = DENSITY_HEAVY_THRESHOLD,
        window_seconds: float = 60.0,
        confirm_hold_seconds: float = 1.0,
        pcu_weights: Optional[Dict[str, float]] = None,
    ):
        self.zones: Dict[str, FlowZone] = {}
        self.tripwires: Dict[str, Tripwire] = {}
        self.medium_threshold = max(1, int(medium_threshold))
        self.heavy_threshold = max(self.medium_threshold + 1, int(heavy_threshold))
        self.window_seconds = max(5.0, float(window_seconds))
        self.confirm_hold_seconds = max(0.0, min(5.0, float(confirm_hold_seconds)))
        self.pcu_weights: Dict[str, float] = dict(VN_PCU_WEIGHTS)
        if pcu_weights:
            for k, v in pcu_weights.items():
                if k in self.pcu_weights:
                    self.pcu_weights[k] = max(0.05, min(10.0, float(v)))

    def set_window_seconds(self, window_seconds: float) -> None:
        """Cập nhật động cửa sổ thời gian đếm (giây) cho tất cả các FlowZone đang chạy."""
        self.window_seconds = max(5.0, float(window_seconds))
        for zone in self.zones.values():
            zone.window_seconds = self.window_seconds

    def set_confirm_hold_seconds(self, confirm_hold_seconds: float) -> None:
        """Cập nhật động thời gian giữ xác thực loại xe (giây) cho tất cả các FlowZone."""
        self.confirm_hold_seconds = max(0.0, min(5.0, float(confirm_hold_seconds)))
        for zone in self.zones.values():
            zone.set_confirm_hold_seconds(self.confirm_hold_seconds)

    def set_pcu_weights(self, pcu_weights: Dict[str, float]) -> None:
        """Cập nhật động trọng số quy đổi PCU của từng loại xe cho tất cả các FlowZone."""
        for k, v in pcu_weights.items():
            if k in self.pcu_weights:
                self.pcu_weights[k] = max(0.05, min(10.0, float(v)))
        for zone in self.zones.values():
            zone.set_pcu_weights(self.pcu_weights)

    def set_density_thresholds(
        self,
        medium_threshold: int,
        heavy_threshold: int,
        zone_id: Optional[str] = None,
    ) -> None:
        """
        Cập nhật ngưỡng mật độ giao thông động (tiền đề kết nối thanh trượt/ô nhập trên giao diện UI).
        - Nếu `zone_id` là None: cập nhật cho toàn bộ các đoạn đường và giá trị mặc định.
        - Nếu truyền `zone_id`: chỉ cập nhật riêng cho đoạn đường đó.
        """
        med = max(1, int(medium_threshold))
        hvy = max(med + 1, int(heavy_threshold))
        if zone_id is not None:
            if zone_id in self.zones:
                self.zones[zone_id].set_density_thresholds(med, hvy)
        else:
            self.medium_threshold = med
            self.heavy_threshold = hvy
            for zone in self.zones.values():
                zone.set_density_thresholds(med, hvy)

    def get_density_thresholds(self) -> Dict[str, Any]:
        """Trả về cấu hình ngưỡng mật độ hiện tại (dùng cho UI đồng bộ trạng thái)."""
        return {
            "default": {
                "medium": self.medium_threshold,
                "heavy": self.heavy_threshold,
            },
            "zones": {
                zid: {
                    "name": z.name,
                    "medium": z.medium_threshold,
                    "heavy": z.heavy_threshold,
                    "density_level": z.density_level,
                }
                for zid, z in self.zones.items()
            },
        }

    def add_zone(
        self,
        zone_id: str,
        name: str,
        polygon: np.ndarray,
        color: Tuple[int, int, int] = (0, 255, 255),
        medium_threshold: Optional[int] = None,
        heavy_threshold: Optional[int] = None,
    ) -> FlowZone:
        """Thêm một đoạn đường (Zone) vào bộ đếm lưu lượng."""
        zone = FlowZone(
            zone_id=zone_id,
            name=name,
            polygon=polygon,
            color=color,
            medium_threshold=self.medium_threshold if medium_threshold is None else medium_threshold,
            heavy_threshold=self.heavy_threshold if heavy_threshold is None else heavy_threshold,
            window_seconds=self.window_seconds,
            confirm_hold_seconds=self.confirm_hold_seconds,
            pcu_weights=self.pcu_weights,
        )
        self.zones[zone_id] = zone
        return zone

    def load_zones_from_config(
        self,
        config_file: str = ROI_CONFIG_FILE,
        target_size: Optional[Tuple[int, int]] = None,
        video_source: Optional[str] = None,
    ) -> int:
        """Tự động nạp các đoạn đường từ file JSON theo ID của video trong data/draw_roi_id."""
        zones_data = load_roi_from_file(config_file, target_size=target_size, video_source=video_source)
        self.zones.clear()
        for z in zones_data:
            self.add_zone(
                zone_id=z["id"],
                name=z["name"],
                polygon=z["points"],
                color=z.get("color", (0, 255, 255)),
            )
        if self.zones:
            print(f"[FlowCounter] Đã nạp thành công {len(self.zones)} đoạn đường theo ID video.")
        return len(self.zones)

    def add_tripwire(
        self,
        name: str,
        start_point: Tuple[int, int],
        end_point: Tuple[int, int],
        color: Tuple[int, int, int] = (0, 255, 255),
    ) -> Tripwire:
        """Thêm một vạch đếm cắt ngang làn đường."""
        tw = Tripwire(name=name, start_point=start_point, end_point=end_point, color=color)
        self.tripwires[name] = tw
        return tw

    def update(self, active_vehicles: List[Any], current_ts: Optional[float] = None) -> Dict[str, Any]:
        """
        Cập nhật lưu lượng cho tất cả các đoạn đường và các vạch đếm.

        :param active_vehicles: Danh sách xe đang chạy từ VehicleTracker.update()
        :param current_ts: Dấu thời gian chuẩn (giây video với file cục bộ, monotonic với live stream)
        :return: Báo cáo chi tiết lưu lượng
        """
        all_events = []

        # 1. Cập nhật lưu lượng theo từng đoạn đường (Zones)
        zones_report = {}
        for zid, zone in self.zones.items():
            evs = zone.update(active_vehicles, current_ts=current_ts)
            all_events.extend(evs)
            zones_report[zid] = {
                "name": zone.name,
                "color": zone.color,
                "total_flow": zone.total_flow,
                "active_occupancy": zone.active_occupancy,
                "window_seconds": zone.window_seconds,
                "window_total": zone.window_total,
                "window_by_class": zone.window_by_class,
                "pcu_score": zone.pcu_score,
                "congestion_reason": zone.congestion_reason,
                "density_level": zone.density_level,
                "density_color": zone.density_color,
                "thresholds": {
                    "medium": zone.medium_threshold,
                    "heavy": zone.heavy_threshold,
                },
                "by_class": zone.class_counts,
            }

        # 2. Cập nhật lưu lượng vạch đếm (Tripwires nếu có)
        tripwires_report = {}
        for tw_name, tw in self.tripwires.items():
            for veh in active_vehicles:
                tid = veh.track_id if hasattr(veh, "track_id") else veh["track_id"]
                traj = veh.trajectory if hasattr(veh, "trajectory") else veh.get("trajectory", [])
                cls_name = veh.class_name if hasattr(veh, "class_name") else veh.get("class_name", "vehicle")
                crossed = tw.check_crossing(tid, traj, class_name=cls_name)
                if crossed:
                    all_events.append({
                        "type": "TRIPWIRE_CROSS",
                        "tripwire": tw_name,
                        "track_id": tid,
                        "class_name": cls_name,
                        "direction": crossed,
                    })

            tripwires_report[tw_name] = {
                "in": tw.in_count,
                "out": tw.out_count,
                "total": tw.in_count + tw.out_count,
                "by_class": tw.class_counts,
            }

        # Gộp duy nhất theo track_id trên toàn bộ các Zone (chống đếm trùng 1 xe đi qua 2 Zone)
        unique_window_ids: Dict[int, str] = {}
        for zone in self.zones.values():
            for tid, info in zone.window_vehicles.items():
                unique_window_ids[tid] = normalize_vehicle_class(info["class_name"])

        global_window_by_class = {"motorcycle": 0, "car": 0, "bus": 0, "truck": 0}
        for cls_name in unique_window_ids.values():
            global_window_by_class[cls_name] = global_window_by_class.get(cls_name, 0) + 1

        return {
            "zones": zones_report,
            "tripwires": tripwires_report,
            "events": all_events,
            "global_window_total": len(unique_window_ids),
            "global_window_by_class": global_window_by_class,
        }


def stream_flow_counter(
    source: Optional[Union[str, int]] = None,
    roi_source: Optional[Union[str, int]] = None,
    model_path: str = YOLO_VEHICLE_MODEL,
    conf_threshold: float = DEFAULT_VEHICLE_CONF,
    roi_file: str = ROI_CONFIG_FILE,
    draw_roi: bool = False,
    redraw_roi: bool = False,
    confirm_time: float = 1.0,
    medium_threshold: int = DENSITY_MEDIUM_THRESHOLD,
    heavy_threshold: int = DENSITY_HEAVY_THRESHOLD,
    window_seconds: float = 60.0,
    confirm_hold_seconds: float = 1.0,
    pcu_weights: Optional[Dict[str, float]] = None,
    skip_frames: int = 0,
    max_frames: int = 0,
    threaded: bool = False,
):
    """
    Generator stream phân tích lưu lượng & mật độ giao thông từ MỌI nguồn đầu vào:
    - File video cục bộ (.mp4, .avi, .mov, ...)
    - Webcam (0, "0", "webcam:0")
    - Camera IP / RTSP (rtsp://...)
    - HTTP / HTTPS / MJPEG / HLS (.m3u8)

    Yields: Dict {"frame": annotated_frame, "report": flow_report, "frame_idx": idx, "fps": curr_fps, "stream": stream, "flow_counter": flow_counter}
    """
    from core.detection.vehicle_detect import VehicleDetector
    from core.detection.tracker import VehicleTracker

    fallback_vid = SAMPLE_VIDEO_HIGHWAY if os.path.exists(SAMPLE_VIDEO_HIGHWAY) else SAMPLE_VIDEO_VEHICLES
    resolved_src = resolve_video_source(source, fallback=fallback_vid)
    live_mode = is_live_stream(resolved_src)

    stream = VideoStream(resolved_src, reconnect=live_mode, threaded=threaded and live_mode)
    width, height = stream.width, stream.height
    fps = stream.fps

    flow_counter = FlowCounter(
        medium_threshold=medium_threshold,
        heavy_threshold=heavy_threshold,
        window_seconds=window_seconds,
        confirm_hold_seconds=confirm_hold_seconds,
        pcu_weights=pcu_weights,
    )

    roi_key_src = roi_source if roi_source is not None else resolved_src
    if draw_roi or redraw_roi:
        zones_drawn = select_roi_interactive(
            video_source=roi_key_src,
            save_path=roi_file,
            force_redraw=redraw_roi,
        )
        if zones_drawn:
            for z in zones_drawn:
                flow_counter.add_zone(
                    zone_id=z["id"],
                    name=z["name"],
                    polygon=z["points"],
                    color=z.get("color", (0, 255, 255)),
                )
    else:
        flow_counter.load_zones_from_config(
            roi_file,
            target_size=(width, height),
            video_source=roi_key_src,
        )

    if not flow_counter.zones:
        mid_x = int(width * 0.5)
        p_zone1 = np.array([
            [int(width * 0.10), int(height * 0.95)],
            [int(width * 0.35), int(height * 0.40)],
            [int(mid_x), int(height * 0.40)],
            [int(mid_x), int(height * 0.95)],
        ], dtype=np.int32)
        p_zone2 = np.array([
            [int(mid_x), int(height * 0.95)],
            [int(mid_x), int(height * 0.40)],
            [int(width * 0.65), int(height * 0.40)],
            [int(width * 0.90), int(height * 0.95)],
        ], dtype=np.int32)
        flow_counter.add_zone("zone_1", "Zone 1", p_zone1, (0, 255, 255))
        flow_counter.add_zone("zone_2", "Zone 2", p_zone2, (255, 191, 0))

    zones_list = [
        {"id": z.zone_id, "name": z.name, "color": z.color, "points": z.polygon}
        for z in flow_counter.zones.values()
    ]

    # Hạ nhẹ conf xuống tối đa 0.18 khi chạy phân tích lưu lượng để bắt đủ xe nhỏ/xe bị che 1 phần khi đường đông
    effective_conf = min(float(conf_threshold), 0.18)
    detector = VehicleDetector(model_path=model_path, conf_threshold=effective_conf, iou_threshold=0.60, roi_zones=zones_list)
    tracker = VehicleTracker(history_length=30, only_roi=True, confirm_time=confirm_time)
    visualizer = Visualizer(draw_trajectory=False)

    try:
        video_fps = float(fps) if (fps and fps > 1.0) else 30.0
        for idx, frame in stream.iter_frames(skip_frames=skip_frames):
            t0 = time.time()

            # Với video cục bộ: dùng đúng thời gian thực của video (idx / video_fps)
            # để cửa sổ PCU giữ chính xác đúng 60.0s kể cả khi AI chạy nhanh/chậm hơn FPS gốc hoặc khi Pause.
            # Với live stream / YouTube Live: dùng đồng hồ đơn điệu time.monotonic().
            curr_sim_ts = time.monotonic() if live_mode else (float(idx) / video_fps)

            raw_tracked, _ = detector.track(frame, persist=True)
            active_vehicles = tracker.update(raw_tracked, frame_idx=idx, roi_zones=zones_list, fps=fps)
            flow_report = flow_counter.update(active_vehicles, current_ts=curr_sim_ts)
            curr_fps = 1.0 / max(1e-4, time.time() - t0)

            for z in flow_counter.zones.values():
                frame = visualizer.draw_roi_grid(
                    frame=frame,
                    roi_polygon=z.polygon,
                    color=z.density_color,
                    label=f"{z.name.upper()} [{z.density_level} | {z.pcu_score:.1f} PCU | {z.window_total} xe/{int(z.window_seconds)}s]",
                )

            for veh in active_vehicles:
                frame = visualizer.draw_vehicle(
                    frame,
                    veh,
                    show_track_id=False,
                    show_confidence=False,
                    show_direction=False,
                    show_checking_status=False,
                    show_centroid=False,
                )

            frame = visualizer.draw_flow_dashboard(
                frame=frame,
                fps=curr_fps,
                zone_reports=flow_report["zones"],
                total_active=len(active_vehicles),
            )

            yield {
                "frame": frame,
                "report": flow_report,
                "frame_idx": idx,
                "fps": curr_fps,
                "stream": stream,
                "flow_counter": flow_counter,
            }

            if 0 < max_frames <= idx:
                break
    finally:
        stream.release()


def main():
    """Chạy trực tiếp module phân tích lưu lượng từ mọi nguồn (File, Webcam, RTSP, HTTP/HLS)."""
    parser = argparse.ArgumentParser(description="Chạy kiểm soát lưu lượng giao thông theo từng đoạn đường (Flow Counter)")
    parser.add_argument("--source", "--video", dest="source", type=str, default=None, help="Nguồn đầu vào: file video, webcam (0 / webcam:0), RTSP (rtsp://...), HTTP/HLS (http://...)")
    parser.add_argument("--model", type=str, default=YOLO_VEHICLE_MODEL, help="Đường dẫn mô hình YOLO (.pt)")
    parser.add_argument("--conf", type=float, default=DEFAULT_VEHICLE_CONF, help="Ngưỡng tự tin phát hiện")
    parser.add_argument("--output", type=str, default=os.path.join(CORE_DIR, "data", "test_flow_output.mp4"), help="Đường dẫn video kết quả")
    parser.add_argument("--no-save", action="store_true", help="Không ghi file video đầu ra (hữu ích cho camera live)")
    parser.add_argument("--max-frames", type=int, default=0, help="Số frame tối đa (0 = toàn bộ video / chạy liên tục)")
    parser.add_argument("--skip-frames", type=int, default=0, help="Số frame bỏ qua giữa mỗi lần xử lý để tăng tốc")
    parser.add_argument("--draw-roi", action="store_true", help="Mở công cụ tự click chuột vẽ 2 hoặc nhiều đoạn đường bằng chuột trước khi chạy")
    parser.add_argument("--redraw-roi", action="store_true", help="Bắt buộc mở cửa sổ vẽ lại ROI mới cho nguồn hiện tại")
    parser.add_argument("--roi-file", type=str, default=ROI_CONFIG_FILE, help="Đường dẫn file JSON cấu hình các đoạn đường")
    parser.add_argument("--confirm-time", type=float, default=1.0, help="Thời gian quan sát/check trước khi xác nhận loại xe và cộng bộ đếm (giây)")
    parser.add_argument("--medium-thresh", type=int, default=DENSITY_MEDIUM_THRESHOLD, help="Ngưỡng số xe cho mức mật độ trung bình (MODERATE)")
    parser.add_argument("--heavy-thresh", type=int, default=DENSITY_HEAVY_THRESHOLD, help="Ngưỡng số xe cho mức mật độ đông đúc (HEAVY)")
    parser.add_argument("--show", action="store_true", help="Hiển thị cửa sổ OpenCV")
    args = parser.parse_args()

    fallback_vid = SAMPLE_VIDEO_HIGHWAY if os.path.exists(SAMPLE_VIDEO_HIGHWAY) else SAMPLE_VIDEO_VEHICLES
    resolved_src = resolve_video_source(args.source, fallback=fallback_vid)
    print(f"[START] Chạy FlowCounter kiểm soát lưu lượng trên nguồn: {resolved_src} (Live={is_live_stream(resolved_src)})")
    print(f"[DENSITY THRESHOLDS] CLEAR < {args.medium_thresh} | MODERATE >= {args.medium_thresh} | HEAVY >= {args.heavy_thresh}")

    writer = None
    frame_idx = 0
    last_counter = None
    t_start = time.time()

    try:
        for item in stream_flow_counter(
            source=resolved_src,
            model_path=args.model,
            conf_threshold=args.conf,
            roi_file=args.roi_file,
            draw_roi=args.draw_roi,
            redraw_roi=args.redraw_roi,
            confirm_time=args.confirm_time,
            medium_threshold=args.medium_thresh,
            heavy_threshold=args.heavy_thresh,
            skip_frames=args.skip_frames,
            max_frames=args.max_frames,
        ):
            frame = item["frame"]
            flow_report = item["report"]
            frame_idx = item["frame_idx"]
            curr_fps = item["fps"]
            stream = item["stream"]
            last_counter = item["flow_counter"]

            if writer is None and not args.no_save and args.output:
                writer = VideoWriterHelper(output_path=args.output, fps=stream.fps, frame_size=(stream.width, stream.height))

            for ev in flow_report["events"]:
                if ev["type"] == "ZONE_ENTRY":
                    print(f"[{frame_idx}] Xe #{ev['track_id']} ({ev['class_name']}) -> {ev['zone_name']}")
                elif ev["type"] == "DENSITY_CHANGED":
                    print(
                        f"[{frame_idx}] [DENSITY ALERT] {ev['zone_name']}: "
                        f"{ev['previous_level']} -> {ev['density_level']} "
                        f"(Active: {ev['active_occupancy']})"
                    )

            if writer is not None:
                writer.write(frame)

            if args.show:
                cv2.imshow("Traffic Flow Monitor", frame)
                if cv2.waitKey(1) & 0xFF == ord('q'):
                    break

            if frame_idx % 25 == 0:
                summary_line = " | ".join(
                    [f"{z['name']}: {z['total_flow']} xe ({z['density_level']}, Act: {z['active_occupancy']})" for z in flow_report['zones'].values()]
                )
                total_f = stream.total_frames if stream.total_frames > 0 else "LIVE"
                print(f"Frame [{frame_idx}/{total_f}] | FPS: {curr_fps:.1f} | {summary_line}")
    finally:
        if writer is not None:
            writer.release()
        if args.show:
            cv2.destroyAllWindows()

    print("=" * 70)
    print(f"[HOÀN TẤT] Phân tích lưu lượng xong {frame_idx} frames trong {time.time() - t_start:.2f}s.")
    if last_counter is not None:
        print("BÁO CÁO LƯU LƯỢNG CHI TIẾT THEO TỪNG ĐOẠN ĐƯỜNG:")
        for zid, z in last_counter.zones.items():
            print(f"  + {z.name:<25}: Tổng lưu lượng = {z.total_flow} xe | Mật độ cuối: {z.density_level}")
            for cls_name, c in z.class_counts.items():
                print(f"      * {cls_name:<10}: {c} xe")
    if not args.no_save and args.output:
        print(f"-> Video kết quả lưu tại: {args.output}")
    print("=" * 70)


if __name__ == "__main__":
    main()
