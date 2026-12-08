import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Check, RotateCcw, Send, SlidersHorizontal } from "lucide-react";
import { api, type PCUWeights, type TelemetrySnapshot, type TrafficFlowSummary } from "../api/client";
import { VideoFeed } from "../components/VideoFeed";

const DEFAULT_PCU_WEIGHTS: PCUWeights = {
  motorcycle: 0.35,
  car: 1.0,
  truck: 2.0,
  bus: 2.5,
};

interface TrafficFlowPageProps {
  snapshot: TelemetrySnapshot;
  onStart: () => void;
  onPause: () => void;
  onResume: () => void;
  onStop: () => void;
  onDrawRoi: () => void;
}

export function TrafficFlowPage({
  snapshot,
  onStart,
  onPause,
  onResume,
  onStop,
  onDrawRoi,
}: TrafficFlowPageProps) {
  const [flow, setFlow] = useState<TrafficFlowSummary | null>(null);
  const [mediumThresh, setMediumThresh] = useState<number>(20);
  const [heavyThresh, setHeavyThresh] = useState<number>(30);
  const [windowSec, setWindowSec] = useState<number>(60);
  const [confirmHoldSec, setConfirmHoldSec] = useState<number>(0.5);
  const [pcuWeights, setPcuWeights] = useState<PCUWeights>(DEFAULT_PCU_WEIGHTS);
  const [threshSynced, setThreshSynced] = useState(false);
  const [syncState, setSyncState] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const [syncError, setSyncError] = useState<string | null>(null);
  const liveSyncTimerRef = useRef<number | null>(null);

  const [sending, setSending] = useState(false);
  const [sentNotice, setSentNotice] = useState<string | null>(null);

  useEffect(() => {
    const load = async () => {
      try {
        const res = await api.getTrafficFlow("cam_tuyen_duong_b");
        setFlow(res);
        if (!threshSynced) {
          setMediumThresh(res.medium_threshold);
          setHeavyThresh(res.heavy_threshold);
          setWindowSec(res.window_seconds ?? 60);
          setConfirmHoldSec(res.confirm_hold_seconds ?? 0.5);
          if (res.pcu_weights) setPcuWeights(res.pcu_weights);
          setThreshSynced(true);
        }
      } catch {
        // ignore
      }
    };
    load();
    const id = window.setInterval(load, 4000);
    return () => window.clearInterval(id);
  }, [threshSynced]);

  // Đồng bộ trực tiếp mọi thay đổi ngưỡng/trọng số/thời gian giữ sang Backend & FlowCounter (debounce 180ms)
  const pushLiveConfig = (next: {
    medium?: number;
    heavy?: number;
    win?: number;
    hold?: number;
    weights?: PCUWeights;
  }) => {
    const safeMed = Math.max(1, Math.min(200, Math.round(next.medium ?? mediumThresh)));
    const safeHeavy = Math.max(safeMed + 1, Math.min(500, Math.round(next.heavy ?? heavyThresh)));
    const safeWin = Math.max(10, Math.min(600, Math.round(next.win ?? windowSec)));
    const safeHold = Math.round(Math.max(0.0, Math.min(5.0, next.hold ?? confirmHoldSec)) * 10) / 10;
    const safeWeights = next.weights ?? pcuWeights;

    setSyncState("saving");
    setSyncError(null);
    if (liveSyncTimerRef.current) {
      window.clearTimeout(liveSyncTimerRef.current);
    }
    liveSyncTimerRef.current = window.setTimeout(async () => {
      try {
        await api.updateThresholds(safeMed, safeHeavy, safeWin, safeHold, safeWeights);
        setSyncState("saved");
      } catch (err) {
        setSyncState("error");
        setSyncError(err instanceof Error ? err.message : "Lỗi đồng bộ ngưỡng");
      }
    }, 180);
  };

  useEffect(() => {
    return () => {
      if (liveSyncTimerRef.current) window.clearTimeout(liveSyncTimerRef.current);
    };
  }, []);

  const handleResetDefaults = () => {
    setMediumThresh(20);
    setHeavyThresh(30);
    setWindowSec(60);
    setConfirmHoldSec(0.5);
    setPcuWeights(DEFAULT_PCU_WEIGHTS);
    pushLiveConfig({
      medium: 20,
      heavy: 30,
      win: 60,
      hold: 0.5,
      weights: DEFAULT_PCU_WEIGHTS,
    });
  };

  const t = snapshot.telemetry;
  const isLiveFlow = t.running && t.mode === "traffic_flow";
  const activeWindowSec = windowSec;
  const activeHoldSec = confirmHoldSec;
  const windowLabel =
    activeWindowSec >= 60 && activeWindowSec % 60 === 0
      ? `${activeWindowSec / 60} phút`
      : `${activeWindowSec}s`;

  // Khi chưa chạy phân tích (mới mở tab), hiển thị trạng thái chờ sạch sẽ — không bật cảnh báo giả
  const windowTotal = isLiveFlow ? t.window_total ?? 0 : 0;
  const pcuTotal = isLiveFlow ? t.pcu_total ?? 0 : 0;
  const occ = isLiveFlow ? t.occupancy_percent : 0;
  const totalFlow = isLiveFlow ? t.total_flow : 0;
  const zonesDensity = isLiveFlow ? t.zones_density || [] : [];
  const congestedLanes = zonesDensity.filter((z) => z.density_level === "HEAVY");
  const highDensityLanes = zonesDensity.filter((z) => z.density_level === "MODERATE");
  const densityLevel = !isLiveFlow
    ? "CLEAR"
    : congestedLanes.length > 0
      ? "HEAVY"
      : highDensityLanes.length > 0
        ? "MODERATE"
        : t.density_level;
  const densityLabel = !isLiveFlow
    ? "Sẵn sàng"
    : densityLevel === "HEAVY"
      ? "Mật độ xe cực kì cao"
      : densityLevel === "MODERATE"
        ? "Mật độ xe cao"
        : "Thông thoáng";
  const points = flow?.timeline_15m || [];
  const maxVal = Math.max(100, ...points.map((p) => p.total));

  // Semi-circular arc calculation (radius 110, half-circumference ~345.5)
  const arcLen = 345.5;
  const dashOffset = arcLen - (arcLen * Math.min(100, Math.max(0, occ))) / 100;

  const badgeStyle = !isLiveFlow
    ? "border-white/20 bg-white/10 text-[#A1A1AA]"
    : densityLevel === "HEAVY"
      ? "border-[#FF2E54]/60 bg-[#FF2E54]/20 text-[#FF8DA1]"
      : densityLevel === "MODERATE"
        ? "border-[#E1FF25]/60 bg-[#E1FF25]/15 text-[#E1FF25]"
        : "border-[#10B981]/60 bg-[#10B981]/15 text-[#34D399]";

  const handleReroute = async (laneTarget?: string, level: "HEAVY" | "MODERATE" = "HEAVY") => {
    setSending(true);
    setSentNotice(null);
    const levelText = level === "MODERATE" ? "mật độ xe cao" : "mật độ xe cực kì cao";
    const laneText = laneTarget
      ? `Cảnh báo ${levelText} tại ${laneTarget} — Đề xuất theo dõi và điều tiết phân luồng giao thông.`
      : `Cảnh báo ${levelText} — Đề xuất phân luồng giao thông ngay lập tức.`;
    try {
      const res = await api.sendRerouteAlert(t.camera_code, laneText);
      setSentNotice(`Đã gửi thông báo phân luồng (${res.dispatched_via}).`);
    } catch (err) {
      setSentNotice(err instanceof Error ? err.message : "Gửi thất bại");
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="grid h-full min-h-0 grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Left 65% (8 cols): Video with On-Screen Congestion Alert Overlay */}
      <div className="flex min-h-[460px] flex-col gap-3 lg:col-span-8">
        {/* Cảnh báo RIÊNG THEO TỪNG LÀN — hỗ trợ cả 2 ngưỡng: Mật độ xe cực kì cao (đỏ) & Mật độ xe cao (vàng) */}
        {isLiveFlow && (congestedLanes.length > 0 || highDensityLanes.length > 0) && (
          <div className="space-y-2">
            {congestedLanes.map((lane) => (
              <div
                key={lane.zone_id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border-2 border-[#FF2E54] bg-gradient-to-r from-[#3D081C] via-[#260A12] to-[#111116] px-4 py-2.5 shadow-lg shadow-[#FF2E54]/25"
              >
                <div className="flex items-center gap-3">
                  <span className="flex h-8 w-8 shrink-0 animate-pulse items-center justify-center rounded-full bg-[#FF2E54] text-white">
                    <AlertTriangle className="h-4 w-4" />
                  </span>
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs font-extrabold uppercase tracking-wide text-white">
                        CẢNH BÁO MẬT ĐỘ XE CỰC KÌ CAO · {lane.name}
                      </span>
                      <span className="rounded-full bg-[#FF2E54] px-2 py-0.5 font-mono text-[10px] font-bold text-white">
                        {(lane.pcu_score ?? 0).toFixed(1)} / {heavyThresh} PCU
                      </span>
                      <span className="rounded-full border border-white/20 bg-black/40 px-2 py-0.5 font-mono text-[10px] text-[#E1FF25]">
                        {lane.window_total ?? lane.active_occupancy} xe ({windowLabel})
                      </span>
                    </div>
                    <div className="text-[11px] text-[#FFD0D9]">
                      {lane.congestion_reason || "Trọng số quy đổi vượt ngưỡng mật độ xe cực kì cao"} — Đề xuất điều tiết / phân luồng {lane.name}.
                    </div>
                  </div>
                </div>
                <button
                  onClick={() => handleReroute(lane.name, "HEAVY")}
                  disabled={sending}
                  className="flex items-center gap-1.5 rounded-lg bg-white px-3 py-1.5 text-[11px] font-bold text-[#09090B] transition hover:bg-white/90 disabled:opacity-50"
                >
                  <Send className="h-3.5 w-3.5" />
                  Phân luồng {lane.name}
                </button>
              </div>
            ))}

            {highDensityLanes.map((lane) => (
              <div
                key={lane.zone_id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border-2 border-[#E1FF25]/80 bg-gradient-to-r from-[#2E2A08] via-[#1E1C0A] to-[#111116] px-4 py-2.5 shadow-lg shadow-[#E1FF25]/15"
              >
                <div className="flex items-center gap-3">
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#E1FF25] text-[#09090B]">
                    <AlertTriangle className="h-4 w-4" />
                  </span>
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs font-extrabold uppercase tracking-wide text-[#E1FF25]">
                        THÔNG BÁO MẬT ĐỘ XE CAO · {lane.name}
                      </span>
                      <span className="rounded-full bg-[#E1FF25] px-2 py-0.5 font-mono text-[10px] font-bold text-[#09090B]">
                        {(lane.pcu_score ?? 0).toFixed(1)} / {mediumThresh} PCU
                      </span>
                      <span className="rounded-full border border-white/20 bg-black/40 px-2 py-0.5 font-mono text-[10px] text-white">
                        {lane.window_total ?? lane.active_occupancy} xe ({windowLabel})
                      </span>
                    </div>
                    <div className="text-[11px] text-[#F5F5C6]">
                      {lane.congestion_reason || "Lưu lượng phương tiện đang tăng cao"} — Cần theo dõi sát {lane.name} trước khi vượt ngưỡng cực kì cao ({heavyThresh} PCU).
                    </div>
                  </div>
                </div>
                <button
                  onClick={() => handleReroute(lane.name, "MODERATE")}
                  disabled={sending}
                  className="flex items-center gap-1.5 rounded-lg border border-[#E1FF25]/60 bg-[#E1FF25]/15 px-3 py-1.5 text-[11px] font-bold text-[#E1FF25] transition hover:bg-[#E1FF25]/25 disabled:opacity-50"
                >
                  <Send className="h-3.5 w-3.5" />
                  Cảnh báo {lane.name}
                </button>
              </div>
            ))}
          </div>
        )}

        <div className="min-h-0 flex-1">
          <VideoFeed
            title={`Phân tích lưu lượng xe theo làn — Cửa sổ ${windowLabel}`}
            expectedMode="traffic_flow"
            actionLabel="Chạy Phân tích lưu lượng"
            badge={isLiveFlow ? `${densityLabel.toUpperCase()} · ${windowTotal} XE / ${windowLabel.toUpperCase()}` : undefined}
            badgeColor={badgeStyle}
            telemetry={snapshot.telemetry}
            lastError={snapshot.last_error}
            onStart={onStart}
            onPause={onPause}
            onResume={onResume}
            onStop={onStop}
            onDrawRoi={onDrawRoi}
            topRightOverlay={
              isLiveFlow && (congestedLanes.length > 0 || highDensityLanes.length > 0) ? (
                <div className="flex flex-col items-end gap-1.5">
                  {congestedLanes.length > 0 && (
                    <div className="flex animate-pulse items-center gap-2 rounded-xl border border-[#FF2E54] bg-[#FF2E54]/90 px-3 py-1.5 font-mono text-[11px] font-bold text-white shadow-lg shadow-[#FF2E54]/40 backdrop-blur-sm">
                      <AlertTriangle className="h-3.5 w-3.5" />
                      <span>MẬT ĐỘ CỰC KÌ CAO: {congestedLanes.map((l) => l.name).join(", ")}</span>
                    </div>
                  )}
                  {highDensityLanes.length > 0 && (
                    <div className="flex items-center gap-2 rounded-xl border border-[#E1FF25] bg-[#1A1907]/90 px-3 py-1.5 font-mono text-[11px] font-bold text-[#E1FF25] shadow-lg shadow-[#E1FF25]/25 backdrop-blur-sm">
                      <AlertTriangle className="h-3.5 w-3.5" />
                      <span>MẬT ĐỘ XE CAO: {highDensityLanes.map((l) => l.name).join(", ")}</span>
                    </div>
                  )}
                </div>
              ) : undefined
            }
            bottomLeftOverlay={
              <div className="flex flex-wrap items-center gap-3">
                <span className="text-[#10B981]">● Thông thoáng (&lt;{mediumThresh} PCU)</span>
                <span className="text-[#E1FF25]">
                  ● Mật độ xe cao ({mediumThresh}–{heavyThresh - 1} PCU)
                </span>
                <span className="text-[#FF2E54]">● Mật độ xe cực kì cao (≥{heavyThresh} PCU)</span>
              </div>
            }
          />
        </div>
      </div>

      {/* Right 35% (4 cols): Occupancy Gauge + Density Determination + Alert Banner + Line Chart */}
      <div className="flex flex-col gap-3.5 overflow-y-auto pr-0.5 lg:col-span-4">
        {/* 1. Occupancy Gauge */}
        <div className="rounded-2xl border border-[#24242E] bg-[#111116] p-4">
          <div className="mb-1.5 flex items-center justify-between">
            <h3 className="text-xs font-bold text-white">Đồng hồ đo Mật độ (Occupancy)</h3>
            <span className={`rounded-full border px-2 py-0.5 font-mono text-[9px] font-bold ${badgeStyle}`}>
              {densityLabel.toUpperCase()}
            </span>
          </div>
          <svg viewBox="0 0 280 128" className="mx-auto w-full max-w-[250px]">
            <defs>
              <linearGradient id="occGrad" x1="0%" y1="0%" x2="100%" y2="0%">
                <stop offset="0%" stopColor="#10B981" />
                <stop offset="55%" stopColor="#E1FF25" />
                <stop offset="100%" stopColor="#FF2E54" />
              </linearGradient>
            </defs>
            <path
              d="M30 115 A110 110 0 0 1 250 115"
              fill="none"
              stroke="#24242E"
              strokeWidth="15"
              strokeLinecap="round"
            />
            <path
              d="M30 115 A110 110 0 0 1 250 115"
              fill="none"
              stroke="url(#occGrad)"
              strokeWidth="15"
              strokeLinecap="round"
              strokeDasharray={arcLen}
              strokeDashoffset={dashOffset}
            />
            <text
              x="140"
              y="93"
              textAnchor="middle"
              fill="#FFFFFF"
              className="font-mono text-[30px] font-bold"
            >
              {occ.toFixed(0)}%
            </text>
            <text x="140" y="114" textAnchor="middle" fill="#A1A1AA" fontSize="10">
              {pcuTotal.toFixed(1)} PCU ({windowTotal} xe xác thực ≥{activeHoldSec.toFixed(1)}s / {windowLabel})
            </text>
          </svg>

          <div className="mt-2 grid grid-cols-2 gap-2">
            <div className="rounded-xl bg-[#18181F] px-3 py-2">
              <div className="text-[10px] text-[#A1A1AA]">Tổng trọng số ({windowLabel})</div>
              <div className="font-mono text-sm font-bold text-[#E1FF25]">
                {pcuTotal.toFixed(1)} PCU
              </div>
            </div>
            <div className="rounded-xl bg-[#18181F] px-3 py-2">
              <div className="text-[10px] text-[#A1A1AA]">Xe xác thực (≥{activeHoldSec.toFixed(1)}s)</div>
              <div className="font-mono text-sm font-bold text-[#00E5FF]">
                {windowTotal} xe (Tổng: {totalFlow})
              </div>
            </div>
          </div>
        </div>

        {/* 2. Live Threshold & PCU Controls (cập nhật trực tiếp không cần bấm lưu) */}
        <div className="rounded-2xl border border-[#24242E] bg-[#111116] p-4">
          <div className="mb-2.5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              <SlidersHorizontal className="h-3.5 w-3.5 text-[#E1FF25]" />
              <h3 className="text-xs font-bold text-white">Tùy chỉnh Ngưỡng &amp; Trọng số PCU</h3>
            </div>
            <div className="flex items-center gap-1.5">
              {syncState === "saving" && (
                <span className="font-mono text-[9px] text-[#E1FF25]">● Đang đồng bộ...</span>
              )}
              {syncState === "saved" && (
                <span className="flex items-center gap-0.5 font-mono text-[9px] text-[#34D399]">
                  <Check className="h-2.5 w-2.5" /> Trực tiếp
                </span>
              )}
              {syncState === "idle" && (
                <span className="font-mono text-[9px] text-[#71717A]">AUTO SYNC</span>
              )}
              <button
                type="button"
                onClick={handleResetDefaults}
                title="Đặt lại mặc định"
                className="flex items-center gap-1 rounded-md border border-[#24242E] bg-[#18181F] px-1.5 py-0.5 font-mono text-[9px] text-[#A1A1AA] transition hover:text-white"
              >
                <RotateCcw className="h-2.5 w-2.5" />
                Mặc định
              </button>
            </div>
          </div>

          {/* 3-Band Rule Visual Indicator (PCU Weights) */}
          <div className="mb-2.5 grid grid-cols-3 gap-1.5 text-center font-mono text-[10px]">
            <div className="rounded-lg border border-[#10B981]/35 bg-[#10B981]/10 px-1 py-1.5">
              <div className="font-bold text-[#34D399]">Thông thoáng</div>
              <div className="text-[9px] text-[#A1A1AA]">&lt; {mediumThresh} PCU</div>
            </div>
            <div className="rounded-lg border border-[#E1FF25]/35 bg-[#E1FF25]/10 px-1 py-1.5">
              <div className="font-bold leading-tight text-[#E1FF25]">Mật độ xe cao</div>
              <div className="text-[9px] text-[#A1A1AA]">
                {mediumThresh}–{heavyThresh - 1} PCU
              </div>
            </div>
            <div className="rounded-lg border border-[#FF2E54]/35 bg-[#FF2E54]/10 px-1 py-1.5">
              <div className="font-bold leading-tight text-[#FF8DA1]">Mật độ cực kì cao</div>
              <div className="text-[9px] text-[#A1A1AA]">≥ {heavyThresh} PCU</div>
            </div>
          </div>

          {/* Live Sliders: Window + Confirm Hold (0.5s) + PCU Thresholds + PCU Weights */}
          <div className="space-y-2.5">
            <div>
              <div className="mb-1 flex items-center justify-between text-[11px]">
                <span className="text-[#A1A1AA]">Thời gian đếm lưu lượng (Cửa sổ)</span>
                <span className="font-mono font-bold text-[#00E5FF]">
                  {windowSec >= 60 && windowSec % 60 === 0 ? `${windowSec / 60} phút (${windowSec}s)` : `${windowSec}s`}
                </span>
              </div>
              <div className="mb-1.5 grid grid-cols-4 gap-1">
                {[
                  [30, "30s"],
                  [60, "1 phút"],
                  [120, "2 phút"],
                  [300, "5 phút"],
                ].map(([sec, lbl]) => (
                  <button
                    key={sec}
                    type="button"
                    onClick={() => {
                      const val = Number(sec);
                      setWindowSec(val);
                      pushLiveConfig({ win: val });
                    }}
                    className={`rounded-md py-1 font-mono text-[10px] font-bold transition ${
                      windowSec === Number(sec)
                        ? "bg-white text-[#09090B]"
                        : "border border-[#24242E] bg-[#18181F] text-[#A1A1AA] hover:text-white"
                    }`}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
              <input
                type="range"
                min={10}
                max={300}
                step={5}
                value={windowSec}
                onChange={(e) => {
                  const val = Number(e.target.value);
                  setWindowSec(val);
                  pushLiveConfig({ win: val });
                }}
                className="w-full accent-[#00E5FF]"
              />
            </div>

            <div>
              <div className="mb-1 flex items-center justify-between text-[11px]">
                <span className="text-[#A1A1AA]">Ngưỡng giữ xác thực loại xe</span>
                <span className="font-mono font-bold text-[#34D399]">{confirmHoldSec.toFixed(1)} giây</span>
              </div>
              <input
                type="range"
                min={0.1}
                max={2.0}
                step={0.1}
                value={confirmHoldSec}
                onChange={(e) => {
                  const val = Number(e.target.value);
                  setConfirmHoldSec(val);
                  pushLiveConfig({ hold: val });
                }}
                className="w-full accent-[#34D399]"
              />
            </div>

            <div>
              <div className="mb-1 flex items-center justify-between text-[11px]">
                <span className="text-[#A1A1AA]">Ngưỡng Mật độ xe cao (PCU / làn)</span>
                <span className="font-mono font-bold text-[#E1FF25]">{mediumThresh} PCU</span>
              </div>
              <input
                type="range"
                min={2}
                max={60}
                value={mediumThresh}
                onChange={(e) => {
                  const val = Number(e.target.value);
                  const nextHeavy = heavyThresh <= val ? val + 2 : heavyThresh;
                  setMediumThresh(val);
                  if (nextHeavy !== heavyThresh) setHeavyThresh(nextHeavy);
                  pushLiveConfig({ medium: val, heavy: nextHeavy });
                }}
                className="w-full accent-[#E1FF25]"
              />
            </div>

            <div>
              <div className="mb-1 flex items-center justify-between text-[11px]">
                <span className="text-[#A1A1AA]">Ngưỡng Mật độ xe cực kì cao (PCU / làn)</span>
                <span className="font-mono font-bold text-[#FF2E54]">{heavyThresh} PCU</span>
              </div>
              <input
                type="range"
                min={Math.max(3, mediumThresh + 1)}
                max={100}
                value={heavyThresh}
                onChange={(e) => {
                  const val = Number(e.target.value);
                  setHeavyThresh(val);
                  pushLiveConfig({ heavy: val });
                }}
                className="w-full accent-[#FF2E54]"
              />
            </div>

            {/* Trọng số quy đổi PCU trực tiếp cho 4 nhóm xe */}
            <div className="rounded-xl border border-[#24242E] bg-[#18181F] p-2.5">
              <div className="mb-1.5 flex items-center justify-between text-[10px]">
                <span className="font-bold text-white">Trọng số quy đổi (PCU / xe)</span>
                <span className="font-mono text-[9px] text-[#71717A]">Cập nhật trực tiếp</span>
              </div>
              <div className="grid grid-cols-4 gap-1.5">
                {(
                  [
                    ["motorcycle", "Xe máy"],
                    ["car", "Ô tô"],
                    ["truck", "Xe tải"],
                    ["bus", "Xe buýt"],
                  ] as const
                ).map(([key, label]) => (
                  <label key={key} className="flex flex-col gap-0.5 text-center">
                    <span className="text-[9px] text-[#A1A1AA]">{label}</span>
                    <input
                      type="number"
                      min={0.1}
                      max={5.0}
                      step={0.05}
                      value={pcuWeights[key]}
                      onChange={(e) => {
                        const raw = parseFloat(e.target.value);
                        if (Number.isNaN(raw)) return;
                        const clamped = Math.round(Math.max(0.1, Math.min(5.0, raw)) * 100) / 100;
                        const nextWeights: PCUWeights = { ...pcuWeights, [key]: clamped };
                        setPcuWeights(nextWeights);
                        pushLiveConfig({ weights: nextWeights });
                      }}
                      className="w-full rounded-md border border-[#2A2A36] bg-[#0E0E13] px-1 py-1 text-center font-mono text-[11px] font-bold text-white outline-none focus:border-[#E1FF25]"
                    />
                  </label>
                ))}
              </div>
            </div>

            {syncError && (
              <div className="font-mono text-[10px] text-[#FF8DA1]">{syncError}</div>
            )}
          </div>

          {/* Per-Lane Live Breakdown (Vietnam PCU + Speed + Reason) */}
          {zonesDensity.length > 0 && (
            <div className="mt-3 space-y-2 border-t border-[#24242E] pt-3">
              <div className="font-mono text-[10px] font-bold text-[#71717A]">
                CẢNH BÁO &amp; MẬT ĐỘ THEO TỪNG LÀN ({zonesDensity.length} LÀN)
              </div>
              {zonesDensity.map((z) => {
                const zColor =
                  z.density_level === "HEAVY"
                    ? "bg-[#FF2E54] text-[#FF8DA1] border-[#FF2E54]/50"
                    : z.density_level === "MODERATE"
                      ? "bg-[#E1FF25] text-[#E1FF25] border-[#E1FF25]/40"
                      : "bg-[#10B981] text-[#34D399] border-[#24242E]";
                const [barCol, txtCol, borderCol] = zColor.split(" ");
                return (
                  <div key={z.zone_id} className={`rounded-lg border bg-[#18181F] px-2.5 py-2 ${borderCol}`}>
                    <div className="mb-1 flex items-center justify-between text-[11px]">
                      <span className="font-bold text-white">{z.name}</span>
                      <span className={`font-mono text-[10px] font-bold ${txtCol}`}>
                        {z.density_label} · {(z.pcu_score ?? 0).toFixed(1)} PCU
                      </span>
                    </div>
                    <div className="mb-1.5 flex items-center justify-between font-mono text-[9px] text-[#A1A1AA]">
                      <span>Xe xác thực: {z.window_total ?? z.active_occupancy} xe/{windowLabel}</span>
                      <span>Ngưỡng cực kì cao: {heavyThresh} PCU</span>
                    </div>
                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#24242E]">
                      <div
                        className={`h-full rounded-full ${barCol}`}
                        style={{ width: `${Math.min(100, z.occupancy_percent)}%` }}
                      />
                    </div>
                    {z.congestion_reason && (
                      <div className="mt-1 text-[10px] text-[#A1A1AA]">{z.congestion_reason}</div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* 3. Congestion Banner + Ultralytics White CTA */}
        <div
          className={`rounded-2xl border p-4 shadow-lg ${
            densityLevel === "HEAVY"
              ? "border-[#FF2E54]/60 bg-gradient-to-r from-[#260A12] to-[#111116] shadow-[#FF2E54]/10"
              : densityLevel === "MODERATE"
                ? "border-[#E1FF25]/55 bg-gradient-to-r from-[#262308] to-[#111116] shadow-[#E1FF25]/10"
                : "border-[#24242E] bg-[#111116]"
          }`}
        >
          <span
            className={`inline-block rounded-full border px-2.5 py-0.5 font-mono text-[9px] font-bold ${
              densityLevel === "HEAVY"
                ? "border-[#FF2E54]/60 bg-[#FF2E54]/20 text-white"
                : densityLevel === "MODERATE"
                  ? "border-[#E1FF25]/60 bg-[#E1FF25]/20 text-[#E1FF25]"
                  : "border-white/20 bg-white/10 text-[#A1A1AA]"
            }`}
          >
            CẢNH BÁO TỰ ĐỘNG ·{" "}
            {densityLevel === "HEAVY"
              ? "MẬT ĐỘ CỰC KÌ CAO"
              : densityLevel === "MODERATE"
                ? "MẬT ĐỘ XE CAO"
                : "ĐANG GIÁM SÁT"}
          </span>
          <h4 className="mt-2 text-xs font-bold leading-snug text-white">
            {densityLevel === "HEAVY"
              ? "Cảnh báo mật độ xe cực kì cao — Đề xuất phân luồng"
              : densityLevel === "MODERATE"
                ? "Thông báo mật độ xe cao — Lưu lượng đang tăng, cần theo dõi điều tiết"
                : "Sẵn sàng gửi cảnh báo phân luồng khi mật độ vượt ngưỡng"}
          </h4>
          <button
            onClick={() =>
              handleReroute(
                (congestedLanes.length > 0 ? congestedLanes : highDensityLanes)
                  .map((l) => l.name)
                  .join(", ") || undefined,
                densityLevel === "MODERATE" ? "MODERATE" : "HEAVY"
              )
            }
            disabled={sending}
            className="mt-2.5 flex w-full items-center justify-center gap-2 rounded-lg bg-white py-2 text-xs font-bold text-[#09090B] transition hover:bg-white/90 disabled:opacity-50"
          >
            <Send className="h-3.5 w-3.5" />
            {sending ? "Đang gửi thông báo..." : "Gửi thông báo phân luồng"}
          </button>
          {sentNotice && (
            <div className="mt-2 font-mono text-[10px] text-[#E1FF25]">{sentNotice}</div>
          )}
        </div>

        {/* 4. Line Chart (15 phút/lần) */}
        <div className="flex flex-col rounded-2xl border border-[#24242E] bg-[#111116] p-4">
          <div className="mb-1.5 flex items-center justify-between">
            <h3 className="text-xs font-bold text-white">Lưu lượng theo khung giờ (15 phút/lần)</h3>
            <span className="font-mono text-[10px] text-[#71717A]">xe / 15p</span>
          </div>
          <svg viewBox="0 0 340 120" className="w-full">
            {[18, 50, 82].map((y) => (
              <line
                key={y}
                x1="28"
                y1={y}
                x2="330"
                y2={y}
                stroke="#24242E"
                strokeDasharray="4 4"
              />
            ))}
            {points.length > 1 && (() => {
              const stepX = 290 / Math.max(1, points.length - 1);
              const coords = points.map((p, i) => ({
                x: 34 + i * stepX,
                y: 94 - (p.total / maxVal) * 76,
                bucket: p.bucket,
              }));
              const linePath = coords.map((c, i) => `${i === 0 ? "M" : "L"}${c.x} ${c.y}`).join(" ");
              const areaPath = `${linePath} L${coords[coords.length - 1].x} 98 L${coords[0].x} 98 Z`;
              return (
                <>
                  <defs>
                    <linearGradient id="lineArea" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#00E5FF" stopOpacity="0.32" />
                      <stop offset="100%" stopColor="#00E5FF" stopOpacity="0.01" />
                    </linearGradient>
                  </defs>
                  <path d={areaPath} fill="url(#lineArea)" />
                  <path
                    d={linePath}
                    fill="none"
                    stroke="#00E5FF"
                    strokeWidth="2.4"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                  {coords.map((c, idx) => (
                    <g key={c.bucket + idx}>
                      <circle
                        cx={c.x}
                        cy={c.y}
                        r={idx === coords.length - 1 ? 4.5 : 3}
                        fill={idx === coords.length - 1 ? "#FF2E54" : "#E1FF25"}
                        stroke="#050507"
                        strokeWidth="1.5"
                      />
                      <text
                        x={c.x}
                        y="114"
                        textAnchor="middle"
                        fill="#71717A"
                        fontSize="9"
                        className="font-mono"
                      >
                        {c.bucket}
                      </text>
                    </g>
                  ))}
                </>
              );
            })()}
          </svg>
        </div>
      </div>
    </div>
  );
}
