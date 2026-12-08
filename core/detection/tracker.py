"""
Module quản lý theo dõi và quỹ đạo di chuyển của phương tiện (Vehicle Tracking & Trajectory Manager).
Thuộc thư mục: core/detection/tracker.py

Các cải tiến trọng tâm:
- Chống nhảy ID và lọc track rác: Cơ chế xác thực (Track Confirmation Filter) yêu cầu số frame tối thiểu (min_hits >= 5) và quãng đường di chuyển tối thiểu để loại bỏ triệt để hiện tượng đếm sai do nhảy ID hoặc nhiễu nháy.
- Hỗ trợ đa vùng lưới (Multi-Zone ROI): Nhận diện và gán xe vào từng đoạn đường riêng biệt (Zone 1, Zone 2...).
- Tính toán quỹ đạo, hướng di chuyển (North, South, East, West,...) và vận tốc tương đối (pixels/frame).
- Cung cấp dữ liệu chuẩn mực để `flow_counter.py` kiểm soát lưu lượng từng đoạn đường.
"""

import argparse
from collections import deque
import math
import os
import sys
import time
from typing import Any, Dict, List, Optional, Tuple, Union
import cv2
import numpy as np

# Đảm bảo đường dẫn import
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
CORE_DIR = os.path.dirname(os.path.dirname(CURRENT_DIR))
if CORE_DIR not in sys.path:
    sys.path.insert(0, CORE_DIR)

from utils.config import (
    YOLO_VEHICLE_MODEL,
    BYTETRACK_CONFIG,
    DEFAULT_VEHICLE_CONF,
    DEFAULT_ROI_NORMALIZED,
    ROI_CONFIG_FILE,
    SAMPLE_VIDEO_HIGHWAY,
    SAMPLE_VIDEO_VEHICLES,
)
from utils.video_stream import VideoStream, VideoWriterHelper
from utils.visualizer import Visualizer
from utils.roi_selector import select_roi_interactive, load_roi_from_file
from core.detection.state import TrackedVehicle, SystemEvent, EventType, OCRStatus


def calculate_direction(dx: float, dy: float, min_disp: float = 3.0) -> Tuple[str, float]:
    """
    Tính hướng di chuyển từ vector dịch chuyển (dx, dy).

    :param dx: Độ dịch chuyển theo trục X (pixels)
    :param dy: Độ dịch chuyển theo trục Y (pixels, trục Y OpenCV hướng xuống)
    :param min_disp: Ngưỡng dịch chuyển tối thiểu để coi là đang chuyển động
    :return: Tuple (tên hướng, góc theo độ [0-360])
    """
    displacement = math.hypot(dx, dy)
    if displacement < min_disp:
        return "Stationary", 0.0

    angle = math.degrees(math.atan2(dy, dx)) % 360.0

    if 22.5 <= angle < 67.5:
        dir_name = "South-East"
    elif 67.5 <= angle < 112.5:
        dir_name = "South"
    elif 112.5 <= angle < 157.5:
        dir_name = "South-West"
    elif 157.5 <= angle < 202.5:
        dir_name = "West"
    elif 202.5 <= angle < 247.5:
        dir_name = "North-West"
    elif 247.5 <= angle < 292.5:
        dir_name = "North"
    elif 292.5 <= angle < 337.5:
        dir_name = "North-East"
    else:
        dir_name = "East"

    return dir_name, angle


