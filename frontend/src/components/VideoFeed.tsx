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
    <div className="flex h-full flex-col rounded-2xl border border-[#24242E] bg-[#111116] p-3.5">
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
              className="flex items-center gap-1 rounded-lg border border-[#E1FF25]/40 bg-[#E1FF25]/10 px-2.5 py-1.5 text-[11px] font-bold text-[#E1FF25] transition hover:bg-[#E1FF25]/20"
            >
              <Layers className="h-3 w-3" />
              Vẽ ROI
            </button>
          )}
          {!isRunning ? (
            <button
              onClick={onStart}
              className="flex items-center gap-1.5 rounded-lg bg-white px-3 py-1.5 text-[11px] font-bold text-[#09090B] transition hover:bg-white/90"
            >
              <Play className="h-3 w-3 fill-current" />
              {actionLabel}
            </button>
          ) : (
            <>
              <button
                onClick={isPaused ? onResume : onPause}
                className="flex items-center gap-1 rounded-lg border border-white/20 bg-white/10 px-2.5 py-1.5 text-[11px] font-semibold text-white transition hover:bg-white/15"
              >
                {isPaused ? <Play className="h-3 w-3" /> : <Pause className="h-3 w-3" />}
                {isPaused ? "Tiếp tục" : "Tạm dừng"}
              </button>
              <button
                onClick={onStop}
                className="flex items-center gap-1 rounded-lg border border-[#FF2E54]/40 bg-[#FF2E54]/15 px-2.5 py-1.5 text-[11px] font-semibold text-[#FF8DA1] transition hover:bg-[#FF2E54]/25"
              >
                <Square className="h-3 w-3 fill-current" />
                Dừng
              </button>
            </>
          )}
        </div>
      </div>

      {/* Video Canvas Container */}
      <div className="relative flex-1 overflow-hidden rounded-xl border border-[#24242E] bg-[#09090D]">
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
          <div className="absolute inset-0 flex flex-col items-center justify-center bg-black/65 backdrop-blur-[2px]">
            <Loader2 className="mb-3 h-8 w-8 animate-spin text-[#E1FF25]" />
            <div className="text-sm font-bold text-white">
              {telemetry.status_text || "Đang nạp trọng số AI & mở luồng video..."}
            </div>
            <div className="mt-1 font-mono text-[11px] text-[#A1A1AA]">
              Khung hình nhận diện trực tiếp sẽ hiển thị ngay khi xử lý xong Frame #1
            </div>
          </div>
        )}

        {/* Top-left Live HUD Badge */}
        <div className="absolute left-3 top-3 flex items-center gap-2 rounded-lg border border-white/15 bg-[#07070A]/85 px-2.5 py-1 font-mono text-[10px] font-bold text-white backdrop-blur-sm">
          <span
            className={`h-2 w-2 rounded-full ${
              isRunning
                ? isPaused
                  ? "bg-[#E1FF25]"
                  : "animate-pulse bg-[#FF2E54]"
                : "bg-[#71717A]"
            }`}
          />
          <span>
            {isYoutube ? "YT LIVE" : "VIDEO"} · {telemetry.fps.toFixed(0)} FPS
            {telemetry.loop_video && !isYoutube ? " · LOOP" : ""}
          </span>
        </div>

        {/* Optional Top-right HUD (Counters / Traffic Light) */}
        {topRightOverlay && <div className="absolute right-3 top-3">{topRightOverlay}</div>}

        {/* Error Toast if stream failed */}
        {lastError && (
          <div className="absolute inset-x-3 bottom-3 rounded-lg border border-[#FF2E54]/50 bg-[#1A090E]/95 px-3 py-1.5 text-xs text-[#FF8DA1]">
            Lỗi luồng AI: {lastError}
          </div>
        )}
      </div>

      {/* Compact Footer Strip OUTSIDE video frame — không che phần dưới của khung hình */}
      <div className="mt-2 flex flex-col gap-1 rounded-lg border border-[#24242E] bg-[#0A0A0E] px-2.5 py-1.5">
        {!isYoutube && telemetry.total_frames > 0 && (
          <div className="flex items-center gap-2">
            <div className="h-1 flex-1 overflow-hidden rounded-full bg-[#24242E]">
              <div
                className="h-full rounded-full bg-[#E1FF25] transition-all duration-300"
                style={{ width: `${Math.min(100, telemetry.progress_percent)}%` }}
              />
            </div>
            <span className="font-mono text-[9px] font-semibold text-[#E1FF25]">
              {telemetry.progress_percent.toFixed(0)}%
            </span>
          </div>
        )}
        <div className="flex items-center justify-between gap-2 font-mono text-[10px] leading-tight text-[#A1A1AA]">
          <div className="truncate">
            {bottomLeftOverlay || (
              <span>
                Pipeline: YOLOv11 + ByteTrack · Frame #{telemetry.frame_idx}
              </span>
            )}
          </div>
          <button
            onClick={() => setReconnectTick((n) => n + 1)}
            className={`flex shrink-0 items-center gap-1 hover:underline ${
              wsConnected ? "text-[#00E5FF]" : "text-[#F59E0B]"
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
