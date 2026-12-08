/**
 * Typed REST & WebSocket client kết nối trực tiếp tới FastAPI Backend (http://localhost:8000).
 */

export type TabMode = "overview" | "traffic_flow" | "violations" | "accident_sos";
export type PageView = "home" | TabMode;

export interface CameraItem {
  id: number;
  code: string;
  name: string;
  source: string;
  source_type: "video" | "youtube" | "rtsp" | "webcam" | "http";
  location_name: string;
  gps_lat: number;
  gps_lng: number;
  is_active: boolean;
  fps: number;
}

export interface LocalVideoItem {
  filename: string;
  folder: string;
  path: string;
  size_mb: number;
  roi_id?: string;
  has_saved_roi?: boolean;
}

export interface OverlaySettings {
  show_bbox: boolean;
  show_track_id: boolean;
  show_roi_stopline: boolean;
}

export interface StreamStatus {
  running: boolean;
  paused: boolean;
  loop_video: boolean;
  skip_frames: number;
  mode: TabMode;
  camera_code: string;
  source: string;
  source_kind: "video" | "youtube" | "live";
  fps: number;
  frame_idx: number;
  total_frames: number;
  progress_percent: number;
  overlays: OverlaySettings;
}

export interface OverviewKPIs {
  total_vehicles_today: number;
  traffic_status: "CLEAR" | "MODERATE" | "HEAVY";
  traffic_status_label: string;
  avg_speed_kmh: number;
  occupancy_percent: number;
  red_light_violations_today: number;
  accidents_today: number;
  online_cameras: number;
  current_fps: number;
}

export interface LiveEventItem {
  id: string;
  event_type: string;
  severity: "info" | "warning" | "danger" | "success";
  title: string;
  description: string;
  camera_code: string;
  license_plate?: string | null;
  timestamp: string;
}

export interface VehicleBreakdown {
  motorcycle: number;
  car: number;
  bus: number;
  truck: number;
  bicycle: number;
}

export interface PCUWeights {
  motorcycle: number;
  car: number;
  truck: number;
  bus: number;
}

export interface TrafficFlowSummary {
  camera_code: string;
  density_level: "CLEAR" | "MODERATE" | "HEAVY";
  density_label: string;
  occupancy_percent: number;
  avg_speed_kmh: number;
  active_vehicles: number;
  total_flow: number;
  vehicle_counts: VehicleBreakdown;
  congestion_alert: boolean;
  recommendation?: string | null;
  medium_threshold: number;
  heavy_threshold: number;
  window_seconds?: number;
  confirm_hold_seconds?: number;
  pcu_weights?: PCUWeights;
  timeline_15m: Array<{ bucket: string; total: number; occupancy_percent: number }>;
}

export interface ViolationItem {
  id: number;
  camera_code: string;
  violation_type: string;
  track_id?: number | null;
  vehicle_type: string;
  light_state: string;
  license_plate: string;
  ocr_confidence: number;
  scene_image_url?: string | null;
  plate_image_url?: string | null;
  status: "pending" | "verified" | "exported" | "dismissed";
  occurred_at: string;
}

export interface AccidentIncident {
  id: number;
  camera_code: string;
  location_name: string;
  gps_lat: number;
  gps_lng: number;
  severity_level: number;
  severity_label: string;
  confidence: number;
  involved_track_ids: string;
  snapshot_url?: string | null;
  status: "active" | "dispatched" | "cancelled" | "resolved";
  countdown_seconds: number;
  detected_at: string;
  resolved_at?: string | null;
}

export interface DispatchLogItem {
  id: number;
  incident_id?: number | null;
  channel: string;
  message: string;
  status: string;
  mode: string;
  external_ref?: string | null;
  created_at: string;
}

export interface ZoneDensityItem {
  zone_id: string;
  name: string;
  active_occupancy: number;
  window_total?: number;
  total_flow: number;
  pcu_score?: number;
  stopped_ratio?: number;
  lane_speed_kmh?: number;
  congestion_reason?: string;
  density_level: "CLEAR" | "MODERATE" | "HEAVY";
  density_label: string;
  occupancy_percent: number;
}