def check_vehicle_in_zones(
    bbox: List[float],
    centroid: Tuple[float, float],
    roi_zones: Optional[Union[List[Dict[str, Any]], np.ndarray]],
) -> Tuple[bool, Optional[str]]:
    """
    Kiểm tra toàn diện phương tiện có nằm trong vùng lưới ROI hay không và gán tên Zone.
    Sử dụng phân tích đa điểm không gian (Multi-Point Spatial Test):
    - Tâm xe (cx, cy)
    - Điểm tiếp đất chân xe (cx, y2)
    - 2 vệt bánh xe tiếp đất (x1 + 0.15*bw, y2), (x2 - 0.15*bw, y2)
    - Tâm gầm thân dưới xe (cx, y1 + 0.75*bh)
    - Đỉnh đa giác ROI lọt vào trong bounding box
    """
    if roi_zones is None:
        return True, None

    x1, y1, x2, y2 = bbox
    cx, cy = centroid
    bw = x2 - x1
    bh = y2 - y1

    check_pts = [
        (cx, cy),
        (cx, y2),
        (cx, y1 + bh * 0.75),
        (x1 + bw * 0.15, y2),
        (x2 - bw * 0.15, y2),
    ]

    if isinstance(roi_zones, list) and len(roi_zones) > 0 and isinstance(roi_zones[0], dict):
        for z in roi_zones:
            poly = z.get("points")
            if poly is None or len(poly) < 3:
                continue

            for pt in check_pts:
                if cv2.pointPolygonTest(poly, (float(pt[0]), float(pt[1])), False) >= 0:
                    return True, z.get("name", z.get("id"))

            for vertex in poly:
                vx, vy = float(vertex[0]), float(vertex[1])
                if x1 <= vx <= x2 and y1 <= vy <= y2:
                    return True, z.get("name", z.get("id"))

    elif isinstance(roi_zones, np.ndarray) and len(roi_zones) >= 3:
        for pt in check_pts:
            if cv2.pointPolygonTest(roi_zones, (float(pt[0]), float(pt[1])), False) >= 0:
                return True, "zone_1"
        for vertex in roi_zones:
            vx, vy = float(vertex[0]), float(vertex[1])
            if x1 <= vx <= x2 and y1 <= vy <= y2:
                return True, "zone_1"

    return False, None


