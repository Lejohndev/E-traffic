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
import re
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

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
    Tự động chuẩn hóa dấu phân cách (·, _, —) thành '-' sau mã tỉnh 2 số.
    """
    alphanumeric_chars = [c for c in text.upper() if c.isascii() and c.isalnum()]
    total_chars = len(alphanumeric_chars)
    if total_chars < 6:
        return "".join(alphanumeric_chars)

    normalized: List[str] = []
    for idx, char in enumerate(alphanumeric_chars):
        # 4 ký tự cuối cùng của biển số Việt Nam LUÔN LUÔN là số
        if idx >= total_chars - 4:
            normalized.append(dict_char_to_int.get(char, char))
        # 2 ký tự đầu là Mã tỉnh (số)
        elif idx in (0, 1):
            normalized.append(dict_char_to_int.get(char, char))
        # Ký tự thứ 3 (index 2) ở biển dân sự luôn là Chữ cái (Series VD: A, B, C, G, H...)
        elif idx == 2:
            normalized.append(dict_int_to_char.get(char, char))
        # Ký tự thứ 4 (index 3): giữ nguyên (xe máy có thể là số như G1/H1 hoặc chữ như AA)
        elif idx == 3:
            normalized.append(char)
        # Ký tự thứ 5 trở đi (VD chữ số đầu của biển 5 số 07682): luôn là số
        else:
            normalized.append(dict_char_to_int.get(char, char))

    joined = "".join(normalized)
    raw_stripped = text.strip().upper()
    has_dot = "." in raw_stripped
    has_moto_dash = bool(re.match(r"^\d{2}-", raw_stripped))

    # Định dạng chuẩn biển số Việt Nam kèm dấu chấm '.' cho biển 5 số (không dấu cách):
    # - Xe máy 5 số (9 ký tự): 75G107682 -> 75-G1076.82
    if re.match(r"^\d{2}[A-Z][0-9A-Z]\d{5}$", joined):
        return f"{joined[:2]}-{joined[2:7]}.{joined[7:]}"
    # - Phân biệt 8 ký tự: Ô tô 5 số (30A-123.45) vs Xe máy 4 số (75-H18965)
    #   dựa vào dấu chấm '.' và vị trí dấu '-' mà OCR nhận diện được
    if re.match(r"^\d{2}[A-Z]\d{5}$", joined):
        if has_dot or not has_moto_dash:
            return f"{joined[:3]}-{joined[3:6]}.{joined[6:]}"
        return f"{joined[:2]}-{joined[2:]}"
    # - Xe máy 4 số có 2 chữ cái series (VD: 75-AB8965)
    if re.match(r"^\d{2}[A-Z]{2}\d{4}$", joined):
        return f"{joined[:2]}-{joined[2:]}"
    # - Ô tô 4 số (7 ký tự): 30A1234 -> 30A-1234
    if re.match(r"^\d{2}[A-Z]\d{4}$", joined):
        return f"{joined[:3]}-{joined[3:]}"
    # Fallback giữ định dạng có dấu '-' sau mã tỉnh (và giữ dấu '.' nếu OCR phát hiện dấu chấm)
    if has_dot and len(joined) >= 7:
        return f"{joined[:2]}-{joined[2:-2]}.{joined[-2:]}"
    return f"{joined[:2]}-{joined[2:]}"


def _vn_plate_rank(plate_text: str, raw_score: float) -> float:
    """Chấm điểm ưu tiên biển số đúng chuẩn Việt Nam (tránh ưu tiên chuỗi bị cắt mất ký tự)."""
    if not plate_text:
        return 0.0
    # Chuẩn hóa về dạng bỏ dấu để kiểm tra regex
    alnum = "".join(c for c in plate_text if c.isascii() and c.isalnum())
    if len(alnum) < 7 or len(alnum) > 9:
        return raw_score * 0.45
    # Biển xe máy 5 số (9 ký tự): 75G107682
    if re.match(r"^\d{2}[A-Z][0-9A-Z]\d{5}$", alnum):
        return raw_score * 1.25
    # Biển xe máy 4 số (8 ký tự): 75H18965 hoặc ô tô 5 số: 30A12345
    if re.match(r"^\d{2}[A-Z][0-9A-Z]\d{4}$", alnum) or re.match(r"^\d{2}[A-Z]\d{5}$", alnum):
        return raw_score * 1.15
    # Biển ô tô 4 số (7 ký tự): 30A1234
    if re.match(r"^\d{2}[A-Z]\d{4}$", alnum):
        return raw_score * 0.95
    return raw_score * 0.65


def _refine_zero_eight_on_strip(strip: np.ndarray, rec_text: str) -> str:
    """
    Hậu kiểm hình học phân biệt chính xác số '8' bị OCR đọc nhầm thành '0' trên dải số mờ/nhỏ:
    - Số '0' thật: lòng giữa rỗng (tâm sáng hơn hoặc ngang phần trên/dưới, center_drop <= 0, ink_mid thấp).
    - Số '8' thật: có thanh ngang tối cắt giữa 2 lỗ sáng trên & dưới (ink_mid >= 0.52 và center_drop >= +10.0).
    Chỉ kích hoạt khi số vùng ký tự tách được khớp 1-1 với số chữ số trong `rec_text`.
    """
    if strip is None or strip.size == 0 or "0" not in rec_text:
        return rec_text

    digit_positions = [i for i, ch in enumerate(rec_text) if ch.isdigit()]
    if not digit_positions:
        return rec_text

    try:
        gray = cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY) if strip.ndim == 3 else strip
        sh, sw = gray.shape[:2]
        if sh < 8 or sw < 16:
            return rec_text
        sc = max(3.0, 96.0 / float(sh))
        up = cv2.resize(gray, None, fx=sc, fy=sc, interpolation=cv2.INTER_CUBIC)
        _, bw = cv2.threshold(up, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        n_lbl, _, stats, _ = cv2.connectedComponentsWithStats(bw)
        bh, bww = bw.shape

        comps = []
        for i in range(1, n_lbl):
            x, y, w, h, _ = stats[i]
            if h >= bh * 0.45 and bww * 0.06 <= w <= bww * 0.34:
                comps.append((int(x), int(y), int(w), int(h)))
        comps.sort(key=lambda c: c[0])

        if len(comps) != len(digit_positions):
            return rec_text

        chars = list(rec_text)
        for comp_idx, str_idx in enumerate(digit_positions):
            if chars[str_idx] != "0":
                continue
            x, y, w, h = comps[comp_idx]
            patch_g = up[y : y + h, x : x + w]
            patch_b = bw[y : y + h, x : x + w]
            mid_b = patch_b[int(h * 0.38) : int(h * 0.62), int(w * 0.28) : int(w * 0.72)]
            mid_g = patch_g[int(h * 0.38) : int(h * 0.62), int(w * 0.28) : int(w * 0.72)]
            top_g = patch_g[int(h * 0.18) : int(h * 0.38), int(w * 0.28) : int(w * 0.72)]
            bot_g = patch_g[int(h * 0.62) : int(h * 0.82), int(w * 0.28) : int(w * 0.72)]
            if mid_b.size == 0 or top_g.size == 0 or bot_g.size == 0:
                continue
            ink_mid = float(mid_b.mean()) / 255.0
            hole_mean = 0.5 * (float(top_g.mean()) + float(bot_g.mean()))
            center_drop = hole_mean - float(mid_g.mean())
            if ink_mid >= 0.52 and center_drop >= 10.0:
                chars[str_idx] = "8"
        return "".join(chars)
    except Exception:
        return rec_text


def _direct_rec_strips(ocr: PaddleOCR, strips: List[np.ndarray]) -> Optional[List[Tuple[str, float]]]:
    """
    Gọi trực tiếp TextRecognition (bỏ qua DBNet det) trên từng dải dòng biển số đã cắt.
    Khắc phục triệt để lỗi DBNet cắt mất ký tự mép (0, 1) hoặc gộp 2 dòng thành chữ Hán ('图', '品').
    """
    rec_model = getattr(getattr(ocr, "paddlex_pipeline", None), "text_rec_model", None)
    if rec_model is None:
        return None
    prepared = []
    for st in strips:
        if st is None or st.size == 0:
            return None
        sh, sw = st.shape[:2]
        if sh < 4 or sw < 8:
            return None
        sc = max(2.0, 48.0 / float(sh))
        up = cv2.resize(st, None, fx=sc, fy=sc, interpolation=cv2.INTER_CUBIC)
        prepared.append(up)
    try:
        outs = list(rec_model.predict(prepared))
        results: List[Tuple[str, float]] = []
        for st, o in zip(strips, outs):
            raw_t = str(o.get("rec_text", "")).upper()
            refined_t = _refine_zero_eight_on_strip(st, raw_t)
            results.append((refined_t, float(o.get("rec_score", 0.0))))
        return results
    except Exception:
        return None


def _ocr_det_rec_fallback(ocr: PaddleOCR, plate_img: np.ndarray) -> Tuple[Optional[str], float]:
    """Fallback dùng full det+rec trên ảnh đã phóng đại + viền trắng chống cắt ký tự mép."""
    H, W = plate_img.shape[:2]
    if H == 0 or W == 0:
        return None, 0.0
    scale = max(2.0, 180.0 / float(H)) if H < 180 else 1.0
    up = cv2.resize(plate_img, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC) if scale > 1.0 else plate_img
    pad = cv2.copyMakeBorder(up, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=(240, 240, 240))
    pH, pW = pad.shape[:2]
    aspect_ratio = pW / float(pH)

    result = ocr.ocr(pad)
    if not result or not result[0]:
        return None, 0.0

    res = result[0]
    detections = []
    if hasattr(res, "rec_texts") or (isinstance(res, dict) and "rec_texts" in res):
        texts = getattr(res, "rec_texts", []) if hasattr(res, "rec_texts") else res.get("rec_texts", [])
        scores = getattr(res, "rec_scores", []) if hasattr(res, "rec_scores") else res.get("rec_scores", [])
        polys = getattr(res, "dt_polys", []) if hasattr(res, "dt_polys") else res.get("dt_polys", [])
        for i in range(len(texts)):
            poly = polys[i] if i < len(polys) else [[0, 0], [0, 0], [0, 0], [0, 0]]
            detections.append((poly, (texts[i], scores[i])))
    elif isinstance(res, list):
        detections = res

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
            parsed_boxes.append({
                "text": str(text).upper(),
                "score": float(score),
                "cx": sum(xs) / len(xs),
                "cy": sum(ys) / len(ys),
            })
        except Exception:
            continue

    if not parsed_boxes:
        return None, 0.0

    if aspect_ratio < 2.3:
        row1 = [b for b in parsed_boxes if b["cy"] < (pH / 2.0)]
        row2 = [b for b in parsed_boxes if b["cy"] >= (pH / 2.0)]
        row1.sort(key=lambda x: x["cx"])
        row2.sort(key=lambda x: x["cx"])
        r1_text = "".join(b["text"] for b in row1)
        r2_text = "".join(b["text"] for b in row2)
        if r2_text and "0" in r2_text:
            m_y = min(int(H * 0.10), 10) if H >= 44 else 0
            m_x = min(int(W * 0.10), 10) if W >= 44 else 0
            inner_fb = plate_img[m_y : H - m_y, m_x : W - m_x]
            if inner_fb.size > 0:
                bot_fb = inner_fb[int(inner_fb.shape[0] * 0.46) :, :]
                r2_text = _refine_zero_eight_on_strip(bot_fb, r2_text)
        full_text = r1_text + r2_text
        final_sorted = row1 + row2
    else:
        parsed_boxes.sort(key=lambda x: x["cx"])
        final_sorted = parsed_boxes
        full_text = "".join(b["text"] for b in final_sorted)
        if full_text and "0" in full_text:
            full_text = _refine_zero_eight_on_strip(plate_img, full_text)

    avg_score = sum(b["score"] for b in final_sorted) / len(final_sorted)
    clean_text = "".join(c for c in full_text if c.isascii() and (c.isalnum() or c in "-."))
    if license_complies_format(clean_text):
        return format_license(clean_text), avg_score
    return None, 0.0


def read_license_plate(license_plate_crop) -> Tuple[Optional[str], Optional[float]]:
    """
    Đọc biển số Việt Nam (1 dòng & 2 dòng) độ chính xác cao:
    1. Ưu tiên nhận diện trực tiếp từng dòng bằng TextRecognition (bỏ qua DBNet) trên vùng lõi biển số
       để không bị cắt mất số mép (0, 1) và không bị nhận nhầm 2 dòng thành chữ Hán.
    2. Chạy bổ sung nhánh det+rec có viền trắng (180px) khi điểm chưa cao hoặc thiếu ký tự,
       sau đó chọn kết quả có điểm chuẩn biển số Việt Nam (`_vn_plate_rank`) cao nhất.
    """
    if license_plate_crop is None or license_plate_crop.size == 0:
        return None, None

    H, W = license_plate_crop.shape[:2]
    if H < 12 or W < 16:
        return None, None
    aspect_ratio = W / float(H)

    ocr = get_ocr_engine()
    candidates: List[Tuple[str, float]] = []

    # Nhánh 1: Cắt bỏ viền tối dư xung quanh biển số và đọc trực tiếp bằng TextRec (nhanh & chính xác cao)
    m_y = min(int(H * 0.10), 10) if H >= 44 else 0
    m_x = min(int(W * 0.10), 10) if W >= 44 else 0
    inner = license_plate_crop[m_y : H - m_y, m_x : W - m_x]
    ih, iw = inner.shape[:2]

    if ih >= 16 and iw >= 16:
        if aspect_ratio < 2.2:
            top = inner[0 : int(ih * 0.54), :]
            bot = inner[int(ih * 0.46) : ih, :]
            rec_out = _direct_rec_strips(ocr, [top, bot])
            if rec_out and len(rec_out) == 2:
                (t1, s1), (t2, s2) = rec_out
                raw_comb = (t1 + t2).replace(" ", "")
                clean_comb = "".join(c for c in raw_comb if c.isascii() and (c.isalnum() or c in "-."))
                avg_s = (s1 + s2) / 2.0
                if license_complies_format(clean_comb):
                    candidates.append((format_license(clean_comb), avg_s))
        else:
            rec_out = _direct_rec_strips(ocr, [inner])
            if rec_out and len(rec_out) == 1:
                t1, s1 = rec_out[0]
                clean_comb = "".join(c for c in t1 if c.isascii() and (c.isalnum() or c in "-."))
                if license_complies_format(clean_comb):
                    candidates.append((format_license(clean_comb), s1))

    # Nhánh 2: Nếu nhánh 1 chưa đạt điểm hoàn hảo (>= 0.92 và đủ >= 8 ký tự), chạy thêm det+rec có viền trắng
    best_so_far = max(candidates, key=lambda c: _vn_plate_rank(c[0], c[1])) if candidates else None
    need_fallback = (
        best_so_far is None
        or best_so_far[1] < 0.90
        or len("".join(ch for ch in best_so_far[0] if ch.isalnum())) < 8
    )
    if need_fallback:
        fb_text, fb_score = _ocr_det_rec_fallback(ocr, license_plate_crop)
        if fb_text:
            candidates.append((fb_text, fb_score))

    if not candidates:
        return None, None

    best_plate, best_score = max(candidates, key=lambda c: _vn_plate_rank(c[0], c[1]))
    print(f"   -> [PaddleOCR VN] Read: '{best_plate}' (Score: {best_score:.2f})")
    return best_plate, best_score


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
