"""
Module trực quan hóa kết quả (Visualizer):
- Vẽ Bounding Box, Track ID, nhãn loại phương tiện và độ tin cậy.
- Hiển thị hướng di chuyển (direction) và vận tốc tương đối.
- Vẽ vệt quỹ đạo di chuyển (trajectory trail) mượt mà cho từng phương tiện.
- Hiển thị bảng điều khiển (HUD / Dashboard) thống kê số lượng xe theo thời gian thực và FPS.
- Hỗ trợ vẽ vạch tripwire và vùng kiểm soát (Zone) phục vụ phân tích lưu lượng giao thông.
"""

from typing import Any, Dict, List, Optional, Tuple, Union
import cv2
import numpy as np

from utils.config import VEHICLE_COLORS


class Visualizer:
    """Công cụ vẽ và hiển thị trực quan các thông tin phát hiện, theo dõi và luồng xe."""

    def __init__(
        self,
        color_map: Optional[Dict[str, Tuple[int, int, int]]] = None,
        draw_trajectory: bool = True,
        max_trajectory_points: int = 25,
    ):
        """
        Khởi tạo Visualizer.

        :param color_map: Bảng màu theo tên class BGR (None = dùng mặc định từ config).
        :param draw_trajectory: Có vẽ vệt di chuyển (quỹ đạo) hay không.
        :param max_trajectory_points: Độ dài tối đa của vệt quỹ đạo hiển thị.
        """
        self.color_map = color_map or VEHICLE_COLORS
        self.draw_trajectory = draw_trajectory
        self.max_trajectory_points = max_trajectory_points

    def get_color(self, class_name: str) -> Tuple[int, int, int]:
        """Lấy mã màu BGR cho class name."""
        return self.color_map.get(class_name.lower(), self.color_map.get("default", (0, 255, 0)))

    def draw_vehicle(
        self,
        frame: np.ndarray,
        vehicle: Dict[str, Any],
        show_track_id: bool = True,
        show_confidence: bool = False,
        show_direction: bool = True,
        show_checking_status: bool = True,
        show_centroid: bool = True,
    ) -> np.ndarray:
        """
        Vẽ bounding box và thông tin của một phương tiện lên frame.

        :param frame: Khung hình BGR từ cv2.
        :param vehicle: Dict chứa thông tin phương tiện: bbox, class_name, confidence, track_id,...
        :param show_track_id: Có hiển thị ID phương tiện hay không.
        :param show_confidence: Có hiển thị % độ tự tin hay không.
        :param show_direction: Có hiển thị hướng di chuyển hay không.
        :param show_checking_status: Có hiển thị trạng thái đang check [CHK] hay không.
        :param show_centroid: Có vẽ chấm tâm phương tiện hay không.
        :return: Frame đã vẽ.
        """
        x1, y1, x2, y2 = [int(v) for v in vehicle["bbox"]]
        cls_name = vehicle.get("class_name", "vehicle")
        conf = vehicle.get("confidence", 0.0)
        track_id = vehicle.get("track_id", -1)
        direction = vehicle.get("direction", "")
        license_plate = vehicle.get("license_plate", None)
        is_confirmed = vehicle.get("is_confirmed", True)
        confirm_time_s = vehicle.get("confirm_time_s", 0.0)
        color = self.get_color(cls_name)

        # Nếu bật chế độ hiển thị checking và xe đang trong thời gian kiểm tra -> màu cam
        box_color = (0, 165, 255) if (show_checking_status and not is_confirmed) else color

        # Vẽ bounding box chính
        cv2.rectangle(frame, (x1, y1), (x2, y2), box_color, 2)

        # Vẽ tâm phương tiện (centroid)
        if show_centroid and "centroid" in vehicle:
            cx, cy = int(vehicle["centroid"][0]), int(vehicle["centroid"][1])
            cv2.circle(frame, (cx, cy), 4, box_color, -1)
            cv2.circle(frame, (cx, cy), 6, (255, 255, 255), 1)

        # Tạo nội dung nhãn hiển thị chính (ngắn gọn, tiếng Anh)
        label_parts = []
        if show_track_id and track_id >= 0:
            label_parts.append(f"#{track_id}")

        if show_checking_status and not is_confirmed:
            label_parts.append(f"{cls_name.upper()} [CHK {confirm_time_s:.1f}s]")
        else:
            label_parts.append(cls_name.upper())

        if show_confidence and conf > 0:
            label_parts.append(f"{int(conf * 100)}%")
        if show_direction and direction and direction not in ["Stationary", "Unknown"]:
            # Rút gọn hướng di chuyển
            dir_abbr = {
                "North": "N", "South": "S", "East": "E", "West": "W",
                "North-East": "NE", "North-West": "NW", "South-East": "SE", "South-West": "SW"
            }.get(direction, direction)
            label_parts.append(f"[{dir_abbr}]")

        label = " ".join(label_parts)

        # Vẽ header nhãn có nền màu
        font = cv2.FONT_HERSHEY_SIMPLEX
        font_scale = 0.48
        font_thickness = 1
        (label_w, label_h), baseline = cv2.getTextSize(label, font, font_scale, font_thickness)

        top_y = max(0, y1 - label_h - 8)
        # Nền nhãn
        cv2.rectangle(
            frame,
            (x1, top_y),
            (x1 + label_w + 8, top_y + label_h + 8),
            box_color,
            -1,
        )
        # Chữ nhãn
        cv2.putText(
            frame,
            label,
            (x1 + 4, top_y + label_h + 3),
            font,
            font_scale,
            (255, 255, 255),
            font_thickness,
            cv2.LINE_AA,
        )

        # Nếu đã có biển số từ OCR Trigger, vẽ biển số ngay phía trên
        if license_plate:
            plate_text = f"LP: {license_plate}"
            (pw, ph), _ = cv2.getTextSize(plate_text, font, 0.5, 2)
            plate_top = max(0, top_y - ph - 6)
            cv2.rectangle(frame, (x1, plate_top), (x1 + pw + 8, plate_top + ph + 6), (255, 255, 255), -1)
            cv2.rectangle(frame, (x1, plate_top), (x1 + pw + 8, plate_top + ph + 6), (0, 0, 0), 1)
            cv2.putText(frame, plate_text, (x1 + 4, plate_top + ph + 2), font, 0.5, (0, 0, 0), 2, cv2.LINE_AA)

        return frame

    def draw_trajectories(
        self,
        frame: np.ndarray,
        vehicles: List[Dict[str, Any]],
    ) -> np.ndarray:
        """
        Vẽ vệt quỹ đạo di chuyển (fading trajectory trail) cho toàn bộ xe trong frame.

        :param frame: Khung hình BGR.
        :param vehicles: Danh sách phương tiện có trường 'trajectory'.
        :return: Frame đã vẽ quỹ đạo.
        """
        if not self.draw_trajectory:
            return frame

        for veh in vehicles:
            trajectory = veh.get("trajectory", [])
            if len(trajectory) < 2:
                continue

            cls_name = veh.get("class_name", "default")
            color = self.get_color(cls_name)

            pts = trajectory[-self.max_trajectory_points:]
            num_pts = len(pts)

            for i in range(1, num_pts):
                pt1 = (int(pts[i - 1][0]), int(pts[i - 1][1]))
                pt2 = (int(pts[i][0]), int(pts[i][1]))
                # Tăng độ dày dần theo thời gian (điểm mới dày hơn điểm cũ)
                thickness = int(np.interp(i, [1, num_pts], [1, 3]))
                cv2.line(frame, pt1, pt2, color, thickness, cv2.LINE_AA)

        return frame

    def draw_dashboard(
        self,
        frame: np.ndarray,
        fps: float,
        stats: Dict[str, Any],
        active_count: int,
    ) -> np.ndarray:
        """
        Vẽ bảng điều khiển (HUD / Dashboard) hiển thị thống kê tổng quan ở góc trên bên trái.

        :param frame: Khung hình BGR.
        :param fps: Tốc độ xử lý khung hình hiện tại.
        :param stats: Thống kê từ VehicleTracker.get_statistics().
        :param active_count: Số xe đang hoạt động trong frame hiện tại.
        :return: Frame kèm dashboard.
        """
        total_unique = stats.get("total_unique_vehicles", 0)
        class_counts = stats.get("counts_by_class", {})
        checking_count = stats.get("checking_count", 0)
        active_confirmed = stats.get("active_confirmed", max(0, active_count - checking_count))

        # Kích thước bảng dashboard gọn gàng
        panel_w = 320
        panel_h = 120
        overlay = frame.copy()

        # Tạo background bán trong suốt màu đen
        cv2.rectangle(overlay, (15, 15), (15 + panel_w, 15 + panel_h), (20, 20, 20), -1)
        # Đường viền panel
        cv2.rectangle(overlay, (15, 15), (15 + panel_w, 15 + panel_h), (0, 200, 255), 2)
        cv2.addWeighted(overlay, 0.75, frame, 0.25, 0, frame)

        # Tiêu đề bảng ngắn gọn tiếng Anh
        font = cv2.FONT_HERSHEY_SIMPLEX
        cv2.putText(frame, "TRAFFIC MONITOR", (25, 38), font, 0.55, (0, 220, 255), 2, cv2.LINE_AA)

        # Dòng 1: FPS và Xe hiện tại
        active_str = f"FPS: {fps:.1f} | Active: {active_confirmed}"
        if checking_count > 0:
            active_str += f" (Chk: {checking_count})"
        cv2.putText(
            frame,
            active_str,
            (25, 62),
            font,
            0.46,
            (0, 255, 0),
            1,
            cv2.LINE_AA,
        )

        # Dòng 2: Tổng số xe tích lũy
        cv2.putText(
            frame,
            f"Total: {total_unique}",
            (25, 86),
            font,
            0.48,
            (255, 255, 255),
            1,
            cv2.LINE_AA,
        )

        # Dòng 3: Chi tiết các class
        breakdown_text = " | ".join(
            [f"{cls.capitalize()}: {count}" for cls, count in list(class_counts.items())[:4]]
        )
        if not breakdown_text:
            breakdown_text = "No detections"

        cv2.putText(
            frame,
            breakdown_text,
            (25, 110),
            font,
            0.42,
            (200, 200, 200),
            1,
            cv2.LINE_AA,
        )

        return frame

    def draw_tripwire(
        self,
        frame: np.ndarray,
        pt1: Tuple[int, int],
        pt2: Tuple[int, int],
        label: str = "Tripwire",
        in_count: int = 0,
        out_count: int = 0,
        color: Tuple[int, int, int] = (0, 255, 255),
    ) -> np.ndarray:
        """
        Vẽ vạch đếm xe (Tripwire) - chuẩn bị sẵn sàng cho module flow_counter.

        :param frame: Khung hình BGR.
        :param pt1: Điểm bắt đầu (x, y).
        :param pt2: Điểm kết thúc (x, y).
        :param label: Tên vạch phân luồng.
        :param in_count: Số xe đi vào.
        :param out_count: Số xe đi ra.
        :param color: Màu vạch BGR.
        :return: Frame đã vẽ vạch.
        """
        # Vẽ đường tripwire nét đứt hoặc nét liền sáng
        cv2.line(frame, pt1, pt2, color, 3, cv2.LINE_AA)

        # Điểm giữa đường để gắn nhãn
        mid_x = int((pt1[0] + pt2[0]) / 2)
        mid_y = int((pt1[1] + pt2[1]) / 2)

        info_text = f"{label} [IN: {in_count} | OUT: {out_count}]"
        cv2.putText(
            frame,
            info_text,
            (mid_x - 50, mid_y - 10),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            color,
            2,
            cv2.LINE_AA,
        )
        return frame

    def draw_flow_dashboard(
        self,
        frame: np.ndarray,
        fps: float,
        zone_reports: Dict[str, Any],
        total_active: int,
    ) -> np.ndarray:
        """
        Vẽ bảng điều khiển lưu lượng chuyên dụng hiển thị chi tiết theo từng đoạn đường (Zone).

        :param frame: Khung hình BGR
        :param fps: Tốc độ khung hình tức thời
        :param zone_reports: Dict lưu lượng từng zone từ FlowCounter.update()
        :param total_active: Tổng số xe đang chạy trên toàn tuyến
        :return: Frame kèm bảng điều khiển lưu lượng
        """
        num_zones = len(zone_reports)
        panel_w = 390
        panel_h = 84 + max(1, num_zones) * 38
        overlay = frame.copy()

        cv2.rectangle(overlay, (15, 15), (15 + panel_w, 15 + panel_h), (20, 20, 20), -1)
        cv2.rectangle(overlay, (15, 15), (15 + panel_w, 15 + panel_h), (0, 220, 255), 2)
        cv2.addWeighted(overlay, 0.78, frame, 0.22, 0, frame)

        font = cv2.FONT_HERSHEY_SIMPLEX
        cv2.putText(frame, "TRAFFIC FLOW & DENSITY", (25, 38), font, 0.52, (0, 240, 255), 2, cv2.LINE_AA)

        # Lấy thông tin ngưỡng từ zone đầu tiên (nếu có) để hiển thị trên HUD
        thresh_str = ""
        if zone_reports:
            first_z = next(iter(zone_reports.values()))
            th = first_z.get("thresholds")
            if th:
                thresh_str = f" | Mod>={th['medium']} Heavy>={th['heavy']}"

        cv2.putText(
            frame,
            f"FPS: {fps:.1f} | Active: {total_active}{thresh_str}",
            (25, 58),
            font,
            0.42,
            (0, 255, 0),
            1,
            cv2.LINE_AA,
        )

        y_offset = 86
        for zid, zdata in zone_reports.items():
            zname = zdata.get("name", zid)
            total = zdata.get("total_flow", 0)
            active = zdata.get("active_occupancy", 0)
            color = zdata.get("color", (0, 255, 255))
            by_class = zdata.get("by_class", {})
            density_level = zdata.get("density_level", "CLEAR")
            density_color = zdata.get("density_color", (0, 220, 0))

            class_summary = ", ".join([f"{k}:{v}" for k, v in list(by_class.items())[:3]])
            if not class_summary:
                class_summary = "None"

            # Vẽ ô màu chỉ thị cho zone
            cv2.rectangle(frame, (25, y_offset - 11), (36, y_offset), color, -1)
            zone_text = f"{zname}: {total} passed (Act: {active})"
            cv2.putText(
                frame,
                zone_text,
                (42, y_offset),
                font,
                0.44,
                (255, 255, 255),
                1,
                cv2.LINE_AA,
            )

            # Vẽ badge mức mật độ (CLEAR / MODERATE / HEAVY) ở góc phải cùng dòng
            (badge_w, badge_h), _ = cv2.getTextSize(density_level, font, 0.38, 1)
            badge_x = 15 + panel_w - badge_w - 16
            cv2.rectangle(
                frame,
                (badge_x - 4, y_offset - badge_h - 4),
                (badge_x + badge_w + 4, y_offset + 3),
                density_color,
                -1,
            )
            badge_txt_color = (0, 0, 0) if density_level in ("CLEAR", "MODERATE") else (255, 255, 255)
            cv2.putText(
                frame,
                density_level,
                (badge_x, y_offset - 1),
                font,
                0.38,
                badge_txt_color,
                1,
                cv2.LINE_AA,
            )

            cv2.putText(
                frame,
                f"[{class_summary}]",
                (42, y_offset + 15),
                font,
                0.36,
                (200, 200, 200),
                1,
                cv2.LINE_AA,
            )
            y_offset += 38

        return frame

    def draw_roi_grid(
        self,
        frame: np.ndarray,
        roi_polygon: np.ndarray,
        grid_step: int = 60,
        color: Tuple[int, int, int] = (0, 255, 255),
        alpha: float = 0.18,
        label: str = "ROI",
    ) -> np.ndarray:
        """
        Vẽ vùng nhận diện dạng lưới (Detection Grid Zone) trên mặt đường.

        :param frame: Khung hình BGR từ cv2.
        :param roi_polygon: Mảng numpy (N, 2) tọa độ các đỉnh polygon.
        :param grid_step: Khoảng cách giữa các đường kẻ lưới (pixels).
        :param color: Màu sắc đường lưới và viền (BGR).
        :param alpha: Độ trong suốt của nền vùng lưới (0.0 - 1.0).
        :param label: Nhãn hiển thị trên đỉnh vùng lưới.
        :return: Frame đã vẽ lưới.
        """
        if roi_polygon is None or len(roi_polygon) < 3:
            return frame

        poly = np.array(roi_polygon, dtype=np.int32)
        h, w = frame.shape[:2]

        # 1. Tạo mask cho vùng polygon
        mask = np.zeros((h, w), dtype=np.uint8)
        cv2.fillPoly(mask, [poly], 255)

        # 2. Tạo layer vẽ lưới
        grid_layer = frame.copy()

        # Tô màu nền nhẹ bên trong vùng polygon
        tint_color = (int(color[0] * 0.25), int(color[1] * 0.25), int(color[2] * 0.25))
        cv2.fillPoly(grid_layer, [poly], tint_color)

        # Vẽ các đường lưới ngang và dọc trong bounding box của polygon
        rx, ry, rw, rh = cv2.boundingRect(poly)
        grid_color = color

        # Các đường kẻ ngang
        for y_line in range(ry, ry + rh, max(20, grid_step)):
            cv2.line(grid_layer, (rx, y_line), (rx + rw, y_line), grid_color, 1, cv2.LINE_AA)

        # Các đường kẻ dọc
        for x_line in range(rx, rx + rw, max(20, grid_step)):
            cv2.line(grid_layer, (x_line, ry), (x_line, ry + rh), grid_color, 1, cv2.LINE_AA)

        # 3. Áp dụng mask để đường lưới chỉ xuất hiện BÊN TRONG polygon
        inv_mask = cv2.bitwise_not(mask)
        background = cv2.bitwise_and(frame, frame, mask=inv_mask)
        frame_inside = cv2.bitwise_and(frame, frame, mask=mask)
        grid_inside = cv2.bitwise_and(grid_layer, grid_layer, mask=mask)

        blended_inside = cv2.addWeighted(grid_inside, alpha, frame_inside, 1.0 - alpha, 0)
        frame[:] = cv2.add(background, blended_inside)

        # 4. Vẽ viền đa giác nổi bật bên ngoài
        cv2.polylines(frame, [poly], isClosed=True, color=color, thickness=2, lineType=cv2.LINE_AA)

        # 5. Vẽ các góc chốt (corner markers)
        for pt in poly:
            cv2.circle(frame, (int(pt[0]), int(pt[1])), 5, color, -1)
            cv2.circle(frame, (int(pt[0]), int(pt[1])), 8, (255, 255, 255), 1)

        # 6. Hiển thị nhãn trên đỉnh cao nhất của vùng lưới
        min_y_idx = int(np.argmin(poly[:, 1]))
        top_pt = poly[min_y_idx]
        label_x = max(10, int(top_pt[0]) - 100)
        label_y = max(25, int(top_pt[1]) - 10)

        (lbl_w, lbl_h), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
        cv2.rectangle(frame, (label_x, label_y - lbl_h - 4), (label_x + lbl_w + 8, label_y + 4), color, -1)
        cv2.putText(
            frame,
            label,
            (label_x + 4, label_y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (0, 0, 0),
            1,
            cv2.LINE_AA,
        )

        return frame

    def draw_accident_boxes(
        self,
        frame: np.ndarray,
        accident_boxes: List[Dict[str, Any]],
        only_percentage: bool = False,
        box_color: Tuple[int, int, int] = (0, 0, 255),
        show_confidence: bool = False,
    ) -> np.ndarray:
        """
        Vẽ khung phát hiện tai nạn trên các vùng xác định (ROI).
        Mặc định không hiển thị độ ngưỡng tin cậy (%) trên màn hình video.

        :param frame: Khung hình BGR.
        :param accident_boxes: Danh sách các dict phát hiện tai nạn có 'bbox' và 'confidence'.
        :param only_percentage: Nếu True và show_confidence=True, chỉ hiển thị con số % xác suất tai nạn.
        :param box_color: Màu khung cảnh báo tai nạn (mặc định Đỏ BGR: (0, 0, 255)).
        :param show_confidence: Có hiển thị độ tin cậy (%) lên màn hình hay không (mặc định: False).
        :return: Frame đã vẽ.
        """
        font = cv2.FONT_HERSHEY_SIMPLEX
        for item in accident_boxes:
            x1, y1, x2, y2 = [int(v) for v in item["bbox"]]
            conf = float(item.get("confidence", 0.0))
            pct_val = conf * 100.0

            # Vẽ khung viền cảnh báo tai nạn
            cv2.rectangle(frame, (x1, y1), (x2, y2), box_color, 3)

            # Nhãn hiển thị trên màn hình (mặc định bỏ phần hiện độ tin cậy %)
            if show_confidence:
                label = f"{pct_val:.1f}%" if only_percentage else f"ACCIDENT {pct_val:.1f}%"
            else:
                label = "ACCIDENT"

            font_scale = 0.70
            thickness = 2
            (tw, th), _ = cv2.getTextSize(label, font, font_scale, thickness)
            top_y = max(0, y1 - th - 10)

            # Nền nhãn màu đỏ nổi bật, chữ trắng rõ nét
            cv2.rectangle(frame, (x1, top_y), (x1 + tw + 12, top_y + th + 10), box_color, -1)
            cv2.putText(
                frame,
                label,
                (x1 + 6, top_y + th + 4),
                font,
                font_scale,
                (255, 255, 255),
                thickness,
                cv2.LINE_AA,
            )

        return frame
