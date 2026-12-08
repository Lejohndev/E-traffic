"""
Module trung tâm nhận diện biển số xe (License Plate Detection & OCR Pipeline).
Thuộc thư mục: core/event_handlers/license_plate_detector/ocr_license.py

Đáp ứng đồng thời 2 chế độ hoạt động theo kiến trúc e-Traffic (readme.md & skill/Instructions.md):
1. Chế độ Event-Driven Trigger (`LicensePlateOCR`):
   - Chỉ kích hoạt khi xe mới đi vào vùng ROI.
   - Sử dụng `models/weights/license_plate_detector.pt` kết hợp `PaddleOCR` (thuật toán Đường Xích Đạo
     từ `util.py`, nới margin 10px và resize 2x INTER_CUBIC).
   - Lưu cache theo `track_id` để mỗi phương tiện chỉ cần đọc biển số thành công 1 lần.
2. Chế độ Pipeline Đầy Đủ 3 Giai Đoạn (`run_license_plate_pipeline`):
   - Giai đoạn 1 (`main.py`)             : Phát hiện xe + ByteTrack Tracking + Phát hiện & đọc biển số bằng PaddleOCR -> Xuất CSV thô.
   - Giai đoạn 2 (`add_missing_data.py`) : Nội suy tuyến tính (Linear Interpolation) tọa độ xe và biển số cho các frame bị khuất -> Xuất CSV nội suy.
   - Giai đoạn 3 (`visualize.py`)        : Vẽ khung xe nét đứt, khung biển số đỏ và Pop-up phóng to biển số + chuỗi ký tự lên video đầu ra.
   - Hỗ trợ xử lý ảnh tĩnh qua `--image` (`process_image.py`).

Cách chạy trực tiếp:
    python core/event_handlers/license_plate_detector/ocr_license.py
    python core/event_handlers/license_plate_detector/ocr_license.py --video "đường/dẫn/video.mp4" --show
    python core/event_handlers/license_plate_detector/ocr_license.py --image "đường/dẫn/anh.jpg"
"""

import argparse
import os
import sys
import time
from typing import Any, Dict, Optional, Tuple, Union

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
    LICENSE_PLATE_RAW_CSV,
    LICENSE_PLATE_INTERPOLATED_CSV,
)

import cv2
import numpy as np
import torch
from ultralytics import YOLO
from core.detection.state import OCRStatus, TrackedVehicle
from utils.video_stream import (
    VideoStream,
    VideoWriterHelper,
    resolve_video_source,
    is_live_stream,
)
from core.event_handlers.license_plate_detector.util import (
    get_car,
    read_license_plate,
    format_license,
    license_complies_format,
    write_csv,
)
from core.event_handlers.license_plate_detector.main import (
    run_detection,
    get_vehicle_type,
    TARGET_VEHICLES,
)
from core.event_handlers.license_plate_detector.add_missing_data import run_interpolation
from core.event_handlers.license_plate_detector.visualize import (
    run_visualization,
    draw_dashed_rectangle,
)
from core.event_handlers.license_plate_detector.process_image import process_image


