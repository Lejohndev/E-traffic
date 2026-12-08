import os
import sys

# Thư mục gốc Core và Project
CORE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_ROOT = os.path.dirname(CORE_DIR)

# ----------------- BIẾN MÔI TRƯỜNG HỆ THỐNG (ENVIRONMENT VARIABLES) -----------------
os.environ.setdefault("YOLO_CONFIG_DIR", os.path.join(CORE_DIR, "data"))
os.environ.setdefault("TORCH_FORCE_NO_WEIGHTS_ONLY_LOAD", "1")
os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
os.environ.setdefault("DISABLE_MODEL_SOURCE_CHECK", "True")

# ----------------- TRỌNG SỐ MÔ HÌNH (WEIGHTS) -----------------
# Trọng số mô hình nhận diện phương tiện (YOLO)
YOLO_VEHICLE_MODEL = os.path.join(CORE_DIR, "models", "weights", "yolo_vehicle.pt")

# Trọng số mô hình tai nạn chuẩn
ACCIDENT_MODEL_DEFAULT = os.path.join(CORE_DIR, "models", "weights", "Accident.pt")
ACCIDENT_MODEL_V11X = os.path.join(
    PROJECT_ROOT, "Project", "Accident_Detect", "runs", "train", "v11-x", "weights", "best.pt"
)
ACCIDENT_MODEL_V11M = os.path.join(
    PROJECT_ROOT, "Project", "Accident_Detect", "runs", "train", "v11-m", "weights", "best.pt"
)
ACCIDENT_MODEL_V11S = os.path.join(
    PROJECT_ROOT, "Project", "Accident_Detect", "runs", "train", "v11-s", "weights", "best.pt"
)
ACCIDENT_MODEL_EPOCH61 = os.path.join(PROJECT_ROOT, "Model", "epoch61.pt")

# Trọng số mô hình biển số
LICENSE_PLATE_MODEL = os.path.join(CORE_DIR, "models", "weights", "license_plate_detector.pt")

# ----------------- CẤU HÌNH TRACKER (BYTETRACK) -----------------
BYTETRACK_CONFIG = os.path.join(CORE_DIR, "models", "tracker", "bytetrack.yaml")

# ----------------- CÁC CLASS PHƯƠNG TIỆN GIAO THÔNG (COCO) -----------------
# 0: person (người điều khiển xe máy trên làn đường được hợp nhất thành xe máy)
# 1: bicycle, 2: car, 3: motorcycle, 5: bus, 7: truck
VEHICLE_CLASSES = {
    0: "motorcycle",
    1: "bicycle",
    2: "car",
    3: "motorcycle",
    5: "bus",
    7: "truck"
}
DEFAULT_VEHICLE_CLASS_IDS = [0, 1, 2, 3, 5, 7]

# Bảng màu đại diện cho từng loại phương tiện (BGR)
VEHICLE_COLORS = {
    "car": (255, 144, 30),         # Xanh dương sáng (BGR)
    "motorcycle": (0, 215, 255),    # Vàng kim
    "bus": (255, 191, 0),          # Xanh lơ (Deep Sky Blue)
    "truck": (180, 105, 255),      # Tím hồng
    "bicycle": (50, 205, 50),      # Xanh lá vôi
    "default": (0, 255, 0)
}

# ----------------- NGƯỠNG MẶC ĐỊNH (THRESHOLDS) -----------------
DEFAULT_VEHICLE_CONF = 0.20
DEFAULT_VEHICLE_IOU = 0.45
DEFAULT_ACCIDENT_CONF = 0.25

# ----------------- NGƯỠNG MẬT ĐỘ GIAO THÔNG (TRAFFIC DENSITY THRESHOLDS) -----------------
# Mức mật độ dựa trên số lượng xe hiện diện đồng thời trong một đoạn đường (Zone):
# - Thông thoáng (CLEAR)  : active < DENSITY_MEDIUM_THRESHOLD
# - Trung bình (MODERATE) : DENSITY_MEDIUM_THRESHOLD <= active < DENSITY_HEAVY_THRESHOLD
# - Đông đúc (HEAVY)      : active >= DENSITY_HEAVY_THRESHOLD
DENSITY_MEDIUM_THRESHOLD = 20
DENSITY_HEAVY_THRESHOLD = 30