export interface TelemetrySnapshot {
  telemetry: {
    mode: TabMode;
    camera_code: string;
    source_kind: "video" | "youtube" | "live";
    running: boolean;
    paused: boolean;
    loading_model?: boolean;
    status_text?: string;
    loop_video: boolean;
    fps: number;
    frame_idx: number;
    total_frames: number;
    progress_percent: number;
    density_level: "CLEAR" | "MODERATE" | "HEAVY";
    density_label: string;
    occupancy_percent: number;
    avg_speed_kmh: number;
    active_vehicles: number;
    window_total?: number;
    pcu_total?: number;
    window_seconds?: number;
    confirm_hold_seconds?: number;
    pcu_weights?: PCUWeights;
    total_flow: number;
    medium_threshold?: number;
    heavy_threshold?: number;
    zones_density?: ZoneDensityItem[];
    vehicle_counts: VehicleBreakdown;
    light_state: string;
    accident_active: boolean;
    accident_confidence: number;
  };
  overlays: OverlaySettings;
  events: LiveEventItem[];
  last_error?: string | null;
}

const API_BASE = "";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: init?.body instanceof FormData ? undefined : { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch {
      // ignore
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => request<Record<string, unknown>>("/api/health"),

  // Cameras & Video / YouTube Live inputs
  getCameras: () => request<CameraItem[]>("/api/cameras"),
  getLocalVideos: () => request<LocalVideoItem[]>("/api/cameras/local-videos"),
  uploadVideo: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<{
      ok: boolean;
      camera_code: string;
      filename: string;
      saved_path: string;
      roi_id: string;
      has_saved_roi: boolean;
      zones_count: number;
      has_red_light_line: boolean;
    }>("/api/cameras/upload-video", { method: "POST", body: fd });
  },
  addYouTubeSource: (payload: {
    url: string;
    name?: string;
    max_height?: number;
    auto_start?: boolean;
    mode?: TabMode;
  }) =>
    request<{
      ok: boolean;
      camera_code: string;
      name: string;
      is_live: boolean;
      warning?: string | null;
    }>("/api/cameras/youtube", { method: "POST", body: JSON.stringify(payload) }),
  getOverlays: () => request<OverlaySettings>("/api/cameras/overlays"),
  setOverlays: (overlays: OverlaySettings) =>
    request<OverlaySettings>("/api/cameras/overlays", {
      method: "PUT",
      body: JSON.stringify(overlays),
    }),
  getPreviewFrame: (source: string) =>
    request<{ width: number; height: number; image_base64: string }>(
      `/api/cameras/preview-frame?source=${encodeURIComponent(source)}`
    ),
  getRoiConfig: (source: string, width: number, height: number) =>
    request<{
      roi_id: string;
      has_saved_roi: boolean;
      roi_path?: string | null;
      zones: Array<{ id: string; name: string; points: Array<[number, number]> }>;
      red_light: {
        stop_line?: Array<[number, number]> | null;
        right_turn_zone?: Array<[number, number]> | null;
        allow_right_turn: boolean;
      };
    }>(
      `/api/cameras/roi-config?source=${encodeURIComponent(source)}&width=${width}&height=${height}`
    ),
  saveRoiConfig: (payload: {
    video_source: string;
    frame_size: [number, number];
    zones: Array<{ id: string; name: string; points: Array<[number, number]> }>;
  }) =>
    request<{ ok: boolean; roi_id: string; zones_count: number }>("/api/cameras/roi-config", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  saveRedLightLine: (payload: {
    video_source: string;
    stop_line: Array<[number, number]>;
    right_turn_zone?: Array<[number, number]> | null;
    allow_right_turn: boolean;
    frame_size: [number, number];
  }) =>
    request<{ ok: boolean; config_path: string }>("/api/cameras/red-light-line", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  // Stream controls
  getStreamStatus: () => request<StreamStatus>("/api/stream/status"),
  startStream: (payload: {
    source?: string;
    camera_code?: string;
    mode: TabMode;
    loop_video?: boolean;
    skip_frames?: number;
    youtube_max_height?: number;
    allow_right_turn?: boolean;
  }) =>
    request<StreamStatus>("/api/stream/start", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  pauseStream: () => request<StreamStatus>("/api/stream/pause", { method: "POST" }),
  resumeStream: () => request<StreamStatus>("/api/stream/resume", { method: "POST" }),
  stopStream: (nextMode?: TabMode) =>
    request<StreamStatus>(
      nextMode ? `/api/stream/stop?next_mode=${encodeURIComponent(nextMode)}` : "/api/stream/stop",
      { method: "POST" }
    ),

  // Frame 1: Overview
  getOverviewKPIs: () => request<OverviewKPIs>("/api/overview/kpis"),
  getOverviewEvents: (limit = 15) => request<LiveEventItem[]>(`/api/overview/events?limit=${limit}`),

  // Frame 2: Traffic Flow
  getTrafficFlow: (cameraCode = "cam_tuyen_duong_b") =>
    request<TrafficFlowSummary>(`/api/traffic/flow?camera_code=${encodeURIComponent(cameraCode)}`),
  updateThresholds: (
    medium_threshold: number,
    heavy_threshold: number,
    window_seconds = 60,
    confirm_hold_seconds = 0.5,
    pcu_weights?: PCUWeights
  ) =>
    request<{
      ok: boolean;
      medium_threshold: number;
      heavy_threshold: number;
      window_seconds: number;
      confirm_hold_seconds: number;
      pcu_weights: PCUWeights;
    }>("/api/traffic/thresholds", {
      method: "PUT",
      body: JSON.stringify({
        medium_threshold,
        heavy_threshold,
        window_seconds,
        confirm_hold_seconds,
        ...(pcu_weights ? { pcu_weights } : {}),
      }),
    }),
  sendRerouteAlert: (camera_code: string, message: string) =>
    request<{ ok: boolean; dispatched_via: string; message: string }>("/api/traffic/reroute-alert", {
      method: "POST",
      body: JSON.stringify({ camera_code, message }),
    }),

  // Frame 3: Violations & LPR
  getViolations: (params?: { plate?: string; date?: string; status?: string }) => {
    const qs = new URLSearchParams();
    if (params?.plate) qs.set("plate", params.plate);
    if (params?.date) qs.set("date", params.date);
    if (params?.status) qs.set("status", params.status);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return request<ViolationItem[]>(`/api/violations${suffix}`);
  },
  updateViolationStatus: (id: number, status: ViolationItem["status"]) =>
    request<ViolationItem>(`/api/violations/${id}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    }),
  syncViolationsCsv: () =>
    request<{ ok: boolean; newly_synced: number; total_violations: number }>(
      "/api/violations/sync-csv",
      { method: "POST" }
    ),
  exportViolationsCsvUrl: (plate?: string) =>
    plate ? `/api/violations/export/csv?plate=${encodeURIComponent(plate)}` : "/api/violations/export/csv",

  // Frame 4: Accident & SOS
  getActiveIncident: () => request<AccidentIncident | null>("/api/emergency/active"),
  triggerSOS: (payload: {
    camera_code?: string;
    location_name?: string;
    severity_level?: number;
    confidence?: number;
    involved_track_ids?: number[];
  }) =>
    request<AccidentIncident>("/api/emergency/trigger", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  call115Now: (id: number) =>
    request<{ ok: boolean; incident_id: number; status: string; message: string }>(
      `/api/emergency/${id}/call-115`,
      { method: "POST" }
    ),
  cancelSOS: (id: number) =>
    request<{ ok: boolean; incident_id: number; status: string; message: string }>(
      `/api/emergency/${id}/cancel`,
      { method: "POST" }
    ),
  getDispatchLogs: (limit = 25) => request<DispatchLogItem[]>(`/api/emergency/logs?limit=${limit}`),
};
