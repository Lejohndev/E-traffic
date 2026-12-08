"""
Module đọc và ghi luồng video đa nguồn (Universal VideoStream & VideoWriterHelper).
Thuộc thư mục: utils/video_stream.py

Hỗ trợ mọi loại nguồn đầu vào cho toàn bộ hệ thống (flow_counter, accident_check, license_plate_detector):
- File video cục bộ (.mp4, .avi, .mov, .mkv, ...)
- Webcam cục bộ (0, 1, "0", "webcam:0", "cam:0")
- Luồng camera IP / RTSP / RTSPS (rtsp://user:pass@ip:554/...)
- Luồng HTTP / HTTPS / MJPEG / HLS (.m3u8) / RTMP / UDP / TCP
- Tự động kết nối lại (Auto-Reconnect) khi luồng trực tiếp (Live Stream) bị ngắt quãng.
- Hỗ trợ đọc nền đa luồng (Threaded Reader) để luôn lấy khung hình mới nhất, giảm độ trễ cho camera live.
- Hỗ trợ nhảy frame (skip_frames) và ghi video đầu ra chuẩn MP4.
"""

import os
import threading
import time
from typing import Generator, Optional, Tuple, Union
import cv2
import numpy as np

STREAM_PROTOCOLS = (
    "rtsp://",
    "rtsps://",
    "rtmp://",
    "rtmps://",
    "http://",
    "https://",
    "udp://",
    "tcp://",
    "mms://",
    "mmsh://",
)

YOUTUBE_DOMAINS = (
    "youtube.com/",
    "www.youtube.com/",
    "m.youtube.com/",
    "youtu.be/",
)


def is_youtube_url(source: Optional[Union[str, int]]) -> bool:
    """Kiểm tra xem nguồn đầu vào có phải là link YouTube (video thường hoặc YouTube Live) hay không."""
    if not isinstance(source, str):
        return False
    lower_src = source.strip().lower()
    return any(dom in lower_src for dom in YOUTUBE_DOMAINS)


def resolve_youtube_stream_url(url: str, max_height: int = 1080) -> Tuple[str, bool]:
    """
    Sử dụng thư viện `yt-dlp` để trích xuất URL luồng video trực tiếp (.mp4 / .m3u8) từ link YouTube.
    Hỗ trợ cả luồng video-only (DASH), luồng tổng hợp (progressive MP4) và YouTube Live (HLS .m3u8).

    :param url: Link YouTube (youtube.com/watch?v=... hoặc youtu.be/... hoặc YouTube Live).
    :param max_height: Độ phân giải tối đa ưu tiên (mặc định 1080p).
    :return: Tuple (direct_stream_url, is_live_broadcast)
    """
    try:
        import yt_dlp
    except ImportError as exc:
        raise ImportError(
            "Chưa cài đặt thư viện `yt-dlp` để đọc link YouTube. "
            "Hãy chạy lệnh: python -m pip install yt-dlp"
        ) from exc

    # OpenCV chỉ cần hình ảnh (không cần âm thanh), nên chấp nhận cả bestvideo (DASH) lẫn best (combined/HLS)
    format_selector = (
        f"best[ext=mp4][height<={max_height}]/"
        f"bestvideo[ext=mp4][height<={max_height}]/"
        f"best[height<={max_height}]/"
        f"bestvideo[height<={max_height}]/"
        f"best/bestvideo"
    )
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "format": format_selector,
        "ignore_no_formats_error": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
        if not info:
            raise IOError(f"Không thể trích xuất thông tin luồng từ YouTube: {url}")

        is_live = bool(info.get("is_live", False))
        direct_url = info.get("url")

        # Nếu yt-dlp trả về `requested_formats`, lấy luồng video đầu tiên
        if not direct_url and info.get("requested_formats"):
            for rf in info["requested_formats"]:
                if rf.get("url") and rf.get("vcodec") not in (None, "none"):
                    direct_url = rf["url"]
                    break

        # Fallback: tự chọn luồng video tốt nhất từ danh sách formats (ưu tiên mp4/m3u8 <= max_height)
        if not direct_url and info.get("formats"):
            video_formats = [
                f for f in info["formats"]
                if f.get("url") and f.get("vcodec") not in (None, "none")
            ]
            if not video_formats:
                video_formats = [f for f in info["formats"] if f.get("url")]

            preferred = [
                f for f in video_formats
                if (f.get("height") or 0) <= max_height
                and (f.get("ext") == "mp4" or "m3u8" in str(f.get("protocol", "")))
            ]
            within_height = [
                f for f in video_formats
                if (f.get("height") or 0) <= max_height
            ]
            chosen_pool = preferred or within_height or video_formats
            if chosen_pool:
                chosen_pool.sort(
                    key=lambda f: (
                        1 if f.get("ext") == "mp4" else 0,
                        f.get("height") or 0,
                        f.get("tbr") or 0,
                    ),
                    reverse=True,
                )
                direct_url = chosen_pool[0]["url"]

        if not direct_url:
            raise IOError(f"Không tìm thấy URL luồng video trực tiếp cho link YouTube: {url}")

        title = info.get("title", "YouTube")
        print(f"[VideoStream] Đã trích xuất luồng YouTube: '{title}' (Live={is_live})")
        return direct_url, is_live


