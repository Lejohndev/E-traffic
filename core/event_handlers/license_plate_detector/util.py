"""
Module tiện ích xử lý OCR biển số xe (License Plate Utilities).
Thuộc thư mục: core/event_handlers/license_plate_detector/util.py

Chức năng:
- Khởi tạo PaddleOCR trên GPU/CPU (tự động nạp Torch trước Paddle để tránh xung đột CUDA DLL trên Windows).
- Thuật toán 'Đường xích đạo' (Absolute Midline Split) đọc biển số Việt Nam 1 dòng & 2 dòng.
- Chuẩn hóa ký tự thông minh theo quy tắc biển số Việt Nam (Mã tỉnh, Series chữ cái, 4-5 số cuối).
- Ánh xạ biển số vào đúng phương tiện đang theo dõi (get_car) và xuất dữ liệu chuẩn ra CSV (write_csv).
"""

import os
from typing import Any, Dict, List, Optional, Tuple

# Tắt kiểm tra kết nối mạng tới máy chủ model của PaddleX khi khởi tạo
os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
os.environ.setdefault("DISABLE_MODEL_SOURCE_CHECK", "True")

import torch  # Nạp Torch DLLs trước Paddle để tránh xung đột CUDA DLL trên Windows
import paddle
from PIL import Image
from paddleocr import PaddleOCR

if not hasattr(Image, "ANTIALIAS"):
    Image.ANTIALIAS = Image.Resampling.LANCZOS

_default_paddle_device = "gpu:0" if paddle.device.is_compiled_with_cuda() else "cpu"
PADDLE_OCR_DEVICE = os.environ.get("PADDLE_OCR_DEVICE", _default_paddle_device)
if PADDLE_OCR_DEVICE.startswith("gpu") and not paddle.device.is_compiled_with_cuda():
    PADDLE_OCR_DEVICE = "cpu"

_ocr_instance: Optional[PaddleOCR] = None


def get_ocr_engine() -> PaddleOCR:
    """Khởi tạo Singleton cho PaddleOCR chạy trên GPU/CPU."""
    global _ocr_instance
    if _ocr_instance is None:
        print(f"[PaddleOCR] Initializing engine on device: {PADDLE_OCR_DEVICE}")
        try:
            _ocr_instance = PaddleOCR(
                device=PADDLE_OCR_DEVICE,
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=False,
                lang="en",
                enable_mkldnn=False,
                det_db_thresh=0.1,
                det_db_box_thresh=0.3,
                det_db_unclip_ratio=2.0,
            )
        except TypeError:
            _ocr_instance = PaddleOCR(
                use_angle_cls=False,
                lang="en",
                use_gpu=PADDLE_OCR_DEVICE.startswith("gpu"),
                show_log=False,
                enable_mkldnn=False,
                det_db_thresh=0.1,
                det_db_box_thresh=0.3,
                det_db_unclip_ratio=2.0,
            )
    return _ocr_instance


# Từ điển ánh xạ sửa lỗi nhận dạng chữ <-> số cho biển số Việt Nam
dict_char_to_int = {
    "O": "0",
    "D": "0",
    "Q": "0",
    "I": "1",
    "J": "3",
    "A": "4",
    "G": "6",
    "S": "5",
    "B": "8",
    "Z": "2",
    "T": "1",
    "L": "4",
}

dict_int_to_char = {
    "0": "D",
    "O": "D",
    "1": "I",
    "3": "J",
    "4": "A",
    "6": "G",
    "5": "S",
    "8": "B",
    "2": "Z",
}


