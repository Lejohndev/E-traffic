"""
Module trực quan hóa kết quả nhận diện biển số lên video (License Plate Visualizer).
Thuộc thư mục: core/event_handlers/license_plate_detector/visualize.py

Chức năng:
- Đọc dữ liệu đã nội suy từ `add_missing_data.py`.
- Tự động trích xuất ảnh crop biển số rõ nét nhất (có `license_number_score` cao nhất) cho từng `car_id`.
- Vẽ khung phương tiện nét đứt (Dashed Rectangle), khung đỏ quanh biển số,
  và hiển thị Pop-up ảnh biển số phóng to kèm chuỗi ký tự biển số rõ nét phía trên nóc xe.

Cách chạy độc lập:
    python core/event_handlers/license_plate_detector/visualize.py [video_in] [csv_in] [video_out]
"""

import ast
import os
import sys
import cv2
import numpy as np
import pandas as pd

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
CORE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(CURRENT_DIR)))
if CORE_DIR not in sys.path:
    sys.path.insert(0, CORE_DIR)

from utils.config import SAMPLE_VIDEO_LICENSE_PLATE, LICENSE_PLATE_INTERPOLATED_CSV


def draw_dashed_rectangle(img, pt1, pt2, color, thickness=2, dash_length=15):
    """Hàm vẽ khung hình chữ nhật nét đứt (Dashed Rectangle)."""
    x1, y1 = pt1
    x2, y2 = pt2

    # Vẽ viền trên và dưới
    for x in range(x1, x2, dash_length * 2):
        cv2.line(img, (x, y1), (min(x + dash_length, x2), y1), color, thickness)
        cv2.line(img, (x, y2), (min(x + dash_length, x2), y2), color, thickness)

    # Vẽ viền trái và phải
    for y in range(y1, y2, dash_length * 2):
        cv2.line(img, (x1, y), (x1, min(y + dash_length, y2)), color, thickness)
        cv2.line(img, (x2, y), (x2, min(y + dash_length, y2)), color, thickness)

    return img


def _parse_bbox_str(bbox_str: str):
    cleaned = (
        str(bbox_str)
        .replace("[ ", "[")
        .replace("   ", " ")
        .replace("  ", " ")
        .replace(" ", ",")
    )
    return ast.literal_eval(cleaned)


