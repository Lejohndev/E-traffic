"""
StreamManager — Bộ điều phối trung tâm kết nối các module AI trong `core/` với FastAPI.
Tối ưu chuyên sâu cho 2 nguồn đầu vào chính:
1. Video cục bộ (.mp4/.avi/.mov/.mkv): Hỗ trợ Pause/Resume, Loop tự động khi hết video,
   Skip frames cho video 4K/60fps, và báo tiến độ phát (progress_percent, total_frames).
2. YouTube / YouTube Live: Giải mã luồng qua yt-dlp với giới hạn độ phân giải (mặc định 720p)
   + Threaded Reader chống nghẽn buffer để duy trì FPS mượt mà.
Thuộc thư mục: backend/services/stream_manager.py
"""

import asyncio
import logging
import os
import threading
import time
import uuid
from collections import deque
from datetime import datetime
from typing import Any, AsyncGenerator, Deque, Dict, Generator, Optional

import cv2
import numpy as np

from backend.celery_worker import (
    dispatch_async_task,
    task_dispatch_telegram_alert,
)
from backend.database import SessionLocal
from backend.models import AccidentIncident, TrafficMetric, Violation
from backend.schemas import OverlaySettings
from backend.services.csv_sync import sync_violations_from_csv
from backend.services.telegram_notify import (
    format_accident_alert,
    format_congestion_alert,
    format_violation_alert,
    should_notify_telegram,
)
from backend.settings import settings
from utils.config import DENSITY_HEAVY_THRESHOLD, DENSITY_MEDIUM_THRESHOLD
from utils.video_stream import is_youtube_url, resolve_youtube_stream_url

logger = logging.getLogger("etraffic.stream_manager")

DENSITY_VI_LABELS = {
    "CLEAR": "Thông thoáng",
    "MODERATE": "Mật độ xe cao",
    "HEAVY": "Mật độ xe cực kì cao",
}