def write_csv(results: Dict[int, Dict[Any, Dict[str, Any]]], output_path: str) -> None:
    """
    Ghi kết quả nhận diện phương tiện và biển số theo từng frame ra file CSV.
    """
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(
            "{},{},{},{},{},{},{},{}\n".format(
                "frame_nmr",
                "car_id",
                "vehicle_type",
                "car_bbox",
                "license_plate_bbox",
                "license_plate_bbox_score",
                "license_number",
                "license_number_score",
            )
        )

        for frame_nmr in results.keys():
            for car_id in results[frame_nmr].keys():
                entry = results[frame_nmr][car_id]
                if (
                    "car" in entry
                    and "license_plate" in entry
                    and "text" in entry["license_plate"]
                ):
                    car_bbox = entry["car"]["bbox"]
                    lp_bbox = entry["license_plate"]["bbox"]
                    f.write(
                        "{},{},{},{},{},{},{},{}\n".format(
                            frame_nmr,
                            car_id,
                            entry["car"].get("vehicle_type", "unknown"),
                            "[{} {} {} {}]".format(
                                car_bbox[0], car_bbox[1], car_bbox[2], car_bbox[3]
                            ),
                            "[{} {} {} {}]".format(
                                lp_bbox[0], lp_bbox[1], lp_bbox[2], lp_bbox[3]
                            ),
                            entry["license_plate"]["bbox_score"],
                            entry["license_plate"]["text"],
                            entry["license_plate"]["text_score"],
                        )
                    )


def license_complies_format(text: str) -> bool:
    """
    Kiểm tra độ dài cơ bản của biển số Việt Nam.
    Loại bỏ tạm dấu '-' và '.' để đếm chính xác số lượng ký tự thực tế (từ 6-9 ký tự).
    """
    real_chars = "".join(c for c in text if c.isalnum())
    if len(real_chars) < 6 or len(real_chars) > 9:
        return False
    return True


def format_license(text: str) -> str:
    """
    Chuẩn hóa OCR thông minh áp dụng cho MỌI loại biển số Việt Nam
    (Bao gồm: Xe máy, Ô tô, Biển 4 số, Biển 5 số, Biển liên doanh...).
    """
    license_plate_ = ""

    alphanumeric_chars = [c for c in text if c.isalnum()]
    total_chars = len(alphanumeric_chars)

    char_index = 0

    for char in text:
        if not char.isalnum():
            if char in ("-", "."):
                license_plate_ += char
            continue

        # 4 ký tự cuối cùng của biển số Việt Nam LUÔN LUÔN là số
        if char_index >= total_chars - 4:
            license_plate_ += dict_char_to_int.get(char, char)

        # 2 ký tự đầu là Mã tỉnh (số)
        elif char_index == 0 or char_index == 1:
            license_plate_ += dict_char_to_int.get(char, char)

        # Ký tự thứ 3 (index 2) ở biển dân sự luôn là Chữ cái (Series VD: A, B, C...)
        elif char_index == 2:
            license_plate_ += dict_int_to_char.get(char, char)

        # Các ký tự ở giữa (index 3 đến total_chars - 5): giữ nguyên gốc của OCR
        else:
            license_plate_ += char

        char_index += 1

    return license_plate_