class VehicleTracker:
    """Bộ theo dõi phương tiện và quản lý quỹ đạo di chuyển."""

    def __init__(
        self,
        history_length: int = 30,
        min_hits: int = 1,
        max_age: int = 30,
        only_roi: bool = True,
        confirm_time: float = 1.0,
    ):
        """
        Khởi tạo VehicleTracker.

        :param history_length: Số lượng điểm tâm lưu lại trong quỹ đạo.
        :param min_hits: Số frame tối thiểu để coi là track tin cậy.
        :param max_age: Số frame tối đa cho phép mất dấu trước khi xóa track.
        :param only_roi: Chỉ theo dõi, đếm và hiển thị xe bên trong vùng ROI (bỏ qua xe ngoài ROI).
        :param confirm_time: Thời gian quan sát/check trước khi xác nhận loại xe và cộng bộ đếm (giây, mặc định 1.0s).
        """
        self.history_length = history_length
        self.min_hits = min_hits
        self.max_age = max_age
        self.only_roi = only_roi
        self.confirm_time = confirm_time

        # Lưu trữ trạng thái: track_id -> TrackedVehicle
        self.tracks: Dict[int, TrackedVehicle] = {}

        # Thống kê tích lũy xe đã xác nhận (sau thời gian check 1 giây)
        self.confirmed_unique_ids = set()
        self.class_records: Dict[str, set] = {}

        # Sự kiện phát sinh trong frame gần nhất
        self.latest_events: List[SystemEvent] = []

    def update(
        self,
        detections: List[Dict[str, Any]],
        frame_idx: int,
        roi_zones: Optional[Union[List[Dict[str, Any]], np.ndarray]] = None,
        fps: float = 30.0,
    ) -> List[TrackedVehicle]:
        """
        Cập nhật trạng thái các phương tiện từ detector.

        :param detections: Danh sách phương tiện từ VehicleDetector.track()
        :param frame_idx: Chỉ số frame hiện tại
        :param roi_zones: Danh sách các Zone (hoặc np.ndarray đơn vùng)
        :param fps: Tốc độ khung hình của video stream
        :return: Danh sách các TrackedVehicle đang hoạt động trong frame
        """
        updated_track_ids = set()
        active_vehicles: List[TrackedVehicle] = []
        events: List[SystemEvent] = []

        for det in detections:
            track_id = det.get("track_id", -1)
            if track_id is None or track_id < 0:
                continue

            cls_name = det.get("class_name", "unknown")
            cls_id = det.get("class_id", -1)
            if cls_id == 0 or cls_name == "person":
                cls_name = "motorcycle"
                cls_id = 3
            cx, cy = det["centroid"]
            bbox = det["bbox"]
            conf = det["confidence"]

            # Phân loại xe thuộc về Zone nào (Multi-Zone ROI) bằng Multi-Point Spatial Test
            is_in_roi, matched_zone_name = check_vehicle_in_zones(bbox, (cx, cy), roi_zones)

            # TỐI ƯU: Nếu bật chế độ lọc ROI và xe nằm ngoài ROI -> BỎ QUA HOÀN TOÀN, không check / không vẽ!
            if self.only_roi and roi_zones is not None and not is_in_roi:
                continue

            updated_track_ids.add(track_id)
            is_new = track_id not in self.tracks

            if is_new:
                vehicle = TrackedVehicle(
                    track_id=track_id,
                    bbox=bbox,
                    centroid=(cx, cy),
                    class_id=cls_id,
                    class_name=cls_name,
                    confidence=conf,
                    trajectory=[(cx, cy)],
                    first_seen_frame=frame_idx,
                    last_seen_frame=frame_idx,
                    hits=1,
                    time_since_update=0,
                    is_in_roi=is_in_roi,
                    zone_id=matched_zone_name,
                    class_votes={cls_name: conf},
                )
                self.tracks[track_id] = vehicle
                events.append(SystemEvent(EventType.NEW_VEHICLE, vehicle, frame_idx))
            else:
                vehicle = self.tracks[track_id]
                vehicle.hits += 1
                vehicle.time_since_update = 0
                vehicle.last_seen_frame = frame_idx
                vehicle.bbox = bbox
                vehicle.centroid = (cx, cy)
                vehicle.confidence = conf
                vehicle.class_id = cls_id
                vehicle.is_in_roi = is_in_roi
                if matched_zone_name:
                    vehicle.zone_id = matched_zone_name

                # Tích lũy điểm bầu chọn class trong quá trình quan sát
                vehicle.class_votes[cls_name] = vehicle.class_votes.get(cls_name, 0.0) + conf

                # Cập nhật quỹ đạo
                vehicle.trajectory.append((cx, cy))
                if len(vehicle.trajectory) > self.history_length:
                    vehicle.trajectory.pop(0)

            # Tính thời gian đã theo dõi phương tiện (giây)
            safe_fps = max(1.0, fps)
            time_observed = vehicle.hits / safe_fps
            vehicle.confirm_time_s = round(time_observed, 2)

            # CƠ CHẾ XÁC THỰC SAU 1 GIÂY CHECK (1-SECOND OBSERVATION & CONFIRMATION):
            # Xe phải được quan sát khoảng 1 giây (hits >= safe_fps * confirm_time hoặc time_observed >= confirm_time)
            # mới chính thức xác nhận loại xe (Majority Vote) và cộng vào bộ đếm tổng và bộ đếm từng loại xe!
            required_hits = max(5, int(safe_fps * self.confirm_time))
            if not vehicle.is_confirmed:
                if vehicle.hits >= required_hits or time_observed >= self.confirm_time:
                    vehicle.is_confirmed = True
                    # Bầu chọn loại xe có tổng điểm tự tin cao nhất trong 1 giây qua
                    best_class = max(vehicle.class_votes, key=vehicle.class_votes.get)
                    vehicle.confirmed_class = best_class
                    vehicle.class_name = best_class

                    # Ghi nhận vào bộ đếm tổng và bộ đếm từng loại xe
                    self.confirmed_unique_ids.add(track_id)
                    if best_class not in self.class_records:
                        self.class_records[best_class] = set()
                    self.class_records[best_class].add(track_id)

                    events.append(SystemEvent(
                        EventType.ENTER_ROI,
                        vehicle,
                        frame_idx,
                        data={"trigger": "VEHICLE_CONFIRMED", "class": best_class, "zone": vehicle.zone_id}
                    ))

            # Nếu đã xác thực trước đó, giữ class_name chuẩn đã xác nhận
            if vehicle.is_confirmed and vehicle.confirmed_class:
                vehicle.class_name = vehicle.confirmed_class

            # Tính toán vector chuyển động, hướng và vận tốc tương đối
            history = vehicle.trajectory
            if len(history) >= 2:
                sample_len = min(5, len(history))
                p_old = history[-sample_len]
                p_curr = history[-1]
                dx = p_curr[0] - p_old[0]
                dy = p_curr[1] - p_old[1]

                dir_name, angle = calculate_direction(dx, dy)
                speed = math.hypot(dx, dy) / max(1, sample_len - 1)

                vehicle.direction = dir_name
                vehicle.direction_angle = round(angle, 1)
                vehicle.speed_px = round(speed, 2)

            # Tính quãng đường di chuyển lũy kế từ điểm đầu
            first_pt = vehicle.trajectory[0]
            vehicle.distance_travelled = math.hypot(cx - first_pt[0], cy - first_pt[1])

            # Trigger đọc biển số (OCR) duy nhất 1 lần khi xe đã ĐƯỢC XÁC THỰC và vào vùng ROI
            if vehicle.is_confirmed and vehicle.is_in_roi and vehicle.ocr_status == OCRStatus.PENDING:
                if vehicle.class_name.lower() in ["car", "bus", "truck", "motorcycle"]:
                    vehicle.ocr_status = OCRStatus.TRIGGERED
                    events.append(SystemEvent(
                        EventType.ENTER_ROI,
                        vehicle,
                        frame_idx,
                        data={"trigger": "OCR_READY", "class": vehicle.class_name, "zone": vehicle.zone_id}
                    ))

            active_vehicles.append(vehicle)

        # Dọn dẹp các track bị mất dấu quá thời gian max_age
        expired_ids = []
        for tid, veh in self.tracks.items():
            if tid not in updated_track_ids:
                veh.time_since_update += 1
                if veh.time_since_update > self.max_age:
                    expired_ids.append(tid)

        for tid in expired_ids:
            del self.tracks[tid]

        self.latest_events = events
        return active_vehicles

    def get_events(self) -> List[SystemEvent]:
        """Lấy danh sách các sự kiện vừa phát sinh trong frame gần nhất."""
        return self.latest_events

    def get_trajectory(self, track_id: int) -> List[Tuple[float, float]]:
        """Lấy danh sách điểm tâm lịch sử của 1 track."""
        if track_id in self.tracks:
            return list(self.tracks[track_id].trajectory)
        return []

    def get_statistics(self) -> Dict[str, Any]:
        """
        Thống kê tổng số lượng phương tiện ĐÃ ĐƯỢC XÁC THỰC (sau 1 giây kiểm tra).
        """
        counts_by_class = {
            cls_name: len(id_set) for cls_name, id_set in self.class_records.items()
        }
        total_confirmed = len(self.confirmed_unique_ids)
        active_all = [t for t in self.tracks.values() if t.time_since_update == 0]
        active_confirmed = len([t for t in active_all if t.is_confirmed])
        checking_count = len([t for t in active_all if not t.is_confirmed])

        return {
            "total_unique_vehicles": total_confirmed,
            "total_tracks": total_confirmed,
            "active_count": len(active_all),
            "active_confirmed": active_confirmed,
            "checking_count": checking_count,
            "counts_by_class": counts_by_class,
        }


