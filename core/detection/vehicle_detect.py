"""
Module phát hiện và theo dõi phương tiện giao thông (Vehicle Detection & Tracking).
Thuộc thư mục: core/detection/vehicle_detect.py

Chức năng:
- Tải mô hình YOLO để nhận diện các loại phương tiện (Ô tô, Xe máy, Xe buýt, Xe tải, Xe đạp).
- Tích hợp ByteTrack gán ID liên tục và ổn định.
- Hỗ trợ đa vùng lưới (Multi-Zone ROI): Chỉ phát hiện và theo dõi xe bên trong các đoạn đường quy định.
- Chuẩn hóa dữ liệu đầu ra: bbox, confidence, class_id, class_name, centroid, track_id.
- Có thể chạy trực tiếp module độc lập: python core/detection/vehicle_detect.py
"""

import argparse
import os
import sys
import time
from typing import Any, Dict, List, Optional, Tuple, Union
import cv2
import numpy as np
import torch
from ultralytics import YOLO

# Đảm bảo import được utils và config từ thư mục gốc
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
CORE_DIR = os.path.dirname(os.path.dirname(CURRENT_DIR))
if CORE_DIR not in sys.path:
    sys.path.insert(0, CORE_DIR)

from utils.config import (
    YOLO_VEHICLE_MODEL,
    BYTETRACK_CONFIG,
    DEFAULT_VEHICLE_CLASS_IDS,
    VEHICLE_CLASSES,
    DEFAULT_VEHICLE_CONF,
    DEFAULT_VEHICLE_IOU,
    DEFAULT_ROI_NORMALIZED,
    ROI_CONFIG_FILE,
    SAMPLE_VIDEO_HIGHWAY,
    SAMPLE_VIDEO_VEHICLES,
)
from utils.video_stream import VideoStream, VideoWriterHelper
from utils.visualizer import Visualizer
from utils.roi_selector import select_roi_interactive, load_roi_from_file