class LicensePlateOCR:
    """
    Bộ xử lý nhận diện biển số theo cơ chế Event-Driven Trigger cho luồng thời gian thực.
    Sử dụng mô hình YOLO `license_plate_detector.pt` và `PaddleOCR` (Midline Split + Format VN).
    """

    def __init__(
        self,
        model_path: Optional[str] = None,
        conf_threshold: float = 0.20,
        device: Optional[str] = None,
    ):
        self.model_path = model_path or LICENSE_PLATE_MODEL
        self.conf_threshold = conf_threshold
        self.device = device or (0 if torch.cuda.is_available() else "cpu")

        # Cache lưu trữ biển số theo track_id: track_id -> {"text": str, "score": float, "bbox": list}
        self.plate_cache: Dict[int, str] = {}
        self.plate_scores: Dict[int, float] = {}

        self.plate_detector = None
        if os.path.exists(self.model_path):
            print(f"[LicensePlateOCR] Loading license plate model: {self.model_path}")
            self.plate_detector = YOLO(self.model_path)
        else:
            print(f"[LicensePlateOCR - WARNING] Model not found: {self.model_path}")

    def process_vehicle(
        self,
        frame: np.ndarray,
        vehicle: Union[TrackedVehicle, Dict[str, Any]],
    ) -> Optional[str]:
        """
        Xử lý đọc biển số cho một xe khi có Event Trigger (xe đi vào vùng ROI).
        Nếu xe đã có biển số đạt chuẩn trong cache, trả về ngay lập tức mà không gọi lại AI.
        """
        track_id = (
            vehicle.track_id if hasattr(vehicle, "track_id") else vehicle["track_id"]
        )

        # 1. Kiểm tra cache: Nếu đã đọc xong thì không gọi lại OCR
        if track_id in self.plate_cache:
            return self.plate_cache[track_id]

        if hasattr(vehicle, "ocr_status") and vehicle.ocr_status == OCRStatus.DONE:
            return vehicle.license_plate

        if self.plate_detector is None:
            return None

        # 2. Cắt vùng ảnh của xe (Vehicle Crop)
        bbox = vehicle.bbox if hasattr(vehicle, "bbox") else vehicle["bbox"]
        h_f, w_f = frame.shape[:2]
        x1, y1, x2, y2 = [int(v) for v in bbox]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w_f, x2), min(h_f, y2)

        veh_crop = frame[y1:y2, x1:x2]
        if veh_crop.size == 0:
            return None

        # 3. Chạy YOLO license_plate_detector.pt trên vùng ảnh phương tiện
        results = self.plate_detector(
            veh_crop, conf=self.conf_threshold, iou=0.45, device=self.device, verbose=False
        )[0]

        if results.boxes is None or len(results.boxes) == 0:
            return None

        # Chọn bounding box biển số có độ tự tin cao nhất
        best_box = None
        max_c = 0.0
        for box in results.boxes:
            c = float(box.conf[0].cpu().numpy())
            if c > max_c:
                max_c = c
                best_box = box.xyxy[0].cpu().numpy().tolist()

        if best_box is None:
            return None

        # 4. Nới rộng biên 10px trên frame gốc và phóng đại 2x bằng INTER_CUBIC
        px1, py1, px2, py2 = [int(v) for v in best_box]
        abs_x1 = max(0, x1 + px1 - 10)
        abs_y1 = max(0, y1 + py1 - 10)
        abs_x2 = min(w_f, x1 + px2 + 10)
        abs_y2 = min(h_f, y1 + py2 + 10)

        plate_crop = frame[abs_y1:abs_y2, abs_x1:abs_x2]
        if plate_crop.size == 0:
            return None

        plate_crop_resized = cv2.resize(
            plate_crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC
        )

        # 5. Đọc và chuẩn hóa biển số bằng thuật toán Đường Xích Đạo (PaddleOCR)
        plate_text, text_score = read_license_plate(plate_crop_resized)

        if plate_text:
            self.plate_cache[track_id] = plate_text
            self.plate_scores[track_id] = float(text_score or 0.0)
            if hasattr(vehicle, "license_plate"):
                vehicle.license_plate = plate_text
                vehicle.plate_confidence = float(text_score or 0.0)
                vehicle.ocr_status = OCRStatus.DONE
            print(
                f"[OCR Trigger] Vehicle #{track_id} -> Plate: {plate_text} "
                f"(Score: {float(text_score or 0.0):.2f})"
            )
            return plate_text

        return None


