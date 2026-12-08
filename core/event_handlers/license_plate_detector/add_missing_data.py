"""
Module nội suy tọa độ Bounding Box cho các frame bị thiếu (Interpolate Missing Data).
Thuộc thư mục: core/event_handlers/license_plate_detector/add_missing_data.py

Chức năng:
- Đọc file CSV thô từ `main.py`.
- Sử dụng nội suy tuyến tính (`scipy.interpolate.interp1d`) để lấp đầy các khoảng trống (frames gap)
  của từng phương tiện (`car_id`), giúp khung xe và biển số hiển thị mượt mà liên tục trên video.

Cách chạy độc lập:
    python core/event_handlers/license_plate_detector/add_missing_data.py [input_csv] [output_csv]
"""

import os
import sys
import csv
from typing import Any, Dict, List
import numpy as np
from scipy.interpolate import interp1d

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
CORE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(CURRENT_DIR)))
if CORE_DIR not in sys.path:
    sys.path.insert(0, CORE_DIR)

from utils.config import LICENSE_PLATE_RAW_CSV, LICENSE_PLATE_INTERPOLATED_CSV

CSV_HEADER = [
    "frame_nmr",
    "car_id",
    "vehicle_type",
    "car_bbox",
    "license_plate_bbox",
    "license_plate_bbox_score",
    "license_number",
    "license_number_score",
]


def safe_car_id(c_id: Any) -> str:
    """Ép kiểu an toàn: Nếu là số thì chuyển thành số nguyên (bỏ số .0), nếu là chữ thì giữ nguyên."""
    try:
        return str(int(float(c_id)))
    except ValueError:
        return str(c_id)


def interpolate_bounding_boxes(data: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """
    Nội suy tuyến tính tọa độ car_bbox và license_plate_bbox giữa các frame cho từng car_id.
    """
    if not data:
        return []

    frame_numbers = np.array([int(row["frame_nmr"]) for row in data])
    car_ids = np.array([safe_car_id(row["car_id"]) for row in data])
    car_bboxes = np.array([list(map(float, row["car_bbox"][1:-1].split())) for row in data])
    license_plate_bboxes = np.array(
        [list(map(float, row["license_plate_bbox"][1:-1].split())) for row in data]
    )

    interpolated_data: List[Dict[str, str]] = []
    unique_car_ids = np.unique(car_ids)

    for car_id in unique_car_ids:
        frame_numbers_ = [
            p["frame_nmr"] for p in data if safe_car_id(p["car_id"]) == str(car_id)
        ]
        vehicle_types = [
            p.get("vehicle_type", "unknown")
            for p in data
            if safe_car_id(p["car_id"]) == str(car_id) and p.get("vehicle_type")
        ]
        vehicle_type = (
            max(set(vehicle_types), key=vehicle_types.count)
            if vehicle_types
            else "unknown"
        )

        # Lọc dữ liệu cho car_id hiện tại và sắp xếp theo thứ tự tăng dần của frame
        car_mask = car_ids == car_id
        sorted_indices = np.argsort(frame_numbers[car_mask])
        car_frame_numbers = frame_numbers[car_mask][sorted_indices]
        car_bboxes_filtered = car_bboxes[car_mask][sorted_indices]
        lp_bboxes_filtered = license_plate_bboxes[car_mask][sorted_indices]

        car_bboxes_interpolated = []
        license_plate_bboxes_interpolated = []

        first_frame_number = car_frame_numbers[0]

        for i in range(len(car_bboxes_filtered)):
            frame_number = car_frame_numbers[i]
            car_bbox = car_bboxes_filtered[i]
            license_plate_bbox = lp_bboxes_filtered[i]

            if i > 0:
                prev_frame_number = car_frame_numbers[i - 1]
                prev_car_bbox = car_bboxes_interpolated[-1]
                prev_license_plate_bbox = license_plate_bboxes_interpolated[-1]

                if frame_number - prev_frame_number > 1:
                    # Nội suy các frame bị khuyết
                    frames_gap = frame_number - prev_frame_number
                    x = np.array([prev_frame_number, frame_number])
                    x_new = np.linspace(
                        prev_frame_number, frame_number, num=frames_gap, endpoint=False
                    )
                    interp_func = interp1d(
                        x, np.vstack((prev_car_bbox, car_bbox)), axis=0, kind="linear"
                    )
                    interpolated_car_bboxes = interp_func(x_new)

                    interp_func_lp = interp1d(
                        x,
                        np.vstack((prev_license_plate_bbox, license_plate_bbox)),
                        axis=0,
                        kind="linear",
                    )
                    interpolated_license_plate_bboxes = interp_func_lp(x_new)

                    car_bboxes_interpolated.extend(interpolated_car_bboxes[1:])
                    license_plate_bboxes_interpolated.extend(
                        interpolated_license_plate_bboxes[1:]
                    )
                elif frame_number == prev_frame_number:
                    # Nếu cùng 1 frame có 2 bản ghi trùng car_id, bỏ qua bước lặp
                    continue

            car_bboxes_interpolated.append(car_bbox)
            license_plate_bboxes_interpolated.append(license_plate_bbox)

        for i in range(len(car_bboxes_interpolated)):
            frame_number = first_frame_number + i
            row: Dict[str, str] = {}
            row["frame_nmr"] = str(frame_number)
            row["car_id"] = str(car_id)
            row["vehicle_type"] = vehicle_type
            row["car_bbox"] = "[{}]".format(
                " ".join(map(str, car_bboxes_interpolated[i]))
            )
            row["license_plate_bbox"] = "[{}]".format(
                " ".join(map(str, license_plate_bboxes_interpolated[i]))
            )

            if str(frame_number) not in frame_numbers_:
                # Dòng nội suy: gán điểm số bằng '0'
                row["license_plate_bbox_score"] = "0"
                row["license_number"] = "0"
                row["license_number_score"] = "0"
            else:
                # Dòng gốc: giữ nguyên kết quả OCR từ dữ liệu đầu vào
                original_row = [
                    p
                    for p in data
                    if int(p["frame_nmr"]) == frame_number
                    and safe_car_id(p["car_id"]) == str(car_id)
                ][0]
                row["license_plate_bbox_score"] = original_row.get(
                    "license_plate_bbox_score", "0"
                )
                row["license_number"] = original_row.get("license_number", "0")
                row["license_number_score"] = original_row.get(
                    "license_number_score", "0"
                )

            interpolated_data.append(row)

    return interpolated_data


def run_interpolation(input_csv: str, output_csv: str) -> List[Dict[str, str]]:
    """Đọc file CSV thô, chạy nội suy bounding box và lưu ra file CSV mới."""
    if not os.path.exists(input_csv):
        raise FileNotFoundError(f"Không tìm thấy file CSV đầu vào: {input_csv}")

    with open(input_csv, "r", newline="", encoding="utf-8") as file:
        reader = csv.DictReader(file)
        data = list(reader)

    interpolated_data = interpolate_bounding_boxes(data)

    os.makedirs(os.path.dirname(os.path.abspath(output_csv)), exist_ok=True)
    with open(output_csv, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=CSV_HEADER)
        writer.writeheader()
        writer.writerows(interpolated_data)

    print(f"[LP INTERPOLATE] Interpolated CSV saved to {output_csv} ({len(interpolated_data)} rows)")
    return interpolated_data


if __name__ == "__main__":
    in_csv = sys.argv[1] if len(sys.argv) > 1 else LICENSE_PLATE_RAW_CSV
    out_csv = sys.argv[2] if len(sys.argv) > 2 else LICENSE_PLATE_INTERPOLATED_CSV
    run_interpolation(in_csv, out_csv)
