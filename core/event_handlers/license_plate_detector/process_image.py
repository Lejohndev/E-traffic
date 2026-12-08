"""
Module nhận diện phương tiện và đọc biển số trên ảnh tĩnh (Single Image License Plate Processor).
Thuộc thư mục: core/event_handlers/license_plate_detector/process_image.py

Cách chạy độc lập:
    python core/event_handlers/license_plate_detector/process_image.py <input_image> <output_csv> <output_image>
"""

import os
import sys

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
CORE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(CURRENT_DIR)))
if CORE_DIR not in sys.path:
    sys.path.insert(0, CORE_DIR)
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from utils.config import YOLO_VEHICLE_MODEL, LICENSE_PLATE_MODEL, VEHICLE_CLASSES

import cv2
import torch
from ultralytics import YOLO
from core.event_handlers.license_plate_detector.util import (
    read_license_plate,
    write_csv,
)


def process_image(
    image_path: str,
    csv_path: str,
    output_image_path: str,
    vehicle_model_path: str = YOLO_VEHICLE_MODEL,
    plate_model_path: str = LICENSE_PLATE_MODEL,
):
    """Phát hiện phương tiện và đọc biển số từ 1 ảnh tĩnh, lưu ra CSV và ảnh đã vẽ."""
    device = 0 if torch.cuda.is_available() else "cpu"
    coco_model = YOLO(vehicle_model_path)
    license_plate_detector = YOLO(plate_model_path)

    img = cv2.imread(image_path)
    if img is None:
        print(f"Error: Could not read image {image_path}")
        return {}

    # 1. Phát hiện phương tiện
    vehicles = [2, 3, 5, 7]

    detections = coco_model(
        img, device=device, conf=0.2, agnostic_nms=True, iou=0.3, classes=vehicles, verbose=False
    )[0]

    vehicle_detections = []
    if detections.boxes is not None:
        for detection in detections.boxes.data.tolist():
            x1, y1, x2, y2, score, class_id = detection
            vehicle_detections.append({
                "bbox": [x1, y1, x2, y2],
                "score": score,
                "type": VEHICLE_CLASSES.get(int(class_id), "unknown"),
            })

    # 2. Phát hiện biển số
    license_plates = license_plate_detector(
        img, device=device, conf=0.2, iou=0.45, verbose=False
    )[0]

    results = {0: {}}  # Frame 0 cho ảnh tĩnh

    if license_plates.boxes is not None:
        for lp_idx, license_plate in enumerate(license_plates.boxes.data.tolist()):
            x1, y1, x2, y2, score, class_id = license_plate

            best_vehicle = None
            lp_bbox = [x1, y1, x2, y2]

            for v in vehicle_detections:
                v_bbox = v["bbox"]
                ix1 = max(lp_bbox[0], v_bbox[0])
                iy1 = max(lp_bbox[1], v_bbox[1])
                ix2 = min(lp_bbox[2], v_bbox[2])
                iy2 = min(lp_bbox[3], v_bbox[3])

                if ix2 > ix1 and iy2 > iy1:
                    if (
                        x1 > (v_bbox[0] - 30)
                        and y1 > (v_bbox[1] - 30)
                        and x2 < (v_bbox[2] + 30)
                        and y2 < (v_bbox[3] + 30)
                    ):
                        best_vehicle = v
                        break

            vehicle_id = lp_idx
            v_bbox = [x1, y1, x2, y2]
            v_type = "unknown"
            if best_vehicle:
                v_bbox = best_vehicle["bbox"]
                v_type = best_vehicle["type"]

            # 3. Cắt ảnh biển số (margin 10px + phóng đại 2x INTER_CUBIC) và đọc OCR
            margin = 10
            h_img, w_img = img.shape[:2]
            crop_x1 = max(0, int(x1) - margin)
            crop_y1 = max(0, int(y1) - margin)
            crop_x2 = min(w_img, int(x2) + margin)
            crop_y2 = min(h_img, int(y2) + margin)

            license_plate_crop = img[crop_y1:crop_y2, crop_x1:crop_x2, :]
            if license_plate_crop.size == 0:
                continue

            license_plate_crop_resized = cv2.resize(
                license_plate_crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC
            )
            lp_text, lp_text_score = read_license_plate(license_plate_crop_resized)

            if lp_text:
                results[0][vehicle_id] = {
                    "car": {"bbox": v_bbox, "vehicle_type": v_type},
                    "license_plate": {
                        "bbox": [x1, y1, x2, y2],
                        "text": lp_text,
                        "bbox_score": score,
                        "text_score": lp_text_score,
                    },
                }

                # Vẽ kết quả lên ảnh
                cv2.rectangle(
                    img,
                    (int(v_bbox[0]), int(v_bbox[1])),
                    (int(v_bbox[2]), int(v_bbox[3])),
                    (0, 255, 0),
                    2,
                )
                cv2.rectangle(
                    img, (int(x1), int(y1)), (int(x2), int(y2)), (0, 0, 255), 2
                )
                cv2.putText(
                    img,
                    f"{lp_text} ({v_type})",
                    (int(x1), max(25, int(y1) - 10)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.9,
                    (255, 255, 255),
                    2,
                )

    write_csv(results, csv_path)
    os.makedirs(os.path.dirname(os.path.abspath(output_image_path)), exist_ok=True)
    cv2.imwrite(output_image_path, img)
    print(f"Results saved to {csv_path} and {output_image_path}")
    return results


if __name__ == "__main__":
    if len(sys.argv) < 4:
        print("Usage: python process_image.py <input_image> <output_csv> <output_image>")
    else:
        process_image(sys.argv[1], sys.argv[2], sys.argv[3])