def stream_license_plate(
    source: Optional[Union[str, int]] = None,
    raw_csv_path: str = LICENSE_PLATE_RAW_CSV,
    vehicle_model_path: str = YOLO_VEHICLE_MODEL,
    plate_model_path: str = LICENSE_PLATE_MODEL,
    tracker_config: str = BYTETRACK_CONFIG,
    conf_vehicle: float = 0.20,
    conf_plate: float = 0.20,
    skip_frames: int = 0,
    max_frames: int = 0,
    threaded: bool = False,
):
    """
    Generator stream nhận diện biển số thời gian thực từ MỌI nguồn đầu vào:
    - File video cục bộ (.mp4, .avi, .mov, ...)
    - Webcam (0, "0", "webcam:0")
    - Camera IP / RTSP (rtsp://...)
    - HTTP / HTTPS / MJPEG / HLS (.m3u8)

    Tự động theo dõi xe bằng ByteTrack, đọc biển số bằng PaddleOCR (chỉ đọc lại nếu chưa có hoặc cải thiện điểm),
    vẽ khung xe + biển số trực tiếp theo thời gian thực và lưu kết quả CSV vào `data/lincense_data/`.

    Yields: Dict {"frame": annotated_frame, "detections": frame_results, "frame_idx": idx, "fps": curr_fps, "stream": stream}
    """
    from utils.config import VEHICLE_CLASSES

    resolved_src = resolve_video_source(source, fallback=SAMPLE_VIDEO_LICENSE_PLATE)
    live_mode = is_live_stream(resolved_src)
    device = 0 if torch.cuda.is_available() else "cpu"

    coco_model = YOLO(vehicle_model_path)
    plate_model = YOLO(plate_model_path)
    stream = VideoStream(resolved_src, reconnect=live_mode, threaded=threaded and live_mode)

    all_results: Dict[int, Dict[Any, Dict[str, Any]]] = {}
    best_plate_by_id: Dict[Any, Dict[str, Any]] = {}  # car_id -> {"text", "score", "rel_bbox"}

    try:
        for idx, frame in stream.iter_frames(skip_frames=skip_frames):
            t0 = time.time()
            frame_nmr = idx - 1
            frame_results: Dict[Any, Dict[str, Any]] = {}
            raw_frame = frame.copy()

            # 1. Phát hiện và theo dõi phương tiện bằng ByteTrack (bật agnostic_nms chống trùng lặp)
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

            tracked_res = coco_model.track(**track_kwargs)[0]
            raw_detections_with_types = []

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
                        raw_detections_with_types.append({
                            "bbox": [x1, y1, x2, y2],
                            "vehicle_type": v_type,
                            "track_id": int(tid),
                        })

            # Lọc bỏ khung xe lồng nhau (ví dụ xe máy bị nhận thành 2 khung chồng lên nhau)
            from core.event_handlers.license_plate_detector.red_light_violation import _deduplicate_nested_vehicles

            detections_with_types = _deduplicate_nested_vehicles(raw_detections_with_types)
            track_ids_list = [
                [d["bbox"][0], d["bbox"][1], d["bbox"][2], d["bbox"][3], d["track_id"]]
                for d in detections_with_types
            ]
            track_ids = np.asarray(track_ids_list) if track_ids_list else np.empty((0, 5))

            # 2. Phát hiện biển số bằng license_plate_detector.pt
            license_plates = plate_model(
                raw_frame, device=device, conf=conf_plate, iou=0.45, verbose=False
            )[0]

            detected_plate_boxes_by_id: Dict[Any, List[float]] = {}
            h_f, w_f = frame.shape[:2]

            if license_plates.boxes is not None and len(license_plates.boxes) > 0:
                for lp in license_plates.boxes.data.tolist():
                    x1, y1, x2, y2, score, _ = lp
                    xcar1, ycar1, xcar2, ycar2, car_id = get_car(lp, track_ids)
                    v_type = get_vehicle_type([xcar1, ycar1, xcar2, ycar2, car_id], detections_with_types)

                    if car_id == -1:
                        xcar1, ycar1, xcar2, ycar2 = x1, y1, x2, y2
                        car_id = f"unknown_{frame_nmr}_{int(x1)}"
                        v_type = "unknown"

                    vw = max(1.0, float(xcar2 - xcar1))
                    vh = max(1.0, float(ycar2 - ycar1))
                    rel_bbox = (
                        max(0.0, min(1.0, (x1 - xcar1) / vw)),
                        max(0.0, min(1.0, (y1 - ycar1) / vh)),
                        max(0.0, min(1.0, (x2 - xcar1) / vw)),
                        max(0.0, min(1.0, (y2 - ycar1) / vh)),
                    )
                    detected_plate_boxes_by_id[car_id] = [x1, y1, x2, y2]

                    cached = best_plate_by_id.get(car_id)
                    if cached and cached.get("score", 0.0) >= 0.85:
                        cached["rel_bbox"] = rel_bbox
                        lp_text, lp_score = cached["text"], cached["score"]
                    else:
                        margin = 10
                        cx1, cy1 = max(0, int(x1) - margin), max(0, int(y1) - margin)
                        cx2, cy2 = min(w_f, int(x2) + margin), min(h_f, int(y2) + margin)
                        lp_crop = raw_frame[cy1:cy2, cx1:cx2, :]
                        lp_text, lp_score = None, None
                        if lp_crop.size > 0:
                            lp_resized = cv2.resize(lp_crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
                            lp_text, lp_score = read_license_plate(lp_resized)

                        if lp_text is not None:
                            if cached is None or (lp_score or 0.0) > cached.get("score", 0.0):
                                best_plate_by_id[car_id] = {
                                    "text": lp_text,
                                    "score": float(lp_score or 0.0),
                                    "rel_bbox": rel_bbox,
                                }
                            else:
                                cached["rel_bbox"] = rel_bbox
                        elif cached is not None:
                            cached["rel_bbox"] = rel_bbox
                            lp_text, lp_score = cached["text"], cached["score"]

                    if lp_text:
                        frame_results[car_id] = {
                            "car": {"bbox": [xcar1, ycar1, xcar2, ycar2], "vehicle_type": v_type},
                            "license_plate": {
                                "bbox": [x1, y1, x2, y2],
                                "text": lp_text,
                                "bbox_score": score,
                                "text_score": float(lp_score or 0.0),
                            },
                        }

            # 3. Vẽ đồng bộ toàn bộ xe đang theo dõi + khung biển số bám sát theo tọa độ HIỆN TẠI (không bị drop/rớt khung)
            for det_v in detections_with_types:
                vx1, vy1, vx2, vy2 = det_v["bbox"]
                tid = det_v["track_id"]
                v_type = det_v["vehicle_type"]
                cached = best_plate_by_id.get(tid)

                # Tọa độ khung biển số hiện tại (ưu tiên detection frame hiện tại, nếu không thì chiếu rel_bbox)
                cur_pb = detected_plate_boxes_by_id.get(tid)
                if cur_pb is None and cached is not None and cached.get("rel_bbox") is not None:
                    rb = cached["rel_bbox"]
                    vw, vh = max(1.0, vx2 - vx1), max(1.0, vy2 - vy1)
                    cur_pb = [vx1 + rb[0] * vw, vy1 + rb[1] * vh, vx1 + rb[2] * vw, vy1 + rb[3] * vh]

                # Vẽ khung xe gọn nét + 4 góc nhấn
                ix1, iy1, ix2, iy2 = int(vx1), int(vy1), int(vx2), int(vy2)
                c_len = max(12, min(26, int(min(ix2 - ix1, iy2 - iy1) * 0.22)))
                cv2.rectangle(frame, (ix1, iy1), (ix2, iy2), (0, 220, 0), 1, cv2.LINE_AA)
                for (px, py, dx, dy) in (
                    (ix1, iy1, c_len, c_len),
                    (ix2, iy1, -c_len, c_len),
                    (ix1, iy2, c_len, -c_len),
                    (ix2, iy2, -c_len, -c_len),
                ):
                    cv2.line(frame, (px, py), (px + dx, py), (0, 220, 0), 3, cv2.LINE_AA)
                    cv2.line(frame, (px, py), (px, py + dy), (0, 220, 0), 3, cv2.LINE_AA)

                # Nhãn loại xe + thẻ biển số trắng viền đậm (đã ẩn khung vẽ quanh biển số)
                f_scale = 0.55 if w_f >= 1920 else 0.45
                (sw, sh), _ = cv2.getTextSize(v_type.upper(), cv2.FONT_HERSHEY_SIMPLEX, f_scale, 1)
                sy2 = max(sh + 8, iy1 - 4)
                sy1 = sy2 - sh - 8
                cv2.rectangle(frame, (ix1, sy1), (ix1 + sw + 10, sy2), (0, 220, 0), -1)
                cv2.putText(frame, v_type.upper(), (ix1 + 5, sy2 - 4), cv2.FONT_HERSHEY_SIMPLEX, f_scale, (255, 255, 255), 1, cv2.LINE_AA)

                if cached and cached.get("text"):
                    ptxt = cached["text"]
                    p_scale = 0.70 if w_f >= 1920 else 0.55
                    (tw, th), _ = cv2.getTextSize(ptxt, cv2.FONT_HERSHEY_SIMPLEX, p_scale, 2)
                    py2 = max(th + 10, sy1 - 3)
                    py1 = py2 - th - 10
                    cv2.rectangle(frame, (ix1, py1), (ix1 + tw + 12, py2), (255, 255, 255), -1)
                    cv2.rectangle(frame, (ix1, py1), (ix1 + tw + 12, py2), (0, 220, 0), 2)
                    cv2.putText(frame, ptxt, (ix1 + 6, py2 - 4), cv2.FONT_HERSHEY_SIMPLEX, p_scale, (15, 15, 15), 2, cv2.LINE_AA)

            if frame_results:
                all_results[frame_nmr] = frame_results

            curr_fps = 1.0 / max(1e-4, time.time() - t0)
            yield {
                "frame": frame,
                "detections": frame_results,
                "frame_idx": idx,
                "fps": curr_fps,
                "stream": stream,
            }

            if 0 < max_frames <= idx:
                break
    finally:
        stream.release()
        if raw_csv_path and all_results:
            write_csv(all_results, raw_csv_path)
            print(f"[LP STREAM] Saved live CSV results to: {raw_csv_path}")


def run_license_plate_pipeline(
    video_path: str = SAMPLE_VIDEO_LICENSE_PLATE,
    output_video_path: str = os.path.join(CORE_DIR, "data", "test_license_plate_output.mp4"),
    raw_csv_path: str = LICENSE_PLATE_RAW_CSV,
    interpolated_csv_path: str = LICENSE_PLATE_INTERPOLATED_CSV,
    vehicle_model_path: str = YOLO_VEHICLE_MODEL,
    plate_model_path: str = LICENSE_PLATE_MODEL,
    tracker_config: str = BYTETRACK_CONFIG,
    conf_vehicle: float = 0.20,
    conf_plate: float = 0.20,
    max_frames: int = 0,
    show: bool = False,
) -> Dict[str, Any]:
    """
    Thực thi trọn gói 3 bước nhận diện biển số xe:
    1. main.py             : Phát hiện xe (ByteTrack) + Phát hiện biển số + PaddleOCR -> Raw CSV
    2. add_missing_data.py : Nội suy tuyến tính tọa độ các frame bị khuất -> Interpolated CSV
    3. visualize.py        : Render Pop-up biển số phóng to & khung xe nét đứt ra Video
    """
    t0 = time.time()
    print("=" * 72)
    print("   PIPELINE NHẬN DIỆN & TRỰC QUAN HÓA BIỂN SỐ XE (BYTETRACK + PADDLEOCR)")
    print("=" * 72)

    # Bước 1: Phát hiện phương tiện (ByteTrack) & đọc biển số (PaddleOCR)
    print("\n>>> [BƯỚC 1/3] Phát hiện phương tiện (ByteTrack) & Đọc biển số (PaddleOCR)...")
    run_detection(
        video_path=video_path,
        csv_path=raw_csv_path,
        vehicle_model_path=vehicle_model_path,
        plate_model_path=plate_model_path,
        tracker_config=tracker_config,
        conf_vehicle=conf_vehicle,
        conf_plate=conf_plate,
        max_frames=max_frames,
    )

    # Bước 2: Nội suy dữ liệu cho các frame bị thiếu
    print("\n>>> [BƯỚC 2/3] Nội suy tuyến tính tọa độ các frame bị khuất (add_missing_data)...")
    interpolated_rows = run_interpolation(
        input_csv=raw_csv_path,
        output_csv=interpolated_csv_path,
    )

    # Bước 3: Trực quan hóa kết quả lên video đầu ra
    print("\n>>> [BƯỚC 3/3] Kết xuất video trực quan hóa biển số (visualize)...")
    run_visualization(
        video_in=video_path,
        csv_in=interpolated_csv_path,
        video_out=output_video_path,
        show=show,
    )

    elapsed = time.time() - t0
    print("=" * 72)
    print(f"[HOÀN TẤT] Pipeline hoàn thành trong {elapsed:.2f}s.")
    print(f"  + File CSV thô        : {raw_csv_path}")
    print(f"  + File CSV đã nội suy : {interpolated_csv_path} ({len(interpolated_rows)} bản ghi)")
    print(f"  + Video kết quả       : {output_video_path}")
    print("=" * 72)

    return {
        "raw_csv": raw_csv_path,
        "interpolated_csv": interpolated_csv_path,
        "output_video": output_video_path,
        "interpolated_records": len(interpolated_rows),
        "elapsed_seconds": round(elapsed, 2),
    }


def main():
    parser = argparse.ArgumentParser(
        description="Module nhận diện biển số xe đa nguồn (File, Webcam, RTSP, HTTP/HLS)"
    )
    parser.add_argument(
        "--source",
        "--video",
        dest="source",
        type=str,
        default=None,
        help="Nguồn đầu vào: file video, webcam (0 / webcam:0), RTSP (rtsp://...), HTTP/HLS (http://...)",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Chạy chế độ stream thời gian thực (tự động bật nếu nguồn là Webcam/RTSP/HTTP)",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="Không ghi file video đầu ra (hữu ích cho camera live)",
    )
    parser.add_argument(
        "--skip-frames",
        type=int,
        default=0,
        help="Số frame bỏ qua giữa mỗi lần xử lý",
    )
    parser.add_argument(
        "--image",
        type=str,
        default=None,
        help="Đường dẫn ảnh tĩnh đầu vào (nếu muốn nhận diện trên 1 ảnh)",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=os.path.join(CORE_DIR, "data", "test_license_plate_output.mp4"),
        help="Đường dẫn lưu video hoặc ảnh kết quả",
    )
    parser.add_argument(
        "--raw-csv",
        type=str,
        default=LICENSE_PLATE_RAW_CSV,
        help="Đường dẫn lưu file CSV thô",
    )
    parser.add_argument(
        "--csv",
        type=str,
        default=LICENSE_PLATE_INTERPOLATED_CSV,
        help="Đường dẫn lưu file CSV sau khi nội suy",
    )
    parser.add_argument(
        "--vehicle-model",
        type=str,
        default=YOLO_VEHICLE_MODEL,
        help="Đường dẫn model YOLO nhận diện xe (.pt)",
    )
    parser.add_argument(
        "--plate-model",
        type=str,
        default=LICENSE_PLATE_MODEL,
        help="Đường dẫn model YOLO nhận diện biển số (.pt)",
    )
    parser.add_argument(
        "--conf",
        type=float,
        default=0.20,
        help="Ngưỡng tự tin phát hiện biển số (mặc định: 0.20)",
    )
    parser.add_argument(
        "--max-frames",
        type=int,
        default=0,
        help="Giới hạn số frame xử lý (0 = toàn bộ video / chạy liên tục)",
    )
    parser.add_argument(
        "--show",
        action="store_true",
        help="Hiển thị cửa sổ trực quan OpenCV",
    )
    args = parser.parse_args()

    if args.image:
        out_img = (
            args.output
            if args.output.lower().endswith((".jpg", ".jpeg", ".png", ".bmp"))
            else os.path.join(CORE_DIR, "data", "test_license_plate_image.jpg")
        )
        process_image(
            image_path=args.image,
            csv_path=args.raw_csv,
            output_image_path=out_img,
            vehicle_model_path=args.vehicle_model,
            plate_model_path=args.plate_model,
        )
        return

    resolved_src = resolve_video_source(args.source, fallback=SAMPLE_VIDEO_LICENSE_PLATE)
    if args.live or is_live_stream(resolved_src):
        print(f"[LP STREAM] Starting real-time license plate stream on: {resolved_src}")
        writer = None
        try:
            for item in stream_license_plate(
                source=resolved_src,
                raw_csv_path=args.raw_csv,
                vehicle_model_path=args.vehicle_model,
                plate_model_path=args.plate_model,
                conf_vehicle=args.conf,
                conf_plate=args.conf,
                skip_frames=args.skip_frames,
                max_frames=args.max_frames,
            ):
                frame = item["frame"]
                stream = item["stream"]
                if writer is None and not args.no_save and args.output:
                    writer = VideoWriterHelper(
                        output_path=args.output,
                        fps=stream.fps,
                        frame_size=(stream.width, stream.height),
                    )
                if writer is not None:
                    writer.write(frame)
                if args.show:
                    cv2.imshow("License Plate Stream", frame)
                    if cv2.waitKey(1) & 0xFF == ord("q"):
                        break
        finally:
            if writer is not None:
                writer.release()
            if args.show:
                cv2.destroyAllWindows()
    else:
        run_license_plate_pipeline(
            video_path=str(resolved_src),
            output_video_path=args.output,
            raw_csv_path=args.raw_csv,
            interpolated_csv_path=args.csv,
            vehicle_model_path=args.vehicle_model,
            plate_model_path=args.plate_model,
            conf_vehicle=args.conf,
            conf_plate=args.conf,
            max_frames=args.max_frames,
            show=args.show,
        )


if __name__ == "__main__":
    main()