DENSITY_COLORS = {
    "CLEAR": (0, 220, 0),       # Xanh lá (Thông thoáng)
    "MODERATE": (0, 200, 255),  # Vàng cam (Trung bình)
    "HEAVY": (0, 0, 255),       # Đỏ (Đông đúc)
}

# ----------------- VÙNG LƯỚI NHẬN DIỆN MỤC TIÊU (ROI GRID) -----------------
# Tọa độ chuẩn hóa (tỷ lệ 0.0 - 1.0) theo phối cảnh làn đường (hình thang)
DEFAULT_ROI_NORMALIZED = [
    (0.12, 0.95),  # Góc dưới trái
    (0.35, 0.40),  # Góc trên trái
    (0.68, 0.40),  # Góc trên phải
    (0.92, 0.95),  # Góc dưới phải
]
ROI_CONFIG_FILE = os.path.join(CORE_DIR, "data", "roi_config.json")

# ----------------- THƯ MỤC LƯU DỮ LIỆU THỐNG KÊ BIỂN SỐ (CSV) -----------------
LICENSE_DATA_DIR = os.path.join(CORE_DIR, "data", "lincense_data")
LICENSE_PLATE_RAW_CSV = os.path.join(LICENSE_DATA_DIR, "license_plate_raw.csv")
LICENSE_PLATE_INTERPOLATED_CSV = os.path.join(LICENSE_DATA_DIR, "license_plate_interpolated.csv")
RED_LIGHT_VIOLATIONS_CSV = os.path.join(LICENSE_DATA_DIR, "red_light_violations.csv")
DRAW_ROI_ID_DIR = os.path.join(CORE_DIR, "data", "draw_roi_id")
DRAW_ROI_INDEX_FILE = os.path.join(DRAW_ROI_ID_DIR, "roi_index.json")

# ----------------- VIDEO MẪU KIỂM THỬ -----------------
_hw_vid_1 = os.path.join(PROJECT_ROOT, "Video mẫu", "video giao thông", "highway.mp4")
_hw_vid_2 = os.path.join(PROJECT_ROOT, "Video mẫu", "highway.mp4")
SAMPLE_VIDEO_HIGHWAY = _hw_vid_1 if os.path.exists(_hw_vid_1) else _hw_vid_2

_veh_vid_1 = os.path.join(PROJECT_ROOT, "Video mẫu", "video giao thông", "vehicles.mp4")
_veh_vid_2 = os.path.join(PROJECT_ROOT, "Video mẫu", "vehicles.mp4")
SAMPLE_VIDEO_VEHICLES = _veh_vid_1 if os.path.exists(_veh_vid_1) else _veh_vid_2

_acc_video_1 = os.path.join(PROJECT_ROOT, "Video mẫu", "Video Tai nạn", "Video tai nạn.mp4")
_acc_video_2 = os.path.join(PROJECT_ROOT, "Video mẫu", "Video Tai nạn", "car-accident-dataset-example2.mp4")
SAMPLE_VIDEO_ACCIDENT = _acc_video_1 if os.path.exists(_acc_video_1) else _acc_video_2

_lp_video_1 = os.path.join(
    PROJECT_ROOT, "Video mẫu", "Video nhận diện biển số", "3f556cf07511456f983be65d9b3bdafc.mp4"
)
SAMPLE_VIDEO_LICENSE_PLATE = _lp_video_1 if os.path.exists(_lp_video_1) else SAMPLE_VIDEO_VEHICLES

_rl_video_1 = os.path.join(PROJECT_ROOT, "Video mẫu", "Video nhận diện biển số", "2.mp4")
SAMPLE_VIDEO_RED_LIGHT = _rl_video_1 if os.path.exists(_rl_video_1) else SAMPLE_VIDEO_LICENSE_PLATE
