"""
Pipeline chính phát hiện phương tiện, theo dõi bằng ByteTrack và đọc biển số (Main Detection & OCR).
Thuộc thư mục: core/event_handlers/license_plate_detector/main.py

Cải tiến so với bản gốc:
- Sử dụng thuật toán theo dõi ByteTrack (models/tracker/bytetrack.yaml) thay thế hoàn toàn cho SORT.
- Sử dụng mô hình chuẩn của hệ thống Core:
  + Nhận diện xe: models/weights/yolo_vehicle.pt
  + Nhận diện biển số: models/weights/license_plate_detector.pt
  + Đọc ký tự OCR: PaddleOCR kết hợp thuật toán Đường Xích Đạo (Midline Split).
- Xuất dữ liệu thô ra file CSV để phục vụ nội suy (add_missing_data.py) và hiển thị (visualize.py).

Cách chạy độc lập:
    python core/event_handlers/license_plate_detector/main.py [video_path] [csv_path]
"""

import os
import sys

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
    SAMPLE_VIDEO_LICENSE_PLATE,
    VEHICLE_CLASSES,
    LICENSE_PLATE_RAW_CSV,
)

import cv2
import numpy as np
import torch
from ultralytics import YOLO
from utils.video_stream import VideoStream, resolve_video_source, is_live_stream
from core.event_handlers.license_plate_detector.util import (
    get_car,
    read_license_plate,
    write_csv,
)

TARGET_VEHICLES = [2, 3, 5, 7]


def calculate_iou(box_a, box_b) -> float:
    x_left = max(box_a[0], box_b[0])
    y_top = max(box_a[1], box_b[1])
    x_right = min(box_a[2], box_b[2])
    y_bottom = min(box_a[3], box_b[3])

    if x_right <= x_left or y_bottom <= y_top:
        return 0.0

    intersection = (x_right - x_left) * (y_bottom - y_top)
    area_a = (box_a[2] - box_a[0]) * (box_a[3] - box_a[1])
    area_b = (box_b[2] - box_b[0]) * (box_b[3] - box_b[1])
    return intersection / float(max(1e-6, area_a + area_b - intersection))


def get_vehicle_type(track, detections_with_types) -> str:
    if len(track) == 0:
        return "unknown"

    track_box = track[:4]
    best_type = "unknown"
    best_iou = 0.0
    for detection in detections_with_types:
        iou = calculate_iou(track_box, detection["bbox"])
        if iou > best_iou:
            best_iou = iou
            best_type = detection["vehicle_type"]

    return best_type if best_iou > 0.1 else "unknown"