def parse_video_source(source: Optional[Union[str, int]]) -> Optional[Union[str, int]]:
    """
    Chuẩn hóa nguồn video đầu vào:
    - Số nguyên hoặc chuỗi số ("0", "1", "webcam:0", "cam:1") -> int (chỉ số webcam)
    - URL stream (rtsp://, http://, https://, rtmp://, .m3u8, ...) -> str giữ nguyên
    - Đường dẫn file cục bộ -> str
    """
    if source is None:
        return None
    if isinstance(source, int):
        return source

    src_str = str(source).strip()
    if not src_str:
        return None

    lower_src = src_str.lower()
    if lower_src.startswith("webcam:"):
        idx_str = src_str.split(":", 1)[1].strip()
        return int(idx_str) if idx_str.isdigit() else 0
    if lower_src.startswith("cam:"):
        idx_str = src_str.split(":", 1)[1].strip()
        return int(idx_str) if idx_str.isdigit() else 0
    if src_str.isdigit():
        return int(src_str)

    return src_str


def is_live_stream(source: Optional[Union[str, int]]) -> bool:
    """Kiểm tra xem nguồn đầu vào có phải luồng trực tiếp (Webcam / RTSP / HTTP / HLS / RTMP) hay không."""
    parsed = parse_video_source(source)
    if parsed is None:
        return False
    if isinstance(parsed, int):
        return True
    lower_src = str(parsed).lower()
    return lower_src.startswith(STREAM_PROTOCOLS) or lower_src.endswith(".m3u8")


def resolve_video_source(
    source: Optional[Union[str, int]],
    fallback: Optional[str] = None,
) -> Union[str, int]:
    """
    Xác định nguồn video hợp lệ cho các module:
    - Nếu là live stream (Webcam / RTSP / HTTP / ...) -> trả về ngay không kiểm tra os.path.exists().
    - Nếu là file cục bộ tồn tại -> trả về đường dẫn file.
    - Nếu trống -> dùng fallback.
    - Nếu là đường dẫn file không tồn tại -> ném FileNotFoundError.
    """
    parsed = parse_video_source(source)
    if parsed is None:
        if fallback is not None:
            return parse_video_source(fallback)
        raise ValueError("Chưa cung cấp nguồn video/stream đầu vào.")

    if is_live_stream(parsed):
        return parsed

    if os.path.exists(str(parsed)):
        return str(parsed)

    raise FileNotFoundError(f"Không tìm thấy tệp video tại: {parsed}")