class StreamManager:
    """Singleton quản lý luồng Video AI (Video cục bộ & YouTube Live) và telemetry thời gian thực."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._pause_event = threading.Event()  # Set = đang tạm dừng
        self._worker_thread: Optional[threading.Thread] = None
        self._current_run_id: str = ""
        self._frame_seq: int = 0

        self.running: bool = False
        self.paused: bool = False
        self.loop_video: bool = True
        self.skip_frames: int = 0
        self.youtube_max_height: int = 720

        self.mode: str = "overview"
        self.camera_code: str = "cam_nga_tu_a"
        self.location_name: str = "Chưa cập nhật địa chỉ"
        self.source: str = ""
        self.source_kind: str = "video"  # video | youtube | live
        self.conf_threshold: float = 0.25
        self.allow_right_turn: bool = False

        # Overlay toggles (Left Sidebar)
        self.overlays = OverlaySettings()

        # Dynamic density thresholds, counting window (60s), hold confirmation (0.5s), PCU weights
        self.medium_threshold: int = DENSITY_MEDIUM_THRESHOLD
        self.heavy_threshold: int = DENSITY_HEAVY_THRESHOLD
        self.window_seconds: int = 60
        self.confirm_hold_seconds: float = 1.0
        self.pcu_weights: Dict[str, float] = {
            "motorcycle": 0.35,
            "car": 1.0,
            "truck": 2.0,
            "bus": 2.5,
        }
        self._active_flow_counter: Any = None

        # Latest encoded JPEG frame & playback stats
        self._latest_jpeg: Optional[bytes] = None
        self.fps: float = 30.0
        self.frame_idx: int = 0
        self.total_frames: int = 0
        self.progress_percent: float = 0.0
        self.last_error: Optional[str] = None

        self.telemetry: Dict[str, Any] = {
            "mode": "overview",
            "camera_code": "cam_nga_tu_a",
            "location_name": "Chưa cập nhật địa chỉ",
            "source_kind": "video",
            "running": False,
            "paused": False,
            "loading_model": False,
            "status_text": "Sẵn sàng",
            "loop_video": True,
            "fps": 30.0,
            "frame_idx": 0,
            "total_frames": 0,
            "progress_percent": 0.0,
            "density_level": "CLEAR",
            "density_label": "Thông thoáng",
            "occupancy_percent": 0.0,
            "avg_speed_kmh": 40.0,
            "active_vehicles": 0,
            "total_flow": 0,
            "window_total": 0,
            "pcu_total": 0.0,
            "window_seconds": 60,
            "confirm_hold_seconds": 1.0,
            "pcu_weights": {"motorcycle": 0.35, "car": 1.0, "truck": 2.0, "bus": 2.5},
            "medium_threshold": DENSITY_MEDIUM_THRESHOLD,
            "heavy_threshold": DENSITY_HEAVY_THRESHOLD,
            "zones_density": [],
            "vehicle_counts": {
                "motorcycle": 0,
                "car": 0,
                "bus": 0,
                "truck": 0,
                "bicycle": 0,
            },
            "light_state": "UNKNOWN",
            "accident_active": False,
            "accident_confidence": 0.0,
        }

        self.live_events: Deque[Dict[str, Any]] = deque(maxlen=50)
        self._last_accident_trigger_ts: float = 0.0
        self._last_metric_save_ts: float = 0.0
        self._tg_sent_violator_tids: set[int] = set()

    # -------------------- PUBLIC CONTROLS --------------------

    def push_event(
        self,
        event_type: str,
        severity: str,
        title: str,
        description: str,
        camera_code: Optional[str] = None,
        license_plate: Optional[str] = None,
    ) -> Dict[str, Any]:
        ev = {
            "id": uuid.uuid4().hex[:10],
            "event_type": event_type,
            "severity": severity,
            "title": title,
            "description": description,
            "camera_code": camera_code or self.camera_code,
            "license_plate": license_plate,
            "timestamp": datetime.utcnow().isoformat(),
        }
        with self._lock:
            self.live_events.appendleft(ev)
        return ev

    def update_overlays(self, overlays: OverlaySettings) -> OverlaySettings:
        with self._lock:
            self.overlays = overlays
        return self.overlays

    def update_thresholds(
        self,
        medium: int,
        heavy: int,
        window_seconds: Optional[int] = None,
        confirm_hold_seconds: Optional[float] = None,
        pcu_weights: Optional[Dict[str, float]] = None,
    ) -> None:
        with self._lock:
            self.medium_threshold = medium
            self.heavy_threshold = heavy
            self.telemetry["medium_threshold"] = medium
            self.telemetry["heavy_threshold"] = heavy
            if window_seconds is not None:
                self.window_seconds = max(10, min(600, int(window_seconds)))
                self.telemetry["window_seconds"] = self.window_seconds
            if confirm_hold_seconds is not None:
                self.confirm_hold_seconds = round(max(0.0, min(5.0, float(confirm_hold_seconds))), 2)
                self.telemetry["confirm_hold_seconds"] = self.confirm_hold_seconds
            if pcu_weights:
                for k in ("motorcycle", "car", "truck", "bus"):
                    if k in pcu_weights:
                        self.pcu_weights[k] = round(max(0.05, min(10.0, float(pcu_weights[k]))), 2)
                self.telemetry["pcu_weights"] = dict(self.pcu_weights)
            if self._active_flow_counter is not None:
                try:
                    self._active_flow_counter.set_density_thresholds(medium, heavy)
                    if window_seconds is not None and hasattr(self._active_flow_counter, "set_window_seconds"):
                        self._active_flow_counter.set_window_seconds(self.window_seconds)
                    if confirm_hold_seconds is not None and hasattr(self._active_flow_counter, "set_confirm_hold_seconds"):
                        self._active_flow_counter.set_confirm_hold_seconds(self.confirm_hold_seconds)
                    if pcu_weights and hasattr(self._active_flow_counter, "set_pcu_weights"):
                        self._active_flow_counter.set_pcu_weights(self.pcu_weights)
                except Exception:
                    pass

    def pause(self) -> Dict[str, Any]:
        """Tạm dừng phát video (tiện lợi khi cần dừng khung hình để thuyết trình)."""
        self._pause_event.set()
        with self._lock:
            self.paused = True
            self.telemetry["paused"] = True
        return self.get_status()

    def resume(self) -> Dict[str, Any]:
        """Tiếp tục phát video sau khi tạm dừng."""
        self._pause_event.clear()
        with self._lock:
            self.paused = False
            self.telemetry["paused"] = False
        return self.get_status()

    def start(
        self,
        source: str,
        mode: str = "overview",
        camera_code: str = "cam_nga_tu_a",
        location_name: Optional[str] = None,
        conf_threshold: float = 0.25,
        allow_right_turn: bool = False,
        loop_video: bool = True,
        skip_frames: int = 0,
        youtube_max_height: int = 720,
    ) -> Dict[str, Any]:
        """Khởi động (hoặc chuyển đổi) luồng xử lý AI cho Video cục bộ hoặc YouTube Live."""
        self.stop()

        kind = "youtube" if is_youtube_url(source) else ("video" if os.path.exists(str(source)) else "live")
        # Tự động dùng skip_frames=1 cho YouTube Live nếu người dùng để 0 để giảm độ trễ mạng
        effective_skip = skip_frames if skip_frames > 0 else (1 if kind == "youtube" else 0)

        with self._lock:
            run_id = uuid.uuid4().hex
            stop_ev = threading.Event()
            self._current_run_id = run_id
            self._stop_event = stop_ev
            self._pause_event.clear()

            self.source = source
            self.source_kind = kind
            self.mode = mode
            self.camera_code = camera_code
            self.location_name = (location_name or "").strip() or (
                f"Khu vực giám sát ({os.path.basename(source)})" if kind == "video" else "Chưa cập nhật địa chỉ"
            )
            self.conf_threshold = conf_threshold
            self.allow_right_turn = allow_right_turn
            self.loop_video = loop_video and (kind == "video")
            self.skip_frames = effective_skip
            self.youtube_max_height = youtube_max_height
            self.last_error = None
            self._latest_jpeg = None
            self._tg_sent_violator_tids = set()
            self._frame_seq += 1
            self.frame_idx = 0
            self.total_frames = 0
            self.progress_percent = 0.0
            self.paused = False
            self.running = True
            self._last_accident_trigger_ts = 0.0
            self.telemetry.update({
                "mode": mode,
                "camera_code": camera_code,
                "location_name": self.location_name,
                "source_kind": kind,
                "running": True,
                "paused": False,
                "loading_model": True,
                "status_text": "Đang nạp model AI & mở luồng video...",
                "loop_video": self.loop_video,
                "frame_idx": 0,
                "total_frames": 0,
                "progress_percent": 0.0,
                "accident_active": False,
                "accident_confidence": 0.0,
            })

        self._worker_thread = threading.Thread(
            target=self._run_loop,
            args=(run_id, stop_ev),
            name=f"ai_stream_{mode}_{run_id[:6]}",
            daemon=True,
        )
        self._worker_thread.start()

        src_label = "YouTube Live" if kind == "youtube" else os.path.basename(str(source))
        self.push_event(
            event_type="STREAM_STARTED",
            severity="info",
            title=f"Bắt đầu giám sát ({mode})",
            description=f"Nguồn {src_label} ({kind.upper()}) đang chạy",
            camera_code=camera_code,
        )
        return self.get_status()

    def stop(self, next_mode: Optional[str] = None) -> Dict[str, Any]:
        """Dừng luồng AI hiện tại, xóa buffer khung hình cũ để không bị lẫn giữa các chức năng."""
        with self._lock:
            old_stop = self._stop_event
            old_thread = self._worker_thread
            self._current_run_id = ""
        old_stop.set()
        self._pause_event.clear()
        if old_thread and old_thread.is_alive():
            old_thread.join(timeout=2.5)
        with self._lock:
            self.running = False
            self.paused = False
            self._latest_jpeg = None
            self._frame_seq += 1
            self._active_flow_counter = None
            self.frame_idx = 0
            self.total_frames = 0
            self.progress_percent = 0.0
            if next_mode:
                self.mode = next_mode
                self.telemetry["mode"] = next_mode
            self.telemetry.update({
                "running": False,
                "paused": False,
                "loading_model": False,
                "status_text": "Sẵn sàng",
                "frame_idx": 0,
                "total_frames": 0,
                "progress_percent": 0.0,
            })
        return self.get_status()

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "running": self.running,
                "paused": self.paused,
                "loop_video": self.loop_video,
                "skip_frames": self.skip_frames,
                "mode": self.mode,
                "camera_code": self.camera_code,
                "source": self.source,
                "source_kind": self.source_kind,
                "fps": round(self.fps, 1),
                "frame_idx": self.frame_idx,
                "total_frames": self.total_frames,
                "progress_percent": round(self.progress_percent, 1),
                "overlays": self.overlays.model_dump(),
            }

    def get_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "telemetry": dict(self.telemetry),
                "overlays": self.overlays.model_dump(),
                "events": list(self.live_events)[:15],
                "last_error": self.last_error,
            }

    # -------------------- INTERNAL AI WORKER --------------------

    def _wait_if_paused(self, stop_ev: Optional[threading.Event] = None) -> bool:
        """Chặn nhẹ luồng worker khi người dùng bấm Pause; trả về True nếu nhận lệnh Stop."""
        ev = stop_ev or self._stop_event
        while self._pause_event.is_set():
            if ev.is_set():
                return True
            time.sleep(0.1)
        return ev.is_set()

    def _resolve_runtime_source(self) -> str:
        """Nếu là link YouTube/YouTube Live, trích xuất trước direct stream URL giới hạn 720p."""
        if is_youtube_url(self.source):
            direct_url, _is_live = resolve_youtube_stream_url(
                self.source, max_height=self.youtube_max_height
            )
            return direct_url
        return self.source

    def _encode_frame(self, frame: np.ndarray) -> bytes:
        # Giảm nhẹ độ phân giải MJPEG nếu khung hình quá lớn (VD: 4K) để tiết kiệm băng thông React/Electron
        h, w = frame.shape[:2]
        if w > 1280:
            scale = 1280.0 / w
            frame = cv2.resize(frame, (1280, int(h * scale)), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 78])
        return buf.tobytes() if ok else b""

    def _build_standby_frame(self, title: str = "") -> bytes:
        """Khung hình chờ nền tối sạch sẽ (không vẽ chữ OpenCV lệch/lỗi font giữa màn hình)."""
        _ = title
        canvas = np.full((540, 960, 3), (11, 11, 16), dtype=np.uint8)
        return self._encode_frame(canvas)

    def _update_progress(self, stream_obj: Any, idx: int) -> None:
        total = int(getattr(stream_obj, "total_frames", 0) or 0)
        pct = min(100.0, round((idx / total) * 100.0, 1)) if total > 0 else 0.0
        self.total_frames = total
        self.progress_percent = pct
        self.telemetry["total_frames"] = total
        self.telemetry["progress_percent"] = pct
        self.telemetry["loading_model"] = False
        self.telemetry["status_text"] = "Đang nhận diện trực tiếp"

    def _run_loop(self, run_id: str, stop_ev: threading.Event) -> None:
        try:
            runtime_source = self._resolve_runtime_source()
            # Vòng lặp tự phát lại (Loop) cho Video cục bộ nếu loop_video=True
            while not stop_ev.is_set():
                if self.mode == "overview":
                    self._run_overview_pipeline(runtime_source, stop_ev)
                elif self.mode == "traffic_flow":
                    self._run_flow_pipeline(runtime_source, stop_ev)
                elif self.mode == "violations":
                    self._run_violations_pipeline(runtime_source, stop_ev)
                elif self.mode == "accident_sos":
                    self._run_accident_pipeline(runtime_source, stop_ev)

                if not self.loop_video or stop_ev.is_set():
                    break
                logger.info("Looping local video '%s'...", self.source)
                time.sleep(0.2)
        except Exception as exc:
            logger.exception("AI Stream loop crashed (%s): %s", self.mode, exc)
            with self._lock:
                if self._current_run_id == run_id:
                    self.last_error = str(exc)
        finally:
            # CHỈ cập nhật trạng thái dừng nếu đúng là phiên chạy hiện tại (tránh luồng cũ tắt nhầm video mới)
            with self._lock:
                if self._current_run_id == run_id:
                    self.running = False
                    self.paused = False
                    self._frame_seq += 1
                    self.telemetry["running"] = False
                    self.telemetry["paused"] = False
                    self.telemetry["loading_model"] = False

    def _run_overview_pipeline(self, runtime_source: str, stop_ev: threading.Event) -> None:
        """Chạy độc lập tầng Base Stream (VehicleDetector + ByteTrack VehicleTracker) cho tab Tổng quan."""
        from core.detection.tracker import VehicleTracker
        from core.detection.vehicle_detect import VehicleDetector
        from utils.config import ROI_CONFIG_FILE, SAMPLE_VIDEO_HIGHWAY, SAMPLE_VIDEO_VEHICLES
        from utils.roi_selector import load_roi_from_file
        from utils.video_stream import VideoStream, is_live_stream, resolve_video_source
        from utils.visualizer import Visualizer

        fallback_vid = SAMPLE_VIDEO_HIGHWAY if os.path.exists(SAMPLE_VIDEO_HIGHWAY) else SAMPLE_VIDEO_VEHICLES
        resolved_src = resolve_video_source(runtime_source or None, fallback=fallback_vid)
        live_mode = is_live_stream(resolved_src)

        stream = VideoStream(
            resolved_src,
            reconnect=live_mode,
            threaded=(self.source_kind != "video") and live_mode,
        )
        saved_zones = load_roi_from_file(
            ROI_CONFIG_FILE,
            target_size=(stream.width, stream.height),
            video_source=self.source or resolved_src,
        )
        detector = VehicleDetector(conf_threshold=self.conf_threshold)
        if saved_zones:
            detector.set_roi_zones(saved_zones)
        tracker = VehicleTracker()
        visualizer = Visualizer()

        prev_t = time.time()
        try:
            for idx, frame in stream.iter_frames(skip_frames=self.skip_frames):
                if self._wait_if_paused(stop_ev):
                    break

                detections, _ = detector.track(frame)
                vehicles = tracker.update(detections, frame_idx=idx)

                # Tôn trọng trực tiếp 3 công tắc Overlay từ Left Sidebar
                with self._lock:
                    ov = self.overlays

                annotated = frame.copy()
                if ov.show_roi_stopline and saved_zones:
                    for z in saved_zones:
                        pts = z.get("points")
                        if pts is not None and len(pts) >= 3:
                            poly = np.array(pts, dtype=np.int32)
                            cv2.polylines(annotated, [poly], True, (255, 229, 0), 2)
                if ov.show_bbox or ov.show_track_id:
                    for v in vehicles:
                        x1, y1, x2, y2 = [int(c) for c in v.bbox]
                        if ov.show_bbox:
                            cv2.rectangle(annotated, (x1, y1), (x2, y2), (255, 229, 0), 2)
                        if ov.show_track_id:
                            lbl = f"{v.class_name} #{v.track_id}"
                            cv2.putText(
                                annotated,
                                lbl,
                                (x1, max(16, y1 - 6)),
                                cv2.FONT_HERSHEY_SIMPLEX,
                                0.55,
                                (37, 255, 225),
                                2,
                                cv2.LINE_AA,
                            )

                now_t = time.time()
                curr_fps = 1.0 / max(1e-4, now_t - prev_t)
                prev_t = now_t

                counts = {"motorcycle": 0, "car": 0, "bus": 0, "truck": 0, "bicycle": 0}
                for v in vehicles:
                    if v.class_name in counts:
                        counts[v.class_name] += 1

                jpeg = self._encode_frame(annotated)
                with self._lock:
                    if stop_ev.is_set():
                        break
                    if jpeg:
                        self._latest_jpeg = jpeg
                        self._frame_seq += 1
                    self.fps = curr_fps
                    self.frame_idx = idx
                    self._update_progress(stream, idx)
                    self.telemetry.update({
                        "fps": round(curr_fps, 1),
                        "frame_idx": idx,
                        "active_vehicles": len(vehicles),
                        "total_flow": len(tracker.tracked_vehicles) if hasattr(tracker, "tracked_vehicles") else len(vehicles),
                        "vehicle_counts": counts,
                    })
        finally:
            stream.release()
            del visualizer

    def _run_flow_pipeline(self, runtime_source: str, stop_ev: threading.Event) -> None:
        from core.analytics.flow_counter import stream_flow_counter

        use_threaded = self.source_kind != "video"
        flow_snap_dir = os.path.join(str(settings.UPLOAD_DIR), "..", "flow_snapshots")
        os.makedirs(flow_snap_dir, exist_ok=True)
        prev_tg_flow_level = "CLEAR"
        last_tg_flow_ts = 0.0
        heavy_alert_lock_until = 0.0  # Khi chạm ngưỡng HEAVY: gửi 1 lần rồi khóa im lặng 60 giây (1 phút)

        gen = stream_flow_counter(
            source=runtime_source or None,
            roi_source=self.source or runtime_source or None,
            conf_threshold=self.conf_threshold,
            medium_threshold=self.medium_threshold,
            heavy_threshold=self.heavy_threshold,
            window_seconds=float(self.window_seconds),
            confirm_hold_seconds=float(self.confirm_hold_seconds),
            pcu_weights=dict(self.pcu_weights),
            skip_frames=self.skip_frames,
            threaded=use_threaded,
        )
        for item in gen:
            if self._wait_if_paused(stop_ev):
                break
            frame = item.get("frame")
            report = item.get("report") or {}
            fps = float(item.get("fps") or 30.0)
            idx = int(item.get("frame_idx") or 0)
            self._active_flow_counter = item.get("flow_counter")

            zones = report.get("zones") or {}
            total_flow = 0
            active_occ = 0
            density_level = "CLEAR"
            level_rank = {"CLEAR": 0, "MODERATE": 1, "HEAVY": 2}

            zones_density = []
            congested_lanes: list[str] = []
            moderate_lanes: list[str] = []
            max_lane_pcu = 0.0
            total_pcu = 0.0
            for z_id, z in zones.items():
                z_flow = int(z.get("total_flow", 0))
                z_win = int(z.get("window_total", 0))
                z_occ = int(z.get("active_occupancy", 0))
                z_pcu = float(z.get("pcu_score", 0.0))
                z_reason = str(z.get("congestion_reason", "Lưu thông thông thoáng"))
                lvl = z.get("density_level", "CLEAR")
                total_flow += z_flow
                active_occ += z_occ
                total_pcu += z_pcu
                if z_pcu > max_lane_pcu:
                    max_lane_pcu = z_pcu
                if lvl == "HEAVY":
                    congested_lanes.append(str(z.get("name", z_id)))
                elif lvl == "MODERATE":
                    moderate_lanes.append(str(z.get("name", z_id)))
                if level_rank.get(lvl, 0) > level_rank.get(density_level, 0):
                    density_level = lvl
                zones_density.append({
                    "zone_id": str(z_id),
                    "name": str(z.get("name", z_id)),
                    "active_occupancy": z_occ,
                    "window_total": z_win,
                    "total_flow": z_flow,
                    "pcu_score": round(z_pcu, 1),
                    "congestion_reason": z_reason,
                    "density_level": lvl,
                    "density_label": DENSITY_VI_LABELS.get(lvl, "Thông thoáng"),
                    "occupancy_percent": min(100.0, round((z_pcu / max(1.0, float(self.heavy_threshold))) * 100.0, 1)),
                })

            # Lấy trực tiếp bộ đếm đã khử trùng theo track_id trên toàn đoạn đường (khớp 1-1 với model detect)
            global_by_cls = report.get("global_window_by_class") or {}
            class_totals = {
                "motorcycle": int(global_by_cls.get("motorcycle", 0)),
                "car": int(global_by_cls.get("car", 0)),
                "bus": int(global_by_cls.get("bus", 0)),
                "truck": int(global_by_cls.get("truck", 0)),
                "bicycle": 0,
            }
            window_total = int(report.get("global_window_total", sum(class_totals.values())))

            occ_pct = min(100.0, round((max_lane_pcu / max(1.0, float(self.heavy_threshold))) * 100.0, 1))

            # Tự động đẩy thông báo theo từng làn & gửi Telegram kèm ảnh đoạn đường:
            # - Khi chạm ngưỡng cao nhất HEAVY ("Mật độ xe cực kì cao"): gửi 1 lần rồi KHÓA IM LẶNG đúng 60 giây (1 phút),
            #   không gửi thêm bất kỳ cảnh báo lưu lượng nào (cả Tổng quan & Telegram) dù lưu lượng có thay đổi trong 1 phút đó.
            # - Ở mức MODERATE ("Mật độ xe cao", khi không trong thời gian khóa 1 phút của HEAVY):
            #   gửi ngay khi chuyển ngưỡng và nhắc lại sau mỗi 30 giây kèm ảnh mới nhất.
            now_alert_ts = time.time()
            in_heavy_cooldown = now_alert_ts < heavy_alert_lock_until

            if not in_heavy_cooldown:
                if congested_lanes:
                    # Kích hoạt khóa 60 giây (1 phút) cho toàn bộ cảnh báo lưu lượng
                    heavy_alert_lock_until = now_alert_ts + 60.0
                    self._last_congestion_alert_ts = now_alert_ts
                    lanes_str = ", ".join(congested_lanes)
                    self.push_event(
                        event_type="CONGESTION_ALERT",
                        severity="danger",
                        title=f"Mật độ xe cực kì cao tại {lanes_str}",
                        description=f"Trọng số quy đổi {max_lane_pcu:.1f} / {self.heavy_threshold} PCU ({window_total} xe/{self.window_seconds}s)",
                        camera_code=self.camera_code,
                    )
                    if should_notify_telegram("congestion"):
                        last_tg_flow_ts = now_alert_ts
                        prev_tg_flow_level = "HEAVY"
                        snap_path = None
                        if frame is not None:
                            try:
                                ok_enc, enc_buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
                                if ok_enc:
                                    snap_path = os.path.abspath(
                                        os.path.join(flow_snap_dir, f"flow_heavy_{int(now_alert_ts)}.jpg")
                                    )
                                    with open(snap_path, "wb") as f_snap:
                                        f_snap.write(enc_buf.tobytes())
                            except Exception:
                                snap_path = None

                        tg_msg = format_congestion_alert(
                            level_label="Mật độ xe cực kì cao",
                            lanes=lanes_str or "Toàn tuyến",
                            location_name=self.location_name,
                            pcu_score=max_lane_pcu,
                            threshold=self.heavy_threshold,
                            vehicle_count=window_total,
                            window_seconds=self.window_seconds,
                        )
                        dispatch_async_task(task_dispatch_telegram_alert, None, None, tg_msg, snap_path, "TELEGRAM_FLOW")
                    else:
                        prev_tg_flow_level = "HEAVY"
                elif moderate_lanes:
                    if (now_alert_ts - getattr(self, "_last_moderate_alert_ts", 0.0)) >= 15.0:
                        self._last_moderate_alert_ts = now_alert_ts
                        lanes_str = ", ".join(moderate_lanes)
                        self.push_event(
                            event_type="HIGH_DENSITY_ALERT",
                            severity="warning",
                            title=f"Mật độ xe cao tại {lanes_str}",
                            description=f"Trọng số quy đổi {max_lane_pcu:.1f} / {self.medium_threshold} PCU ({window_total} xe/{self.window_seconds}s)",
                            camera_code=self.camera_code,
                        )

                    level_changed = density_level != prev_tg_flow_level
                    hold_interval_reached = (now_alert_ts - last_tg_flow_ts) >= 30.0
                    if (level_changed or hold_interval_reached) and should_notify_telegram("congestion"):
                        last_tg_flow_ts = now_alert_ts
                        prev_tg_flow_level = "MODERATE"
                        snap_path = None
                        if frame is not None:
                            try:
                                ok_enc, enc_buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
                                if ok_enc:
                                    snap_path = os.path.abspath(
                                        os.path.join(flow_snap_dir, f"flow_moderate_{int(now_alert_ts)}.jpg")
                                    )
                                    with open(snap_path, "wb") as f_snap:
                                        f_snap.write(enc_buf.tobytes())
                            except Exception:
                                snap_path = None

                        tg_msg = format_congestion_alert(
                            level_label="Mật độ xe cao",
                            lanes=", ".join(moderate_lanes) or "Toàn tuyến",
                            location_name=self.location_name,
                            pcu_score=max_lane_pcu,
                            threshold=self.medium_threshold,
                            vehicle_count=window_total,
                            window_seconds=self.window_seconds,
                        )
                        dispatch_async_task(task_dispatch_telegram_alert, None, None, tg_msg, snap_path, "TELEGRAM_FLOW")
                    else:
                        prev_tg_flow_level = "MODERATE"
                else:
                    prev_tg_flow_level = "CLEAR"

            jpeg = self._encode_frame(frame) if frame is not None else None
            with self._lock:
                if stop_ev.is_set():
                    break
                if jpeg:
                    self._latest_jpeg = jpeg
                    self._frame_seq += 1
                self.fps = fps
                self.frame_idx = idx
                self._update_progress(item.get("stream"), idx)
                self.telemetry.update({
                    "fps": round(fps, 1),
                    "frame_idx": idx,
                    "density_level": density_level,
                    "density_label": DENSITY_VI_LABELS.get(density_level, "Thông thoáng"),
                    "occupancy_percent": occ_pct,
                    "active_vehicles": active_occ,
                    "window_total": window_total,
                    "pcu_total": round(total_pcu, 1),
                    "window_seconds": self.window_seconds,
                    "confirm_hold_seconds": self.confirm_hold_seconds,
                    "pcu_weights": dict(self.pcu_weights),
                    "total_flow": total_flow,
                    "medium_threshold": self.medium_threshold,
                    "heavy_threshold": self.heavy_threshold,
                    "zones_density": zones_density,
                    "vehicle_counts": class_totals,
                })

            now_ts = time.time()
            if now_ts - self._last_metric_save_ts >= 60.0:
                self._last_metric_save_ts = now_ts
                self._record_traffic_metric(total_flow, class_totals, occ_pct, 0.0, density_level)

    def _run_violations_pipeline(self, runtime_source: str, stop_ev: threading.Event) -> None:
        from core.event_handlers.license_plate_detector.red_light_violation import (
            load_red_light_config,
            stream_red_light_violation,
        )

        # Tự động tôn trọng cờ allow_right_turn đã lưu từ giao diện Vẽ Vạch Đèn Đỏ (dùng self.source gốc để khớp YouTube ROI ID)
        roi_key = self.source or runtime_source
        saved_rl = load_red_light_config(roi_key) if roi_key else None
        effective_right_turn = bool(
            self.allow_right_turn or (saved_rl and saved_rl.get("allow_right_turn"))
        )

        use_threaded = self.source_kind != "video"
        final_violators: Dict[int, Dict[str, Any]] = {}
        final_exempted: set[int] = set()
        gen = stream_red_light_violation(
            source=runtime_source or None,
            roi_source=roi_key or None,
            allow_right_turn=effective_right_turn,
            draw_line=False,
            skip_frames=self.skip_frames,
            threaded=use_threaded,
        )
        for item in gen:
            if self._wait_if_paused(stop_ev):
                break
            frame = item.get("frame")
            idx = int(item.get("frame_idx") or 0)
            curr_fps = float(item.get("fps") or self.fps or 30.0)
            light_obj = item.get("light")
            if isinstance(light_obj, dict):
                light_state = str(light_obj.get("state") or "UNKNOWN").upper()
            else:
                light_state = str(item.get("light_state") or "UNKNOWN").upper()
            new_viols = item.get("new_violations") or []
            updated_viols = item.get("updated_violations") or []
            revoked_tids = item.get("revoked_track_ids") or []
            exempted_tids = set(item.get("exempted_right_turn") or [])
            final_exempted.update(exempted_tids)
            all_v_map = item.get("violations")
            if isinstance(all_v_map, dict):
                final_violators = {int(k): dict(v) for k, v in all_v_map.items()}
            for r_tid in revoked_tids:
                final_violators.pop(int(r_tid), None)
                final_exempted.add(int(r_tid))

            jpeg = self._encode_frame(frame) if frame is not None else None
            with self._lock:
                if stop_ev.is_set():
                    break
                if jpeg:
                    self._latest_jpeg = jpeg
                    self._frame_seq += 1
                self.fps = curr_fps
                self.frame_idx = idx
                self._update_progress(item.get("stream"), idx)
                self.telemetry.update({
                    "fps": round(curr_fps, 1),
                    "frame_idx": idx,
                    "light_state": light_state,
                })

            if revoked_tids:
                db = SessionLocal()
                try:
                    deleted = (
                        db.query(Violation)
                        .filter(Violation.track_id.in_([int(t) for t in revoked_tids]))
                        .delete(synchronize_session=False)
                    )
                    db.commit()
                    if deleted:
                        logger.info("Revoked %d red-light violation(s) entering exempt zone: %s", deleted, revoked_tids)
                finally:
                    db.close()

            if updated_viols:
                db = SessionLocal()
                try:
                    for uv in updated_viols:
                        u_tid = uv.get("track_id")
                        u_plate = uv.get("license_number")
                        u_score = float(uv.get("license_score") or 0.0)
                        if u_tid is not None and u_plate:
                            row = (
                                db.query(Violation)
                                .filter(Violation.track_id == int(u_tid))
                                .order_by(Violation.id.desc())
                                .first()
                            )
                            if row:
                                row.license_plate = u_plate
                                row.ocr_confidence = round(u_score, 4)
                    db.commit()
                finally:
                    db.close()

            if new_viols:
                # Chỉ đồng bộ DB & UI Live Event; KHÔNG gửi Telegram ngay giữa video (chờ video chốt danh sách vi phạm cuối cùng)
                valid_new_viols = [
                    v for v in new_viols
                    if v.get("track_id") not in exempted_tids and v.get("track_id") not in revoked_tids
                ]
                if valid_new_viols:
                    db = SessionLocal()
                    try:
                        sync_violations_from_csv(db)
                    finally:
                        db.close()
                for v in valid_new_viols:
                    plate = v.get("license_number") or "Đang nhận diện"
                    v_type = str(v.get("vehicle_type") or "vehicle")
                    ocr_score = float(v.get("license_score") or 0.0)
                    self.push_event(
                        event_type="RED_LIGHT_VIOLATION",
                        severity="danger",
                        title=f"Vượt đèn đỏ · {plate}",
                        description=f"Loại xe: {v_type} · OCR {round(ocr_score * 100, 1)}%",
                        license_plate=plate,
                    )

        # SAU KHI VIDEO XỬ LÝ & CHỐT XONG DANH SÁCH XE VI PHẠM THỰC SỰ (đã loại sạch xe vùng cho vượt & chốt biển số nét nhất)
        # mới gửi thông báo Telegram (mỗi xe vi phạm chỉ gửi 1 lần kể cả khi video tự lặp lại)
        if not stop_ev.is_set() and should_notify_telegram("violations"):
            # Đồng bộ lần cuối CSV -> SQLite sau khi generator kết thúc
            db = SessionLocal()
            try:
                sync_violations_from_csv(db)
            finally:
                db.close()

            for tid, v in final_violators.items():
                if tid in final_exempted or tid in self._tg_sent_violator_tids:
                    continue
                self._tg_sent_violator_tids.add(tid)
                plate = v.get("license_number") or "UNREAD"
                v_type = str(v.get("vehicle_type") or "vehicle")
                ocr_score = float(v.get("license_score") or 0.0)
                snap = v.get("snapshot_path")
                tg_v_msg = format_violation_alert(
                    license_plate=plate,
                    vehicle_type=v_type,
                    ocr_confidence=ocr_score,
                    location_name=self.location_name,
                )
                dispatch_async_task(
                    task_dispatch_telegram_alert,
                    None,
                    None,
                    tg_v_msg,
                    snap if snap and os.path.exists(str(snap)) else None,
                    "TELEGRAM_VIOLATION",
                )

    def _run_accident_pipeline(self, runtime_source: str, stop_ev: threading.Event) -> None:
        from core.event_handlers.accident_check.accident_check import stream_accident_detection

        use_threaded = self.source_kind != "video"
        gen = stream_accident_detection(
            video_source=runtime_source or None,
            roi_source=self.source or runtime_source or None,
            conf_threshold=max(0.35, min(0.50, self.conf_threshold if self.conf_threshold >= 0.35 else 0.50)),
            draw_roi=False,
            skip_frames=self.skip_frames,
            threaded=use_threaded,
        )
        prev_t = time.time()
        # Gom toàn bộ các khung hình trong cùng 1 vụ va chạm để chọn ĐÚNG khung hình có độ tin cậy tai nạn CAO NHẤT rồi mới gửi Telegram
        pending_acc_active = False
        pending_acc_start_ts = 0.0
        pending_acc_last_seen_ts = 0.0
        best_acc_conf = 0.0
        best_acc_frame_idx = -1
        best_acc_frame: Optional[np.ndarray] = None

        def _flush_best_accident() -> None:
            nonlocal pending_acc_active, best_acc_conf, best_acc_frame_idx, best_acc_frame
            if not pending_acc_active:
                return
            snap_path = None
            if best_acc_frame is not None:
                try:
                    os.makedirs(settings.ACCIDENT_EVIDENCE_DIR, exist_ok=True)
                    fname = f"accident_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}_f{best_acc_frame_idx}.jpg"
                    snap_path = os.path.join(settings.ACCIDENT_EVIDENCE_DIR, fname)
                    ok_enc, enc_buf = cv2.imencode(".jpg", best_acc_frame, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
                    if ok_enc:
                        with open(snap_path, "wb") as f_acc:
                            f_acc.write(enc_buf.tobytes())
                    else:
                        snap_path = None
                except Exception:
                    snap_path = None

            logger.info(
                "[ACCIDENT PEAK] Dispatching highest-confidence frame #%d (conf=%.4f) -> %s",
                best_acc_frame_idx,
                best_acc_conf,
                snap_path,
            )
            self._last_accident_trigger_ts = time.time()
            self._create_accident_incident(conf=best_acc_conf, snapshot_path=snap_path)
            pending_acc_active = False
            best_acc_conf = 0.0
            best_acc_frame_idx = -1
            best_acc_frame = None

        for item in gen:
            if self._wait_if_paused(stop_ev):
                break
            frame = item.get("frame")
            res = item.get("result") or {}
            idx = int(item.get("frame_idx") or 0)
            is_acc = bool(res.get("is_accident", False))
            conf = float(res.get("max_confidence", res.get("confidence", 0.0)))

            now_t = time.time()
            curr_fps = 1.0 / max(1e-4, now_t - prev_t)
            prev_t = now_t

            jpeg = self._encode_frame(frame) if frame is not None else None
            with self._lock:
                if stop_ev.is_set():
                    break
                if jpeg:
                    self._latest_jpeg = jpeg
                    self._frame_seq += 1
                self.fps = curr_fps
                self.frame_idx = idx
                self._update_progress(item.get("stream"), idx)
                self.telemetry.update({
                    "fps": round(curr_fps, 1),
                    "frame_idx": idx,
                    "accident_active": is_acc,
                    "accident_confidence": round(conf, 4),
                })

            now_ts = time.time()
            if is_acc:
                if not pending_acc_active:
                    if (now_ts - self._last_accident_trigger_ts) > 30.0:
                        pending_acc_active = True
                        pending_acc_start_ts = now_ts
                        pending_acc_last_seen_ts = now_ts
                        best_acc_conf = conf
                        best_acc_frame_idx = idx
                        best_acc_frame = frame.copy() if frame is not None else None
                else:
                    pending_acc_last_seen_ts = now_ts
                    if conf > best_acc_conf and frame is not None:
                        best_acc_conf = conf
                        best_acc_frame_idx = idx
                        best_acc_frame = frame.copy()

            # Chốt & gửi đúng khung hình có độ tin cậy cao nhất:
            # - Với video cục bộ: chờ vụ va chạm kết thúc (>= 2.5s không còn frame tai nạn) hoặc chờ hết video để đảm bảo lấy đúng đỉnh cao nhất.
            # - Với camera live / YouTube Live: chờ kết thúc (>= 2.5s) hoặc tối đa 8.0s để không trễ cảnh báo.
            if pending_acc_active:
                gap_ended = (not is_acc) and ((now_ts - pending_acc_last_seen_ts) >= 2.5)
                live_window_done = (self.source_kind != "video") and ((now_ts - pending_acc_start_ts) >= 8.0)
                if gap_ended or live_window_done:
                    _flush_best_accident()

        # Khi video kết thúc -> chốt gửi khung hình có độ tin cậy tai nạn cao nhất của cả vụ va chạm
        if not stop_ev.is_set() and pending_acc_active:
            _flush_best_accident()

    def _record_traffic_metric(
        self,
        total_flow: int,
        counts: Dict[str, int],
        occ_pct: float,
        avg_speed: float,
        density_level: str,
    ) -> None:
        db = SessionLocal()
        try:
            db.add(
                TrafficMetric(
                    camera_code=self.camera_code,
                    zone_id="zone_1",
                    bucket_label=datetime.utcnow().strftime("%H:%M"),
                    total_vehicles=total_flow,
                    motorcycles=counts.get("motorcycle", 0),
                    cars=counts.get("car", 0),
                    buses=counts.get("bus", 0),
                    trucks=counts.get("truck", 0),
                    occupancy_percent=occ_pct,
                    avg_speed_kmh=avg_speed,
                    density_level=density_level,
                )
            )
            db.commit()
        finally:
            db.close()

    def _create_accident_incident(self, conf: float, snapshot_path: Optional[str]) -> None:
        loc_name = self.location_name or "Chưa cập nhật địa chỉ"
        db = SessionLocal()
        try:
            inc = AccidentIncident(
                camera_code=self.camera_code,
                location_name=loc_name,
                gps_lat=21.0285,
                gps_lng=105.8542,
                severity_level=1,
                confidence=round(conf, 4),
                snapshot_path=snapshot_path,
                status="active",
                countdown_seconds=0,
            )
            db.add(inc)
            db.commit()
            db.refresh(inc)
            inc_id = inc.id
        finally:
            db.close()

        self.push_event(
            event_type="ACCIDENT_CONFIRMED",
            severity="danger",
            title=f"Phát hiện tai nạn · {loc_name}",
            description=f"Độ tin cậy {round(conf * 100, 1)}% — Đã gửi cảnh báo Telegram",
        )
        if should_notify_telegram("accidents"):
            dispatch_async_task(
                task_dispatch_telegram_alert,
                None,
                inc_id,
                format_accident_alert(loc_name, conf),
                snapshot_path,
                "TELEGRAM_CSGT",
            )

    # -------------------- MJPEG & FRAME GENERATORS --------------------

    def get_current_jpeg_with_seq(self) -> tuple[int, bytes]:
        """Trả về (frame_seq, jpeg_bytes) để WebSocket /ws/video chỉ gửi khi có khung hình mới."""
        with self._lock:
            seq = self._frame_seq
        return seq, self.get_current_jpeg()

    def get_current_jpeg(self) -> bytes:
        """Lấy frame JPEG mới nhất (hoặc frame Loading/Standby tương ứng trạng thái hiện tại)."""
        mode_titles = {
            "overview": "TONG QUAN (BASE DETECTION + BYTETRACK)",
            "traffic_flow": "LUU LUONG & UN TAC (POLYGON ROI)",
            "violations": "VI PHAM DEN DO & BIEN SO (PADDLEOCR)",
            "accident_sos": "TAI NAN & PHAN HOI KHAN CAP (SOS)",
        }
        with self._lock:
            curr_mode = self.mode
            if self.running and self._latest_jpeg:
                return self._latest_jpeg
            is_loading = self.running and not self._latest_jpeg

        if is_loading:
            return self._build_standby_frame(f"DANG NAP MODEL AI — {curr_mode.upper()}...")
        return self._build_standby_frame(f"STANDBY — {mode_titles.get(curr_mode, curr_mode.upper())}")

    async def mjpeg_async_generator(self, request: Any = None) -> AsyncGenerator[bytes, None]:
        """
        Async MJPEG generator có đầy đủ Content-Length header cho từng frame,
        không chặn event loop và tự ngắt sạch khi client đóng kết nối.
        """
        while True:
            if request is not None and await request.is_disconnected():
                break
            frame_bytes = self.get_current_jpeg()
            header = (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n"
                + f"Content-Length: {len(frame_bytes)}\r\n\r\n".encode("ascii")
            )
            yield header + frame_bytes + b"\r\n"
            await asyncio.sleep(0.033)


stream_manager = StreamManager()