class VehicleDetector:
    """Bộ phát hiện và theo dõi phương tiện giao thông sử dụng YOLO và ByteTrack, hỗ trợ đa vùng lưới ROI."""

    def __init__(
        self,
        model_path: Optional[str] = None,
        conf_threshold: float = DEFAULT_VEHICLE_CONF,
        iou_threshold: float = DEFAULT_VEHICLE_IOU,
        vehicle_classes: Optional[List[int]] = None,
        tracker_config: Optional[str] = None,
        roi_polygon: Optional[Union[List, np.ndarray]] = None,
        roi_zones: Optional[List[Dict[str, Any]]] = None,
        device: Optional[str] = None,
    ):
        self.model_path = model_path or YOLO_VEHICLE_MODEL
        if not os.path.exists(self.model_path):
            raise FileNotFoundError(f"Không tìm thấy mô hình YOLO tại: {self.model_path}")

        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        print(f"[VehicleDetector] Khởi tạo mô hình từ: {self.model_path} trên thiết bị: {self.device}")
        self.model = YOLO(self.model_path)
        self.conf_threshold = conf_threshold
        self.iou_threshold = max(float(iou_threshold), 0.60)
        self.imgsz = 960
        self.use_half = str(self.device).startswith("cuda")
        self.tracker_config = tracker_config or BYTETRACK_CONFIG

        # Thiết lập các vùng lưới đa giác (Multi-Zone ROI)
        self.roi_zones: List[Dict[str, Any]] = []
        if roi_zones:
            self.set_roi_zones(roi_zones)
        elif roi_polygon is not None:
            self.set_roi(roi_polygon)

        # Lấy danh sách tên class từ model
        self.names = self.model.names

        # Thiết lập class mục tiêu cần lọc
        if vehicle_classes is not None:
            self.target_classes = vehicle_classes
        else:
            self.target_classes = [
                cls_id for cls_id in DEFAULT_VEHICLE_CLASS_IDS if cls_id in self.names
            ]
            if not self.target_classes:
                vehicle_keywords = ["car", "motorcycle", "bike", "bus", "truck", "vehicle"]
                self.target_classes = [
                    cls_id for cls_id, name in self.names.items()
                    if any(kw in str(name).lower() for kw in vehicle_keywords)
                ]

        print(f"[VehicleDetector] Target classes ({len(self.target_classes)}): "
              f"{[f'{cid}:{self.names.get(cid, cid)}' for cid in self.target_classes]}")

    def set_roi(self, roi_polygon: Optional[Union[List, np.ndarray]]) -> None:
        """Thiết lập một vùng lưới đơn."""
        if roi_polygon is not None and len(roi_polygon) >= 3:
            pts = np.array(roi_polygon, dtype=np.int32)
            self.roi_zones = [{"id": "zone_1", "name": "Đoạn đường 1", "points": pts, "color": (0, 255, 255)}]
        else:
            self.roi_zones = []

    def set_roi_zones(self, zones: List[Dict[str, Any]]) -> None:
        """Thiết lập nhiều vùng lưới ROI (Multi-Zone)."""
        self.roi_zones = zones or []
        if self.roi_zones:
            print(f"[VehicleDetector] Đã kích hoạt {len(self.roi_zones)} vùng lưới ROI:")
            for z in self.roi_zones:
                print(f"  + {z.get('name')}: {len(z.get('points', []))} đỉnh")

    def is_point_in_any_zone(self, point: Tuple[float, float]) -> bool:
        """Kiểm tra một điểm có nằm trong bất kỳ vùng lưới nào không."""
        if not self.roi_zones:
            return True
        for z in self.roi_zones:
            poly = z.get("points")
            if poly is not None and len(poly) >= 3:
                if cv2.pointPolygonTest(poly, (float(point[0]), float(point[1])), False) >= 0:
                    return True
        return False

    def is_vehicle_in_roi(self, bbox: List[float], centroid: Tuple[float, float]) -> bool:
        """
        Kiểm tra toàn diện phương tiện có nằm trong vùng lưới ROI hay không.
        Sử dụng phân tích không gian đa điểm (Multi-Point Spatial Test):
        - Tâm xe (cx, cy)
        - Điểm tiếp đất chân bánh xe (cx, y2)
        - 2 vệt bánh xe tiếp đất (x1 + 0.15*bw, y2), (x2 - 0.15*bw, y2)
        - Tâm gầm thân dưới (cx, y1 + 0.75*bh)
        - Đỉnh góc của ROI lọt vào trong bounding box
        """
        if not self.roi_zones:
            return True

        x1, y1, x2, y2 = bbox
        cx, cy = centroid
        bw = x2 - x1
        bh = y2 - y1

        check_points = [
            (cx, cy),
            (cx, y2),
            (cx, y1 + bh * 0.75),
            (x1 + bw * 0.15, y2),
            (x2 - bw * 0.15, y2),
        ]

        for z in self.roi_zones:
            poly = z.get("points")
            if poly is None or len(poly) < 3:
                continue

            # 1. Kiểm tra các điểm trọng yếu của xe có lọt vào đa giác không
            for pt in check_points:
                if cv2.pointPolygonTest(poly, (float(pt[0]), float(pt[1])), False) >= 0:
                    return True

            # 2. Kiểm tra nếu có đỉnh góc của ROI lọt vào trong bbox xe
            for vertex in poly:
                vx, vy = float(vertex[0]), float(vertex[1])
                if x1 <= vx <= x2 and y1 <= vy <= y2:
                    return True

        return False

    def detect(
        self,
        frame: np.ndarray,
        conf: Optional[float] = None,
        classes: Optional[List[int]] = None,
    ) -> List[Dict[str, Any]]:
        target_conf = conf if conf is not None else self.conf_threshold
        target_classes = classes if classes is not None else self.target_classes

        results = self.model(
            frame,
            imgsz=self.imgsz,
            half=self.use_half,
            conf=target_conf,
            iou=self.iou_threshold,
            max_det=300,
            classes=target_classes,
            device=self.device,
            verbose=False,
        )
        result = results[0]

        detections = []
        if result.boxes is not None and len(result.boxes) > 0:
            for box in result.boxes:
                xyxy = box.xyxy[0].cpu().numpy().tolist()
                score = float(box.conf[0].cpu().numpy())
                cls_id = int(box.cls[0].cpu().numpy())
                cls_name = self.names.get(cls_id, str(cls_id))

                x1, y1, x2, y2 = [round(float(v), 2) for v in xyxy]
                cx = round((x1 + x2) / 2.0, 2)
                cy = round((y1 + y2) / 2.0, 2)

                if self.is_vehicle_in_roi([x1, y1, x2, y2], (cx, cy)):
                    detections.append({
                        "bbox": [x1, y1, x2, y2],
                        "confidence": round(score, 4),
                        "class_id": cls_id,
                        "class_name": cls_name,
                        "centroid": (cx, cy),
                    })

        return self.postprocess_two_wheelers(detections)

    def postprocess_two_wheelers(self, objects: List[Dict[str, Any]], iou_thresh: float = 0.18) -> List[Dict[str, Any]]:
        """
        CHỈ hợp nhất cặp (person / class 0) + (motorcycle / class 3) chồng lấn thành 1 xe máy hoàn chỉnh.
        TUYỆT ĐỐI KHÔNG gộp 2 xe máy (motorcycle + motorcycle) hoặc 2 người đi sát nhau khi đường đông!
        """
        if not objects:
            return objects

        others = []
        persons = []
        motorcycles = []

        for obj in objects:
            cid = obj.get("class_id")
            cname = str(obj.get("class_name", "")).lower()
            if cid == 0 or cname == "person":
                persons.append(obj)
            elif cid == 3 or cname == "motorcycle":
                motorcycles.append(obj)
            else:
                if cid in VEHICLE_CLASSES:
                    obj["class_name"] = VEHICLE_CLASSES[cid]
                others.append(obj)

        if not persons and not motorcycles:
            return others

        merged = []
        used_persons = set()

        # Chỉ ghép mỗi chiếc xe máy với tối đa 1 người lái (person) chồng lấn tốt nhất lên nó
        for moto in motorcycles:
            box_m = moto["bbox"]
            best_p_idx = None
            best_iou = 0.0
            for p_idx, pers in enumerate(persons):
                if p_idx in used_persons:
                    continue
                box_p = pers["bbox"]
                ix1 = max(box_m[0], box_p[0])
                iy1 = max(box_m[1], box_p[1])
                ix2 = min(box_m[2], box_p[2])
                iy2 = min(box_m[3], box_p[3])
                inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
                if inter <= 0.0:
                    continue
                am = max(1.0, (box_m[2] - box_m[0]) * (box_m[3] - box_m[1]))
                ap = max(1.0, (box_p[2] - box_p[0]) * (box_p[3] - box_p[1]))
                iou = inter / max(1e-6, am + ap - inter)
                if iou > iou_thresh and iou > best_iou:
                    best_iou = iou
                    best_p_idx = p_idx

            if best_p_idx is not None:
                used_persons.add(best_p_idx)
                pers = persons[best_p_idx]
                box_p = pers["bbox"]
                fused_bbox = [
                    round(min(box_m[0], box_p[0]), 2),
                    round(min(box_m[1], box_p[1]), 2),
                    round(max(box_m[2], box_p[2]), 2),
                    round(max(box_m[3], box_p[3]), 2),
                ]
                cx = round((fused_bbox[0] + fused_bbox[2]) / 2.0, 2)
                cy = round((fused_bbox[1] + fused_bbox[3]) / 2.0, 2)
                conf = max(moto["confidence"], pers["confidence"])
                tid = moto.get("track_id", -1)
                if tid < 0:
                    tid = pers.get("track_id", -1)
                merged.append({
                    "track_id": tid,
                    "bbox": fused_bbox,
                    "confidence": conf,
                    "class_id": 3,
                    "class_name": "motorcycle",
                    "centroid": (cx, cy),
                })
            else:
                obj = moto.copy()
                obj["class_id"] = 3
                obj["class_name"] = "motorcycle"
                merged.append(obj)

        # Người đi xe máy bị che khuất phần xe dưới (chỉ thấy person trong làn đường ROI) -> vẫn giữ làm xe máy
        for p_idx, pers in enumerate(persons):
            if p_idx not in used_persons:
                obj = pers.copy()
                obj["class_id"] = 3
                obj["class_name"] = "motorcycle"
                merged.append(obj)

        return others + merged

    def track(
        self,
        frame: np.ndarray,
        persist: bool = True,
        tracker_config: Optional[str] = None,
        conf: Optional[float] = None,
        classes: Optional[List[int]] = None,
    ) -> Tuple[List[Dict[str, Any]], Any]:
        target_conf = conf if conf is not None else self.conf_threshold
        target_classes = classes if classes is not None else self.target_classes
        cfg = tracker_config or self.tracker_config

        results = self.model.track(
            frame,
            imgsz=self.imgsz,
            half=self.use_half,
            persist=persist,
            tracker=cfg,
            conf=target_conf,
            iou=self.iou_threshold,
            max_det=300,
            classes=target_classes,
            device=self.device,
            verbose=False,
        )
        result = results[0]

        tracked_objects: List[Dict[str, Any]] = []
        if result.boxes is not None and len(result.boxes) > 0:
            for box in result.boxes:
                xyxy = box.xyxy[0].cpu().numpy().tolist()
                score = float(box.conf[0].cpu().numpy())
                cls_id = int(box.cls[0].cpu().numpy())
                cls_name = self.names.get(cls_id, str(cls_id))

                track_id = int(box.id[0].cpu().numpy()) if box.id is not None else -1

                x1, y1, x2, y2 = [round(float(v), 2) for v in xyxy]
                cx = round((x1 + x2) / 2.0, 2)
                cy = round((y1 + y2) / 2.0, 2)

                # Lọc: Chỉ giữ lại các xe thuộc các vùng lưới ROI (nếu bật)
                if self.is_vehicle_in_roi([x1, y1, x2, y2], (cx, cy)):
                    tracked_objects.append({
                        "track_id": track_id,
                        "bbox": [x1, y1, x2, y2],
                        "confidence": round(score, 4),
                        "class_id": cls_id,
                        "class_name": cls_name,
                        "centroid": (cx, cy),
                    })

        tracked_objects = self.postprocess_two_wheelers(tracked_objects)
        return tracked_objects, result


