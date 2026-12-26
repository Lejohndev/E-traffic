import { useEffect, useRef, useState } from "react";
import { Layers, Loader2, Pause, Play, RefreshCw, Square } from "lucide-react";
import type { TabMode, TelemetrySnapshot } from "../api/client";

interface VideoFeedProps {
  title: string;
  expectedMode: TabMode;
  actionLabel?: string;
  badge?: string;
  badgeColor?: string;
  telemetry: TelemetrySnapshot["telemetry"];
  lastError?: string | null;
  onStart: () => void;
  onPause: () => void;
  onResume: () => void;
  onStop: () => void;
  onDrawRoi?: () => void;
  topRightOverlay?: React.ReactNode;
  bottomLeftOverlay?: React.ReactNode;
}

export function VideoFeed({
  title,
  expectedMode,
  actionLabel = "Chạy AI",
  badge,
  badgeColor = "border-white/20 bg-white/10 text-white",
  telemetry,
  lastError,
  onStart,
  onPause,
  onResume,
  onStop,
  onDrawRoi,
  topRightOverlay,
  bottomLeftOverlay,
}: VideoFeedProps) {
  const isRunning = telemetry.running && telemetry.mode === expectedMode;
  const isPaused = isRunning && telemetry.paused;
  const isLoadingModel = isRunning && (telemetry.loading_model || telemetry.frame_idx === 0);
  const isYoutube = telemetry.source_kind === "youtube";

  const [frameUrl, setFrameUrl] = useState<string>("");
  const [wsConnected, setWsConnected] = useState<boolean>(false);
  const [reconnectTick, setReconnectTick] = useState<number>(0);
  const prevUrlRef = useRef<string | null>(null);

  // Kết nối Binary WebSocket /ws/video — chỉ dùng 1 kết nối duy nhất, chuyển video #2, #3... mượt tức thì
  useEffect(() => {
    let ws: WebSocket | null = null;
    let retryTimer: number | null = null;
    let closedByUser = false;

    const connect = () => {
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      const host =
        window.location.port === "5173"
          ? `${window.location.hostname}:8000`
          : window.location.host;
      ws = new WebSocket(`${proto}//${host}/ws/video`);
      ws.binaryType = "blob";

      ws.onopen = () => setWsConnected(true);
      ws.onmessage = (evt) => {
        if (evt.data instanceof Blob) {
          const nextUrl = URL.createObjectURL(evt.data);
          if (prevUrlRef.current) {
            URL.revokeObjectURL(prevUrlRef.current);
          }
          prevUrlRef.current = nextUrl;
          setFrameUrl(nextUrl);
        }
      };
      ws.onclose = () => {
        setWsConnected(false);
        if (!closedByUser) {
          retryTimer = window.setTimeout(connect, 1000);
        }
      };
      ws.onerror = () => {
        ws?.close();
      };
    };

    connect();
    return () => {
      closedByUser = true;
      if (retryTimer) window.clearTimeout(retryTimer);
      ws?.close();
      if (prevUrlRef.current) {
        URL.revokeObjectURL(prevUrlRef.current);
        prevUrlRef.current = null;
      }
    };
  }, [reconnectTick]);

  return (
    <div className="flex h-full flex-col rounded-2xl border border-white/[0.08] bg-[#121216] p-3.5">
      {/* Header Bar */}
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h2 className="text-[13px] font-bold text-white">{title}</h2>
          {badge && (
            <span className={`rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-bold ${badgeColor}`}>
              {badge}
            </span>
          )}
        </div>

        {/* Playback & Draw ROI Controls */}
        <div className="flex items-center gap-1.5">
          {onDrawRoi && (
            <button
              onClick={onDrawRoi}
              className="flex items-center gap-1 rounded-lg border border-white/[0.12] bg-[#1C1C22] px-2.5 py-1.5 text-[11px] font-semibold text-[#E4E4E7] transition hover:border-white/25 hover:bg-[#26262E]"
            >
              <Layers className="h-3 w-3 text-[#A1A1AA]" />
              Vẽ ROI
            </button>
          )}
          {!isRunning ? (
            <button
              onClick={onStart}
              className="flex items-center gap-1.5 rounded-lg bg-[#F4F4F5] px-3 py-1.5 text-[11px] font-semibold text-[#09090B] transition hover:bg-white"
            >
              <Play className="h-3 w-3 fill-current" />
              {actionLabel}
            </button>
          ) : (
            <>
              <button
                onClick={isPaused ? onResume : onPause}
                className="flex items-center gap-1 rounded-lg border border-white/[0.12] bg-[#1C1C22] px-2.5 py-1.5 text-[11px] font-semibold text-[#F4F4F5] transition hover:bg-[#26262E]"
              >
                {isPaused ? <Play className="h-3 w-3" /> : <Pause className="h-3 w-3" />}
                {isPaused ? "Tiếp tục" : "Tạm dừng"}
              </button>
              <button
                onClick={onStop}
                className="flex items-center gap-1 rounded-lg border border-red-500/30 bg-red-500/10 px-2.5 py-1.5 text-[11px] font-semibold text-red-300 transition hover:bg-red-500/20"
              >
                <Square className="h-3 w-3 fill-current" />
                Dừng
              </button>
            </>
          )}
        </div>
      </div>

      {/* Video Canvas Container */}
      <div
        data-keep-dark="true"
        className="relative flex-1 overflow-hidden rounded-xl border border-[#24242E] bg-[#09090D]"
      >
        {frameUrl ? (
          <img
            src={frameUrl}
            alt="e-Traffic AI Live Stream"
            className="h-full w-full object-contain"
          />
        ) : (
          <div className="flex h-full w-full items-center justify-center font-mono text-xs text-[#71717A]">
            Đang kết nối luồng hình ảnh AI...
          </div>
        )}

        {/* Animated Loading Overlay while AI weights (YOLO / PaddleOCR / Accident.pt) are initializing */}
        {isLoadingModel && (
          <div className="absolute inset-0 flex flex-col items-center justify-center bg-black/70 backdrop-blur-[2px]">
            <Loader2 className="mb-3 h-7 w-7 animate-spin text-white" />
            <div className="text-sm font-semibold text-white">
              {telemetry.status_text || "Đang nạp trọng số AI & mở luồng video..."}
            </div>
            <div className="mt-1 font-mono text-[11px] text-[#A1A1AA]">
              Khung hình nhận diện trực tiếp sẽ hiển thị ngay khi xử lý xong Frame #1
            </div>
          </div>
        )}

        {/* Top-left Live HUD Badge */}
        <div className="absolute left-3 top-3 flex items-center gap-2 rounded-lg border border-white/[0.12] bg-[#09090B]/85 px-2.5 py-1 font-mono text-[10px] font-semibold text-[#F4F4F5] backdrop-blur-sm">
          <span
            className={`h-2 w-2 rounded-full ${
              isRunning
                ? isPaused
                  ? "bg-amber-400"
                  : "bg-red-500"
                : "bg-[#71717A]"
            }`}
          />
          <span>
            {isYoutube ? "URL/RTSP" : "VIDEO"} · {telemetry.fps.toFixed(0)} FPS
            {telemetry.loop_video && !isYoutube ? " · LOOP" : ""}
          </span>
        </div>

        {/* Optional Top-right HUD (Counters / Traffic Light) */}
        {topRightOverlay && <div className="absolute right-3 top-3">{topRightOverlay}</div>}

        {/* Error Toast if stream failed */}
        {lastError && (
          <div className="absolute inset-x-3 bottom-3 rounded-lg border border-red-500/35 bg-[#191113]/95 px-3 py-1.5 text-xs text-red-300">
            Lỗi luồng AI: {lastError}
          </div>
        )}
      </div>

      {/* Compact Footer Strip OUTSIDE video frame */}
      <div className="mt-2 flex flex-col gap-1 rounded-lg border border-white/[0.08] bg-[#0D0D10] px-2.5 py-1.5">
        {!isYoutube && telemetry.total_frames > 0 && (
          <div className="flex items-center gap-2">
            <div className="h-1 flex-1 overflow-hidden rounded-full bg-white/[0.08]">
              <div
                className="h-full rounded-full bg-[#E4E4E7] transition-all duration-300"
                style={{ width: `${Math.min(100, telemetry.progress_percent)}%` }}
              />
            </div>
            <span className="font-mono text-[9px] font-medium text-[#D4D4D8]">
              {telemetry.progress_percent.toFixed(0)}%
            </span>
          </div>
        )}
        <div className="flex items-center justify-between gap-2 font-mono text-[10px] leading-tight text-[#A1A1AA]">
          <div className="truncate">
            {bottomLeftOverlay || (
              <span>
                Pipeline: YOLO + ByteTrack · Frame #{telemetry.frame_idx}
              </span>
            )}
          </div>
          <button
            onClick={() => setReconnectTick((n) => n + 1)}
            className={`flex shrink-0 items-center gap-1 hover:underline ${
              wsConnected ? "text-emerald-400" : "text-amber-400"
            }`}
            title="Làm mới kết nối WebSocket hình ảnh"
          >
            <RefreshCw className={`h-2.5 w-2.5 ${isRunning && !isPaused ? "animate-spin" : ""}`} />
            {wsConnected ? "WS Live" : "Reconnecting..."}
          </button>
        </div>
      </div>
    </div>
  );
}