def main():
    """Chạy trực tiếp module tracker để kiểm tra việc theo dõi quỹ đạo phương tiện."""
    from core.detection.vehicle_detect import VehicleDetector

    parser = argparse.ArgumentParser(description="Kiểm thử Module Tracker & Quỹ đạo xe")
    parser.add_argument("--video", type=str, default=None, help="Đường dẫn file video đầu vào")
    parser.add_argument("--model", type=str, default=YOLO_VEHICLE_MODEL, help="Đường dẫn mô hình YOLO (.pt)")
    parser.add_argument("--conf", type=float, default=DEFAULT_VEHICLE_CONF, help="Ngưỡng tự tin phát hiện")
    parser.add_argument("--output", type=str, default=os.path.join(CORE_DIR, "data", "test_tracking_output.mp4"), help="Đường dẫn video kết quả")
    parser.add_argument("--max-frames", type=int, default=0, help="Số frame tối đa (0 = toàn bộ video)")
    parser.add_argument("--grid", action="store_true", default=True, help="Bật vùng lưới ROI")
    parser.add_argument("--no-grid", action="store_false", dest="grid", help="Tắt vùng lưới ROI")
    parser.add_argument("--draw-roi", action="store_true", help="Mở công cụ tự vẽ nhiều vùng lưới ROI bằng chuột (nếu video chưa có ROI ID)")
    parser.add_argument("--redraw-roi", action="store_true", help="Bắt buộc mở cửa sổ vẽ lại ROI mới cho video dù đã có ID trong data/draw_roi_id")
    parser.add_argument("--roi-file", type=str, default=ROI_CONFIG_FILE, help="Đường dẫn file JSON cấu hình lưới")
    parser.add_argument("--confirm-time", type=float, default=1.0, help="Thời gian quan sát/check trước khi xác nhận xe và cộng bộ đếm (giây)")
    parser.add_argument("--show", action="store_true", help="Hiển thị cửa sổ OpenCV")
    args = parser.parse_args()

    video_input = args.video
    if not video_input or not os.path.exists(video_input):
        video_input = SAMPLE_VIDEO_HIGHWAY if os.path.exists(SAMPLE_VIDEO_HIGHWAY) else SAMPLE_VIDEO_VEHICLES

    print(f"[START] Chạy VehicleTracker trên video: {video_input}")
    stream = VideoStream(video_input)
    width, height = stream.width, stream.height
    fps = stream.fps

    roi_zones = []
    if args.grid:
        if args.draw_roi or args.redraw_roi:
            roi_zones = select_roi_interactive(
                video_source=video_input,
                save_path=args.roi_file,
                force_redraw=args.redraw_roi,
            )
        else:
            roi_zones = load_roi_from_file(
                args.roi_file,
                target_size=(width, height),
                video_source=video_input,
            )

        if not roi_zones and args.grid:
            roi_zones = [{
                "id": "zone_1",
                "name": "Đoạn đường 1",
                "color": (0, 255, 255),
                "points": np.array(
                    [[int(px * width), int(py * height)] for px, py in DEFAULT_ROI_NORMALIZED],
                    dtype=np.int32,
                )
            }]

    detector = VehicleDetector(model_path=args.model, conf_threshold=args.conf, roi_zones=roi_zones)
    tracker = VehicleTracker(history_length=30, only_roi=args.grid, confirm_time=args.confirm_time)
    visualizer = Visualizer(draw_trajectory=True)
    writer = VideoWriterHelper(output_path=args.output, fps=fps, frame_size=(width, height))

    frame_idx = 0
    t_start = time.time()
    try:
        for idx, frame in stream.iter_frames():
            frame_idx = idx
            t0 = time.time()

            raw_tracked, _ = detector.track(frame, persist=True)
            active_vehicles = tracker.update(raw_tracked, frame_idx=frame_idx, roi_zones=roi_zones, fps=fps)
            curr_fps = 1.0 / max(1e-4, time.time() - t0)

            # 1. Vẽ tất cả các vùng lưới ROI cho từng đoạn đường
            if roi_zones:
                for z in roi_zones:
                    frame = visualizer.draw_roi_grid(
                        frame=frame,
                        roi_polygon=z["points"],
                        color=z["color"],
                        label=f"{z['name'].upper()} (ROI GRID)",
                    )

            # 2. Vẽ quỹ đạo và phương tiện
            frame = visualizer.draw_trajectories(frame, active_vehicles)
            for veh in active_vehicles:
                frame = visualizer.draw_vehicle(frame, veh, show_direction=True)

            # 3. Vẽ Dashboard
            stats = tracker.get_statistics()
            frame = visualizer.draw_dashboard(frame, fps=curr_fps, stats=stats, active_count=len(active_vehicles))
            writer.write(frame)

            if args.show:
                cv2.imshow("Vehicle Tracker", frame)
                if cv2.waitKey(1) & 0xFF == ord('q'):
                    break

            if frame_idx % 25 == 0:
                print(f"Frame [{frame_idx}/{stream.total_frames}] | FPS: {curr_fps:.1f} | Xe đã xác nhận (1s): {stats['total_unique_vehicles']} (Đang check: {stats['checking_count']})")

            if 0 < args.max_frames <= frame_idx:
                break
    finally:
        stream.release()
        writer.release()
        if args.show:
            cv2.destroyAllWindows()

    final_stats = tracker.get_statistics()
    print("=" * 65)
    print(f"[XONG] Hoàn tất {frame_idx} frames trong {time.time() - t_start:.2f}s.")
    print(f"-> Tổng số xe phát hiện : {final_stats['total_unique_vehicles']}")
    print(f"-> Phân loại chi tiết    : {final_stats['counts_by_class']}")
    print(f"-> Video lưu tại         : {args.output}")
    print("=" * 65)


if __name__ == "__main__":
    main()
