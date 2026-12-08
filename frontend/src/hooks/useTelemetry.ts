import { useEffect, useState } from "react";
import type { TelemetrySnapshot } from "../api/client";

const INITIAL_TELEMETRY: TelemetrySnapshot = {
  telemetry: {
    mode: "overview",
    camera_code: "cam_nga_tu_a",
    source_kind: "video",
    running: false,
    paused: false,
    loop_video: true,
    fps: 30,
    frame_idx: 0,
    total_frames: 0,
    progress_percent: 0,
    density_level: "CLEAR",
    density_label: "Thông thoáng",
    occupancy_percent: 0,
    avg_speed_kmh: 40,
    active_vehicles: 0,
    total_flow: 0,
    vehicle_counts: { motorcycle: 0, car: 0, bus: 0, truck: 0, bicycle: 0 },
    light_state: "UNKNOWN",
    accident_active: false,
    accident_confidence: 0,
  },
  overlays: {
    show_bbox: true,
    show_track_id: true,
    show_roi_stopline: true,
  },
  events: [],
  last_error: null,
};

/**
 * Hook duy trì kết nối WebSocket `/ws/telemetry` (tự động reconnect nếu mất kết nối).
 */
export function useTelemetry() {
  const [snapshot, setSnapshot] = useState<TelemetrySnapshot>(INITIAL_TELEMETRY);
  const [wsOnline, setWsOnline] = useState(false);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: number | null = null;
    let closedByUser = false;

    const connect = () => {
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      const host =
        window.location.port === "5173"
          ? `${window.location.hostname}:8000`
          : window.location.host;
      const url = `${proto}//${host}/ws/telemetry`;
      ws = new WebSocket(url);

      ws.onopen = () => setWsOnline(true);
      ws.onmessage = (evt) => {
        try {
          const data = JSON.parse(evt.data) as TelemetrySnapshot;
          setSnapshot(data);
        } catch {
          // ignore malformed packet
        }
      };
      ws.onclose = () => {
        setWsOnline(false);
        if (!closedByUser) {
          timer = window.setTimeout(connect, 2000);
        }
      };
      ws.onerror = () => {
        ws?.close();
      };
    };

    connect();
    return () => {
      closedByUser = true;
      if (timer) window.clearTimeout(timer);
      ws?.close();
    };
  }, []);

  return { snapshot, wsOnline };
}