def main():
    """Chạy trực tiếp module vehicle_detect để kiểm thử trực quan trên video."""
    parser = argparse.ArgumentParser(description="Chạy phát hiện phương tiện giao thông (Vehicle Detect)")
    parser.add_argument("--video", type=str, default=None, help="Đường dẫn file video đầu vào")
    parser.add_argument("--model", type=str, default=YOLO_VEHICLE_MODEL, help="Đường dẫn model .pt")
    parser.add_argument("--conf", type=float, default=DEFAULT_VEHICLE_CONF, help="Ngưỡng tự tin phát hiện")
    parser.add_argument("--output", type=str, default=os.path.join(CORE_DIR, "data", "test_vehicle_output.mp4"), help="Đường dẫn video kết quả")
    parser.add_argument("--max-frames", type=int, default=0, help="Số frame chạy tối đa (0 = toàn bộ video)")
    parser.add_argument("--grid", action="store_true", default=True, help="Bật vùng lưới ROI (mặc định: Bật)")
    parser.add_argument("--no-grid", action="store_false", dest="grid", help="Tắt vùng lưới ROI (quét toàn bộ khung hình)")
    parser.add_argument("--draw-roi", action="store_true", help="Mở cửa sổ đồ họa để tự click chuột vẽ 2 hoặc nhiều đoạn đường ROI (nếu video chưa có ROI ID)")
    parser.add_argument("--redraw-roi", action="store_true", help="Bắt buộc mở cửa sổ vẽ lại ROI mới cho video dù đã có ID trong data/draw_roi_id")
    parser.add_argument("--roi-file", type=str, default=ROI_CONFIG_FILE, help="Đường dẫn tệp JSON lưu cấu hình lưới")
    parser.add_argument("--confirm-time", type=float, default=0.8, help="Thời gian quan sát/check trước khi xác nhận xe và cộng bộ đếm (giây)")
    parser.add_argument("--show", action="store_true", help="Hiển thị cửa sổ GUI")
    args = parser.parse_args()

    video_source = args.video
    if not video_source or not os.path.exists(video_source):
        video_source = SAMPLE_VIDEO_HIGHWAY if os.path.exists(SAMPLE_VIDEO_HIGHWAY) else SAMPLE_VIDEO_VEHICLES

    if not os.path.exists(video_source):
        print(f"[LỖI] Không tìm thấy video tại: {video_source}")
        return

    print(f"[START] Đang chạy VehicleDetector trên video: {video_source}")
    stream = VideoStream(video_source)
    width, height = stream.width, stream.height

    roi_zones = []
    if args.grid:
        if args.draw_roi or args.redraw_roi:
            roi_zones = select_roi_interactive(
                video_source=video_source,
                save_path=args.roi_file,
                force_redraw=args.redraw_roi,
            )
        else:
            roi_zones = load_roi_from_file(
                args.roi_file,
                target_size=(width, height),
                video_source=video_source,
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
    from core.detection.tracker import VehicleTracker
    tracker = VehicleTracker(history_length=30, only_roi=args.grid, confirm_time=args.confirm_time)
    visualizer = Visualizer(draw_trajectory=True)
    writer = VideoWriterHelper(output_path=args.output, fps=stream.fps, frame_size=(width, height))

    frame_idx = 0
    t_start = time.time()
    try:
        for idx, frame in stream.iter_frames():
            frame_idx = idx
            t0 = time.time()

            raw_tracked, _ = detector.track(frame, persist=True)
            active_vehicles = tracker.update(raw_tracked, frame_idx=frame_idx, roi_zones=roi_zones, fps=stream.fps)
            fps = 1.0 / max(1e-4, time.time() - t0)

            # 1. Vẽ tất cả các vùng lưới ROI
            if roi_zones:
                for z in roi_zones:
                    grid_step = max(35, int(min(width, height) * 0.05))
                    frame = visualizer.draw_roi_grid(
                        frame=frame,
                        roi_polygon=z["points"],
                        grid_step=grid_step,
                        color=z.get("color", (0, 255, 255)),
                        alpha=0.20,
                        label=f"{z['name'].upper()} [ROI]",
                    )

            # 2. Vẽ quỹ đạo di chuyển (Trajectory)
            frame = visualizer.draw_trajectories(frame, active_vehicles)

            # 3. Vẽ từng phương tiện
            for veh in active_vehicles:
                frame = visualizer.draw_vehicle(frame, veh, show_direction=True)

            # 4. Vẽ Dashboard HUD
            stats = tracker.get_statistics()
            frame = visualizer.draw_dashboard(
                frame,
                fps=fps,
                stats=stats,
                active_count=len(active_vehicles),
            )
            writer.write(frame)

            if args.show:
                cv2.imshow("Vehicle Detection", frame)
                if cv2.waitKey(1) & 0xFF == ord('q'):
                    break

            if frame_idx % 25 == 0:
                print(f"Frame [{frame_idx}/{stream.total_frames}] | FPS: {fps:.1f} | Xe đã xác nhận (1s): {stats['total_unique_vehicles']} (Đang check: {stats['checking_count']})")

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