def run_detection(
    video_path=SAMPLE_VIDEO_LICENSE_PLATE,
    csv_path: str = LICENSE_PLATE_RAW_CSV,
    vehicle_model_path: str = YOLO_VEHICLE_MODEL,
    plate_model_path: str = LICENSE_PLATE_MODEL,
    tracker_config: str = BYTETRACK_CONFIG,
    conf_vehicle: float = 0.20,
    conf_plate: float = 0.20,
    max_frames: int = 0,
    skip_frames: int = 0,
):
    """
    Chạy nhận diện xe, theo dõi bằng ByteTrack và đọc biển số bằng PaddleOCR từ mọi nguồn
    (File video, Webcam, RTSP, HTTP/HLS).
    """
    resolved_src = resolve_video_source(video_path, fallback=SAMPLE_VIDEO_LICENSE_PLATE)
    live_mode = is_live_stream(resolved_src)
    device = 0 if torch.cuda.is_available() else "cpu"
    print("=" * 70)
    print(f"[LP MAIN] Nguồn đầu vào     : {resolved_src} (Live={live_mode})")
    print(f"[LP MAIN] Vehicle Model     : {vehicle_model_path}")
    print(f"[LP MAIN] Plate Model       : {plate_model_path}")
    print(f"[LP MAIN] Tracker           : ByteTrack ({tracker_config})")
    print(f"[LP MAIN] Output Raw CSV    : {csv_path}")
    print("=" * 70)

    coco_model = YOLO(vehicle_model_path)
    license_plate_detector = YOLO(plate_model_path)

    stream = VideoStream(resolved_src, reconnect=live_mode)

    results = {}
    try:
        for idx, frame in stream.iter_frames(skip_frames=skip_frames):
            frame_nmr = idx - 1
            if 0 < max_frames <= frame_nmr:
                break

            results[frame_nmr] = {}

            # 1 & 2. Phát hiện và theo dõi phương tiện bằng ByteTrack
            track_kwargs = {
                "source": frame,
                "device": device,
                "conf": conf_vehicle,
                "iou": 0.45,
                "classes": TARGET_VEHICLES,
                "persist": True,
                "verbose": False,
            }
            if tracker_config and os.path.exists(tracker_config):
                track_kwargs["tracker"] = tracker_config

            tracked_res = coco_model.track(**track_kwargs)[0]

            track_ids_list = []
            detections_with_types = []

            if tracked_res.boxes is not None and len(tracked_res.boxes) > 0:
                boxes_xyxy = tracked_res.boxes.xyxy.cpu().numpy()
                clss = tracked_res.boxes.cls.cpu().numpy().astype(int)
                ids = (
                    tracked_res.boxes.id.cpu().numpy().astype(int)
                    if tracked_res.boxes.id is not None
                    else np.arange(len(boxes_xyxy))
                )

                for xyxy, cls_id, tid in zip(boxes_xyxy, clss, ids):
                    if int(cls_id) in TARGET_VEHICLES:
                        x1, y1, x2, y2 = [float(v) for v in xyxy]
                        v_type = VEHICLE_CLASSES.get(int(cls_id), "unknown")
                        track_ids_list.append([x1, y1, x2, y2, int(tid)])
                        detections_with_types.append({
                            "bbox": [x1, y1, x2, y2],
                            "vehicle_type": v_type,
                            "track_id": int(tid),
                        })

            track_ids = np.asarray(track_ids_list) if track_ids_list else np.empty((0, 5))

            # 3. Phát hiện biển số xe bằng license_plate_detector.pt
            license_plates = license_plate_detector(
                frame, device=device, conf=conf_plate, iou=0.45, verbose=False
            )[0]

            if license_plates.boxes is None or len(license_plates.boxes) == 0:
                continue

            for license_plate in license_plates.boxes.data.tolist():
                x1, y1, x2, y2, score, class_id = license_plate

                # 4. Gắn biển số vào phương tiện tương ứng đã được ByteTrack gán ID
                xcar1, ycar1, xcar2, ycar2, car_id = get_car(license_plate, track_ids)
                vehicle_type = get_vehicle_type(
                    [xcar1, ycar1, xcar2, ycar2, car_id], detections_with_types
                )

                if car_id == -1:
                    xcar1, ycar1, xcar2, ycar2 = x1, y1, x2, y2
                    car_id = f"unknown_{frame_nmr}_{int(x1)}"
                    vehicle_type = "unknown"

                # 5. Cắt ảnh biển số (nới rộng margin 10px mỗi bên để không mất chữ sát mép)
                h_frame, w_frame = frame.shape[:2]
                margin = 10
                crop_x1 = max(0, int(x1) - margin)
                crop_y1 = max(0, int(y1) - margin)
                crop_x2 = min(w_frame, int(x2) + margin)
                crop_y2 = min(h_frame, int(y2) + margin)

                license_plate_crop = frame[crop_y1:crop_y2, crop_x1:crop_x2, :]
                if license_plate_crop.size == 0:
                    continue

                # Phóng đại 2x bằng INTER_CUBIC giúp PaddleOCR đọc rõ nét hơn
                license_plate_crop_resized = cv2.resize(
                    license_plate_crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC
                )
                license_plate_text, license_plate_text_score = read_license_plate(
                    license_plate_crop_resized
                )

                if license_plate_text is not None:
                    print(
                        f"[OK] Frame {frame_nmr} | Vehicle ID {car_id} ({vehicle_type}) | "
                        f"Plate: {license_plate_text} (Score: {license_plate_text_score:.2f})"
                    )
                    results[frame_nmr][car_id] = {
                        "car": {
                            "bbox": [xcar1, ycar1, xcar2, ycar2],
                            "vehicle_type": vehicle_type,
                        },
                        "license_plate": {
                            "bbox": [x1, y1, x2, y2],
                            "text": license_plate_text,
                            "bbox_score": score,
                            "text_score": license_plate_text_score,
                        },
                    }
                else:
                    print(
                        f"[NO OCR] Frame {frame_nmr} | Vehicle ID {car_id} | Cannot read plate clearly."
                    )
    finally:
        stream.release()

    # Ghi kết quả ra CSV
    write_csv(results, csv_path)
    print(f"[LP MAIN] Data saved to {csv_path}")
    return results


if __name__ == "__main__":
    vid_arg = sys.argv[1] if len(sys.argv) > 1 else SAMPLE_VIDEO_LICENSE_PLATE
    csv_arg = (
        sys.argv[2]
        if len(sys.argv) > 2
        else LICENSE_PLATE_RAW_CSV
    )
    run_detection(video_path=vid_arg, csv_path=csv_arg)