class VideoStream:
    """Quản lý đọc luồng video đa nguồn: File cục bộ, Webcam, RTSP, HTTP/HLS/MJPEG."""

    def __init__(
        self,
        source: Union[str, int],
        reconnect: bool = True,
        max_reconnect_attempts: int = 5,
        reconnect_delay: float = 1.5,
        threaded: bool = False,
        buffer_size: int = 1,
    ):
        """
        Khởi tạo video stream.

        :param source: Đường dẫn file video, chỉ số webcam (0 / "0" / "webcam:0"), hoặc URL stream (rtsp://, http://, ...).
        :param reconnect: Tự động kết nối lại nếu luồng trực tiếp bị rớt kết nối.
        :param max_reconnect_attempts: Số lần thử kết nối lại tối đa.
        :param reconnect_delay: Thời gian chờ giữa các lần thử kết nối lại (giây).
        :param threaded: Bật luồng đọc nền (background thread) để luôn giữ khung hình mới nhất cho camera live.
        :param buffer_size: Kích thước hàng đợi buffer OpenCV cho live stream (mặc định 1 để giảm độ trễ).
        """
        self.source = parse_video_source(source)
        self.original_source = self.source
        self.is_youtube = is_youtube_url(self.source)
        self.is_live = is_live_stream(self.source)

        # Nếu là link YouTube -> tự động giải mã sang URL luồng video trực tiếp bằng yt-dlp
        if self.is_youtube:
            direct_url, yt_is_live = resolve_youtube_stream_url(str(self.source))
            self.source = direct_url
            self.is_live = yt_is_live or self.is_live

        self.reconnect = reconnect and self.is_live
        self.max_reconnect_attempts = max(1, int(max_reconnect_attempts))
        self.reconnect_delay = max(0.2, float(reconnect_delay))
        self.threaded = threaded and self.is_live
        self.buffer_size = max(1, int(buffer_size))

        self.cap: Optional[cv2.VideoCapture] = None
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._latest_ret: bool = False
        self._latest_frame: Optional[np.ndarray] = None

        self._open()
        if self.threaded:
            self._start_reader_thread()

    def _open(self) -> None:
        """Mở kết nối tới video capture (tối ưu TCP cho RTSP, FFMPEG cho HTTP/YouTube và giảm độ trễ cho live stream)."""
        if isinstance(self.source, str) and self.source.lower().startswith(("rtsp://", "rtsps://")):
            os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
            self.cap = cv2.VideoCapture(self.source, cv2.CAP_FFMPEG)
        elif isinstance(self.source, str) and self.source.lower().startswith(("http://", "https://")):
            self.cap = cv2.VideoCapture(self.source, cv2.CAP_FFMPEG)
        else:
            self.cap = cv2.VideoCapture(self.source)

        if not self.cap.isOpened():
            raise IOError(f"Không thể mở nguồn video/stream: {self.original_source}")

        if self.is_live:
            try:
                self.cap.set(cv2.CAP_PROP_BUFFERSIZE, self.buffer_size)
            except Exception:
                pass

    def _try_reconnect(self) -> bool:
        """Thử kết nối lại luồng trực tiếp khi mất tín hiệu."""
        if not self.reconnect:
            return False
        for attempt in range(1, self.max_reconnect_attempts + 1):
            print(
                f"[VideoStream] Mất kết nối stream '{self.source}'. "
                f"Đang thử kết nối lại ({attempt}/{self.max_reconnect_attempts})..."
            )
            if self.cap is not None:
                self.cap.release()
            time.sleep(self.reconnect_delay)
            try:
                self._open()
                if self.is_opened:
                    print(f"[VideoStream] Đã kết nối lại thành công tới '{self.source}'.")
                    return True
            except Exception:
                continue
        return False

    def _start_reader_thread(self) -> None:
        """Chạy thread đọc nền để luôn giữ frame mới nhất cho live stream."""
        self._stop_event.clear()

        def _reader_loop():
            while not self._stop_event.is_set():
                if not self.is_opened:
                    if not self._try_reconnect():
                        break
                ret, frame = self.cap.read()
                if not ret:
                    if self._try_reconnect():
                        continue
                    with self._lock:
                        self._latest_ret = False
                    break
                with self._lock:
                    self._latest_ret = True
                    self._latest_frame = frame

        self._thread = threading.Thread(target=_reader_loop, daemon=True)
        self._thread.start()

    @property
    def is_opened(self) -> bool:
        return self.cap is not None and self.cap.isOpened()

    @property
    def width(self) -> int:
        return int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH)) if self.is_opened else 0

    @property
    def height(self) -> int:
        return int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) if self.is_opened else 0

    @property
    def fps(self) -> float:
        fps_val = self.cap.get(cv2.CAP_PROP_FPS) if self.is_opened else 0.0
        return fps_val if fps_val and 1.0 <= fps_val <= 240.0 else 30.0

    @property
    def total_frames(self) -> int:
        if self.is_live:
            return 0
        return int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT)) if self.is_opened else 0

    def read(self) -> Tuple[bool, Optional[np.ndarray]]:
        """Đọc 1 frame tiếp theo từ nguồn (hỗ trợ cả chế độ đồng bộ và đa luồng)."""
        if self.threaded:
            # Chờ frame đầu tiên sẵn sàng (tối đa 5 giây)
            deadline = time.time() + 5.0
            while not self._stop_event.is_set():
                with self._lock:
                    if self._latest_frame is not None:
                        return self._latest_ret, self._latest_frame.copy()
                if time.time() > deadline:
                    return False, None
                time.sleep(0.01)
            return False, None

        if not self.is_opened:
            return False, None

        ret, frame = self.cap.read()
        if not ret and self.reconnect:
            if self._try_reconnect():
                ret, frame = self.cap.read()
        return ret, frame

    def iter_frames(self, skip_frames: int = 0) -> Generator[Tuple[int, np.ndarray], None, None]:
        """
        Generator duyệt qua từng frame của video / live stream.

        :param skip_frames: Số frame bỏ qua giữa mỗi lần yield (mặc định 0 = đọc mọi frame).
        :yield: Tuple (frame_index, frame_ndarray)
        """
        frame_idx = 0
        while self.is_opened or self.threaded:
            ret, frame = self.read()
            if not ret or frame is None:
                break
            frame_idx += 1

            if skip_frames > 0 and (frame_idx % (skip_frames + 1) != 0):
                continue

            yield frame_idx, frame

    def __iter__(self):
        return self.iter_frames(skip_frames=0)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.release()

    def release(self) -> None:
        """Giải phóng tài nguyên VideoCapture và dừng reader thread."""
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.0)
            self._thread = None
        if self.cap is not None:
            self.cap.release()
            self.cap = None


class VideoWriterHelper:
    """Hỗ trợ ghi video đầu ra định dạng MP4."""

    def __init__(
        self,
        output_path: str,
        fps: float,
        frame_size: Tuple[int, int],
        codec: str = "mp4v"
    ):
        """
        Khởi tạo writer ghi video.

        :param output_path: Đường dẫn file kết quả (.mp4)
        :param fps: Tốc độ khung hình (fps)
        :param frame_size: Tuple (width, height)
        :param codec: Mã FourCC (mặc định 'mp4v')
        """
        self.output_path = output_path
        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        fourcc = cv2.VideoWriter_fourcc(*codec)
        self.writer = cv2.VideoWriter(output_path, fourcc, fps, frame_size)
        if not self.writer.isOpened():
            raise IOError(f"Không thể khởi tạo VideoWriter tại: {output_path}")

    def write(self, frame: np.ndarray) -> None:
        """Ghi 1 frame vào file."""
        if self.writer is not None:
            self.writer.write(frame)

    def release(self) -> None:
        """Giải phóng writer."""
        if self.writer is not None:
            self.writer.release()
            self.writer = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.release()