def run_visualization(
    video_in: str = SAMPLE_VIDEO_LICENSE_PLATE,
    csv_in: str = LICENSE_PLATE_INTERPOLATED_CSV,
    video_out: str = os.path.join(CORE_DIR, "data", "test_license_plate_output.mp4"),
    show: bool = False,
) -> str:
    """
    Kết xuất video trực quan hóa biển số từ file CSV đã nội suy.
    """
    if not os.path.exists(csv_in):
        raise FileNotFoundError(f"Không tìm thấy file CSV tại: {csv_in}")
    if not os.path.exists(video_in):
        raise FileNotFoundError(f"Không tìm thấy video tại: {video_in}")

    results = pd.read_csv(csv_in)
    if results.empty:
        print("[LP VISUALIZE] File CSV trống, không có biển số nào để vẽ.")
        return video_out

    results["license_number_score"] = pd.to_numeric(
        results["license_number_score"], errors="coerce"
    ).fillna(0)

    cap = cv2.VideoCapture(video_in)
    output_extension = video_out.lower().split(".")[-1]
    fourcc = cv2.VideoWriter_fourcc(*("VP80" if output_extension == "webm" else "mp4v"))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

    max_output_width = 1280
    if width > max_output_width:
        output_width = max_output_width
        output_height = int(height * (max_output_width / width))
    else:
        output_width = width
        output_height = height

    os.makedirs(os.path.dirname(os.path.abspath(video_out)), exist_ok=True)
    out = cv2.VideoWriter(video_out, fourcc, fps, (output_width, output_height))

    # Chiều cao của ảnh biển số sau khi zoom và nền trắng chứa chữ
    ZOOM_H = 150
    TEXT_BG_H = 70

    # Trích xuất biển số có điểm tự tin cao nhất cho từng xe
    license_plate = {}
    for car_id in np.unique(results["car_id"]):
        car_df = results[results["car_id"] == car_id]
        max_ = np.amax(car_df["license_number_score"])
        best_rows = car_df[car_df["license_number_score"] == max_]
        if best_rows.empty:
            continue

        best_row = best_rows.iloc[0]
        license_plate[car_id] = {
            "license_crop": None,
            "license_plate_number": str(best_row["license_number"]),
        }

        cap.set(cv2.CAP_PROP_POS_FRAMES, int(best_row["frame_nmr"]))
        ret, frame = cap.read()
        if not ret or frame is None:
            continue

        x1, y1, x2, y2 = _parse_bbox_str(best_row["license_plate_bbox"])

        try:
            h_f, w_f = frame.shape[:2]
            iy1, iy2 = max(0, int(y1)), min(h_f, int(y2))
            ix1, ix2 = max(0, int(x1)), min(w_f, int(x2))
            if iy2 > iy1 and ix2 > ix1:
                license_crop = frame[iy1:iy2, ix1:ix2, :]
                crop_w = max(1, int((ix2 - ix1) * ZOOM_H / float(iy2 - iy1)))
                license_crop = cv2.resize(license_crop, (crop_w, ZOOM_H))
                license_plate[car_id]["license_crop"] = license_crop
        except Exception:
            pass

    frame_nmr = -1
    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)

    ret = True
    while ret:
        ret, frame = cap.read()
        frame_nmr += 1

        if ret and frame is not None:
            df_ = results[results["frame_nmr"] == frame_nmr]
            for row_indx in range(len(df_)):
                row_data = df_.iloc[row_indx]

                # 1. Vẽ khung xe (nét đứt màu xanh lá)
                car_x1, car_y1, car_x2, car_y2 = _parse_bbox_str(row_data["car_bbox"])
                draw_dashed_rectangle(
                    frame,
                    (int(car_x1), int(car_y1)),
                    (int(car_x2), int(car_y2)),
                    (0, 255, 0),
                    thickness=2,
                    dash_length=15,
                )

                # 2. Vẽ khung biển số trên xe (viền đỏ)
                x1, y1, x2, y2 = _parse_bbox_str(row_data["license_plate_bbox"])
                cv2.rectangle(
                    frame, (int(x1), int(y1)), (int(x2), int(y2)), (0, 0, 255), 2
                )

                # 3. Vẽ Pop-up biển số phóng to + chữ phía trên xe
                current_car_id = row_data["car_id"]
                if current_car_id in license_plate:
                    license_crop = license_plate[current_car_id]["license_crop"]
                    plate_text = str(license_plate[current_car_id]["license_plate_number"])

                    if license_crop is not None and plate_text and plate_text != "0":
                        try:
                            H, W, _ = license_crop.shape
                            offset_y = 20
                            start_y_crop = int(car_y1) - offset_y - H
                            start_y_text_bg = start_y_crop - TEXT_BG_H

                            if start_y_text_bg < 0:
                                shift = abs(start_y_text_bg) + 10
                                start_y_text_bg += shift
                                start_y_crop += shift

                            start_x = int((car_x2 + car_x1 - W) / 2)
                            h_f, w_f = frame.shape[:2]

                            if (
                                0 <= start_x
                                and start_x + W <= w_f
                                and 0 <= start_y_text_bg
                                and start_y_crop + H <= h_f
                            ):
                                frame[
                                    start_y_crop : start_y_crop + H,
                                    start_x : start_x + W,
                                    :,
                                ] = license_crop
                                frame[
                                    start_y_text_bg : start_y_text_bg + TEXT_BG_H,
                                    start_x : start_x + W,
                                    :,
                                ] = (255, 255, 255)

                                font_scale = 0.8
                                font_thickness = 2
                                (text_width, text_height), _ = cv2.getTextSize(
                                    plate_text,
                                    cv2.FONT_HERSHEY_SIMPLEX,
                                    font_scale,
                                    font_thickness,
                                )

                                text_x = start_x + int((W - text_width) / 2)
                                text_y = start_y_text_bg + int(
                                    (TEXT_BG_H + text_height) / 2
                                )

                                cv2.putText(
                                    frame,
                                    plate_text,
                                    (text_x, text_y),
                                    cv2.FONT_HERSHEY_SIMPLEX,
                                    font_scale,
                                    (0, 0, 0),
                                    font_thickness,
                                )
                        except Exception:
                            pass

            if (output_width, output_height) != (width, height):
                frame = cv2.resize(
                    frame, (output_width, output_height), interpolation=cv2.INTER_AREA
                )

            out.write(frame)

            if show:
                cv2.imshow("License Plate Detection", frame)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break

    out.release()
    cap.release()
    if show:
        cv2.destroyAllWindows()

    print(f"[LP VISUALIZE] Output video saved to: {video_out}")
    return video_out


if __name__ == "__main__":
    vid_in = sys.argv[1] if len(sys.argv) > 1 else SAMPLE_VIDEO_LICENSE_PLATE
    c_in = (
        sys.argv[2]
        if len(sys.argv) > 2
        else LICENSE_PLATE_INTERPOLATED_CSV
    )
    vid_out = (
        sys.argv[3]
        if len(sys.argv) > 3
        else os.path.join(CORE_DIR, "data", "test_license_plate_output.mp4")
    )
    run_visualization(video_in=vid_in, csv_in=c_in, video_out=vid_out)