def read_license_plate(license_plate_crop) -> Tuple[Optional[str], Optional[float]]:
    """
    Hàm đọc biển số sử dụng kỹ thuật 'Đường xích đạo' (Absolute Midline Split).
    Chia dòng chính xác cho biển số Việt Nam 2 dòng (xe máy, ô tô biển vuông) và 1 dòng (biển dài).
    """
    if license_plate_crop is None or license_plate_crop.size == 0:
        return None, None

    # 1. Lấy chiều cao (H) và chiều rộng (W) của khung ảnh biển số
    H, W = license_plate_crop.shape[:2]
    if H == 0 or W == 0:
        return None, None
    aspect_ratio = W / float(H)

    ocr = get_ocr_engine()
    result = ocr.ocr(license_plate_crop)

    if not result or not result[0]:
        return None, None

    res = result[0]
    detections = []

    # 2. Bóc tách dữ liệu từ PaddleX / PaddleOCR
    if hasattr(res, "rec_texts") or (isinstance(res, dict) and "rec_texts" in res):
        texts = (
            getattr(res, "rec_texts", [])
            if hasattr(res, "rec_texts")
            else res.get("rec_texts", [])
        )
        scores = (
            getattr(res, "rec_scores", [])
            if hasattr(res, "rec_scores")
            else res.get("rec_scores", [])
        )
        polys = (
            getattr(res, "dt_polys", [])
            if hasattr(res, "dt_polys")
            else res.get("dt_polys", [])
        )

        for i in range(len(texts)):
            poly = polys[i] if i < len(polys) else [[0, 0], [0, 0], [0, 0], [0, 0]]
            detections.append((poly, (texts[i], scores[i])))
    elif isinstance(res, list):
        detections = res

    if not detections:
        return None, None

    # 3. Tính toán Tọa độ Tâm (cx, cy)
    parsed_boxes = []
    for det in detections:
        try:
            if not det or len(det) < 2:
                continue
            poly = det[0]
            text, score = det[1]
            if hasattr(poly, "tolist"):
                poly = poly.tolist()

            ys = [pt[1] for pt in poly]
            xs = [pt[0] for pt in poly]
            cy = sum(ys) / len(ys)
            cx = sum(xs) / len(xs)

            parsed_boxes.append({
                "text": str(text).upper(),
                "score": float(score),
                "cx": cx,
                "cy": cy,
            })
        except Exception:
            continue

    if not parsed_boxes:
        return None, None

    # 4. THUẬT TOÁN ĐƯỜNG XÍCH ĐẠO (Midline Split)
    # Tỷ lệ Rộng/Cao < 2.5 là biển 2 dòng (Xe máy hoặc Ô tô biển vuông)
    if aspect_ratio < 2.5:
        row1 = []
        row2 = []
        for box in parsed_boxes:
            if box["cy"] < (H / 2.0):
                row1.append(box)
            else:
                row2.append(box)

        # Sắp xếp các ký tự trong mỗi dòng từ Trái qua Phải
        row1.sort(key=lambda x: x["cx"])
        row2.sort(key=lambda x: x["cx"])

        # Ghép Dòng 1 trước, Dòng 2 sau
        final_sorted_boxes = row1 + row2
    else:
        # Biển dài 1 dòng xếp từ Trái qua Phải
        parsed_boxes.sort(key=lambda x: x["cx"])
        final_sorted_boxes = parsed_boxes

    # 5. Tổng hợp chuỗi ký tự
    full_text = ""
    score_sum = 0.0
    for b in final_sorted_boxes:
        full_text += b["text"]
        score_sum += b["score"]

    total_detections = len(final_sorted_boxes)
    if total_detections == 0:
        return None, None

    avg_score = score_sum / total_detections
    clean_text = full_text.replace(" ", "").replace(".", "")

    print(f"   -> [PaddleOCR Absolute] Read: '{clean_text}' (Score: {avg_score:.2f})")

    # 6. Ép chuẩn Format biển số Việt Nam
    if license_complies_format(clean_text):
        return format_license(clean_text), avg_score

    return None, None


def get_car(license_plate: List[float], vehicle_track_ids) -> Tuple[float, float, float, float, Any]:
    """
    Ánh xạ bounding box của biển số vào đúng phương tiện chứa nó từ danh sách track_ids của ByteTrack.
    Ưu tiên xe có diện tích nhỏ nhất chứa biển số (tránh ô tô ở gần 'cướp' nhầm biển số của xe máy chạy sát bên).
    :param license_plate: [x1, y1, x2, y2, score, class_id]
    :param vehicle_track_ids: Danh sách/Mảng [[xcar1, ycar1, xcar2, ycar2, car_id], ...]
    """
    x1, y1, x2, y2 = license_plate[:4]
    pcx, pcy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    margin = 12

    best_match = None
    best_area = float("inf")

    for j in range(len(vehicle_track_ids)):
        xcar1, ycar1, xcar2, ycar2, car_id = vehicle_track_ids[j][:5]
        if (
            x1 >= (xcar1 - margin)
            and y1 >= (ycar1 - margin)
            and x2 <= (xcar2 + margin)
            and y2 <= (ycar2 + margin)
            and xcar1 <= pcx <= xcar2
            and ycar1 <= pcy <= ycar2
        ):
            area = max(1.0, (xcar2 - xcar1) * (ycar2 - ycar1))
            if area < best_area:
                best_area = area
                best_match = (xcar1, ycar1, xcar2, ycar2, int(car_id))

    if best_match is not None:
        return best_match

    return -1, -1, -1, -1, -1
