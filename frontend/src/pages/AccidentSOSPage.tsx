import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, PhoneCall, ShieldAlert, X } from "lucide-react";
import {
  api,
  type AccidentIncident,
  type DispatchLogItem,
  type TelemetrySnapshot,
} from "../api/client";
import { VideoFeed } from "../components/VideoFeed";

interface AccidentSOSPageProps {
  snapshot: TelemetrySnapshot;
  onStart: () => void;
  onPause: () => void;
  onResume: () => void;
  onStop: () => void;
  onDrawRoi: () => void;
  onActiveCountChange: (count: number) => void;
}

export function AccidentSOSPage({
  snapshot,
  onStart,
  onPause,
  onResume,
  onStop,
  onDrawRoi,
  onActiveCountChange,
}: AccidentSOSPageProps) {
  const [incident, setIncident] = useState<AccidentIncident | null>(null);
  const [logs, setLogs] = useState<DispatchLogItem[]>([]);
  const [countdown, setCountdown] = useState<number>(0);
  const [busy, setBusy] = useState(false);

  const loadData = useCallback(async () => {
    try {
      const [inc, lg] = await Promise.all([api.getActiveIncident(), api.getDispatchLogs(25)]);
      setIncident(inc);
      setLogs(lg);
      onActiveCountChange(inc && inc.status === "active" ? 1 : 0);
      if (inc && inc.status === "active") {
        setCountdown((prev) => (prev > 0 ? prev : inc.countdown_seconds || 15));
      } else {
        setCountdown(0);
      }
    } catch {
      // ignore
    }
  }, [onActiveCountChange]);

  useEffect(() => {
    loadData();
    const poll = window.setInterval(loadData, 4000);
    return () => window.clearInterval(poll);
  }, [loadData]);

  // Countdown 15s auto-call 115
  useEffect(() => {
    if (!incident || incident.status !== "active" || countdown <= 0) return;
    const timer = window.setTimeout(async () => {
      const next = countdown - 1;
      setCountdown(next);
      if (next === 0) {
        try {
          await api.call115Now(incident.id);
          await loadData();
        } catch {
          // ignore
        }
      }
    }, 1000);
    return () => window.clearTimeout(timer);
  }, [incident, countdown, loadData]);

  const handleCall115 = async () => {
    if (!incident) return;
    setBusy(true);
    try {
      await api.call115Now(incident.id);
      setCountdown(0);
      await loadData();
    } finally {
      setBusy(false);
    }
  };

  const handleCancel = async () => {
    if (!incident) return;
    setBusy(true);
    try {
      await api.cancelSOS(incident.id);
      setCountdown(0);
      await loadData();
    } finally {
      setBusy(false);
    }
  };

  const handleDemoTrigger = async () => {
    setBusy(true);
    try {
      const inc = await api.triggerSOS({
        camera_code: snapshot.telemetry.camera_code,
        location_name: "Ngã tư A — Trần Duy Hưng · Hoàng Minh Giám",
        severity_level: 3,
        confidence: 0.974,
        involved_track_ids: [104, 219],
      });
      setIncident(inc);
      setCountdown(inc.countdown_seconds || 15);
      await loadData();
    } finally {
      setBusy(false);
    }
  };

  const pct = incident ? Math.max(0, Math.min(100, (countdown / (incident.countdown_seconds || 15)) * 100)) : 0;

  return (
    <div className="grid h-full min-h-0 grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Left 65% (8 cols): Accident Surveillance Video */}
      <div className="flex min-h-[460px] flex-col gap-3 lg:col-span-8">
        <div className="flex items-center justify-between rounded-xl border border-[#24242E] bg-[#111116] px-4 py-2.5">
          <div className="flex items-center gap-2 text-xs">
            <ShieldAlert className="h-4 w-4 text-[#FF2E54]" />
            <span className="font-semibold text-white">Phân cấp va chạm:</span>
            <span className="rounded-full border border-[#343442] px-2 py-0.5 font-mono text-[10px] text-[#A1A1AA]">
              Mức 1
            </span>
            <span className="rounded-full border border-[#F59E0B]/50 px-2 py-0.5 font-mono text-[10px] text-[#F59E0B]">
              Mức 2
            </span>
            <span className="rounded-full border border-[#FF2E54] bg-[#FF2E54]/20 px-2 py-0.5 font-mono text-[10px] font-bold text-white">
              ● Mức 3 · NGHIÊM TRỌNG
            </span>
          </div>
          <button
            onClick={handleDemoTrigger}
            disabled={busy}
            className="rounded-lg border border-[#FF2E54]/50 bg-[#FF2E54]/15 px-3 py-1.5 text-[11px] font-bold text-[#FF8DA1] transition hover:bg-[#FF2E54]/25"
          >
            + Giả lập Tai nạn (Demo SOS)
          </button>
        </div>

        <div className="min-h-0 flex-1">
          <VideoFeed
            title="Quỹ đạo di chuyển & Phát hiện Va chạm — RF-DETR + Kinematic Filter"
            expectedMode="accident_sos"
            actionLabel="Chạy Phát hiện Tai nạn"
            badge={snapshot.telemetry.accident_active ? "VA CHẠM PHÁT HIỆN" : "GIÁM SÁT SOS"}
            badgeColor="border-[#FF2E54]/60 bg-[#FF2E54]/20 text-[#FF8DA1]"
            telemetry={snapshot.telemetry}
            lastError={snapshot.last_error}
            onStart={onStart}
            onPause={onPause}
            onResume={onResume}
            onStop={onStop}
            onDrawRoi={onDrawRoi}
          />
        </div>
      </div>

      {/* Right 35% (4 cols): Emergency Action Modal + Dispatch Log */}
      <div className="flex min-h-0 flex-col gap-4 lg:col-span-4">
        {/* 1. Red Emergency Action Modal */}
        <div
          className={`rounded-2xl border-2 p-4 shadow-2xl ${
            incident
              ? "border-[#FF2E54] bg-gradient-to-b from-[#290912] to-[#0E0E13] shadow-[#FF2E54]/20"
              : "border-[#24242E] bg-[#111116]"
          }`}
        >
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-[#FF2E54]" />
              <h3 className="text-sm font-bold text-white">CẢNH BÁO TAI NẠN KHẨN CẤP</h3>
            </div>
            {incident && (
              <span className="rounded-full bg-[#FF2E54] px-2.5 py-0.5 font-mono text-[10px] font-bold text-white">
                MỨC {incident.severity_level}
              </span>
            )}
          </div>

          {incident ? (
            <>
              <div className="flex items-center gap-3 rounded-xl border border-[#FF2E54]/30 bg-[#09090D] p-2.5">
                <div className="flex h-16 w-24 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-[#FF2E54]/50 bg-[#14141B]">
                  {incident.snapshot_url ? (
                    <img
                      src={incident.snapshot_url}
                      alt="Hiện trường tai nạn"
                      className="h-full w-full object-cover"
                    />
                  ) : (
                    <span className="font-mono text-[9px] text-[#FF8DA1]">SNAPSHOT</span>
                  )}
                </div>
                <div className="min-w-0">
                  <div className="text-xs font-bold text-[#FF2E54]">{incident.severity_label}</div>
                  <div className="truncate text-[11px] font-semibold text-white">
                    {incident.location_name}
                  </div>
                  <div className="mt-0.5 font-mono text-[10px] text-[#E1FF25]">
                    GPS: {incident.gps_lat.toFixed(4)}° N, {incident.gps_lng.toFixed(4)}° E
                  </div>
                </div>
              </div>

              {/* 15s Countdown Progress */}
              <div className="mt-3 rounded-xl border border-[#FF2E54]/40 bg-[#09090D] p-3">
                <div className="mb-1.5 flex items-center justify-between text-xs font-bold">
                  <span className="text-[#E1FF25]">
                    {incident.status === "dispatched"
                      ? "Đã kích hoạt gọi cấp cứu 115!"
                      : `Tự động gọi cấp cứu 115 sau ${countdown}s...`}
                  </span>
                  <span className="font-mono text-[11px] text-[#FF2E54]">
                    {countdown} / {incident.countdown_seconds}s
                  </span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-[#24242E]">
                  <div
                    className="h-full rounded-full bg-gradient-to-r from-[#FF2E54] to-[#E1FF25] transition-all duration-700"
                    style={{ width: `${pct}%` }}
                  />
                </div>
              </div>

              {/* 2 Large Action Buttons */}
              <div className="mt-3 space-y-2">
                <button
                  onClick={handleCall115}
                  disabled={busy}
                  className="flex w-full items-center justify-center gap-2 rounded-xl bg-[#FF2E54] py-3 text-xs font-bold text-white shadow-lg shadow-[#FF2E54]/40 transition hover:bg-[#ff1943] disabled:opacity-50"
                >
                  <PhoneCall className="h-4 w-4" />
                  GỌI 115 NGAY LẬP TỨC
                </button>
                <button
                  onClick={handleCancel}
                  disabled={busy}
                  className="flex w-full items-center justify-center gap-1.5 rounded-xl border border-white/25 bg-white/10 py-2.5 text-xs font-semibold text-white transition hover:bg-white/15 disabled:opacity-50"
                >
                  <X className="h-3.5 w-3.5" />
                  HỦY BÁO ĐỘNG (Báo nhầm)
                </button>
              </div>
            </>
          ) : (
            <div className="rounded-xl border border-[#24242E] bg-[#0A0A0E] p-5 text-center">
              <div className="text-xs font-semibold text-white">Không có sự cố tai nạn đang kích hoạt</div>
              <p className="mt-1 text-[11px] text-[#71717A]">
                Hệ thống sẽ tự động bật cảnh báo đỏ và đếm ngược 15 giây khi phát hiện va chạm, hoặc
                bấm <strong>Giả lập Tai nạn (Demo SOS)</strong> để kiểm thử.
              </p>
            </div>
          )}
        </div>

        {/* 2. Dispatch Log (Celery / Twilio / Telegram) */}
        <div className="flex min-h-0 flex-1 flex-col rounded-2xl border border-[#24242E] bg-[#111116] p-4">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-xs font-bold text-white">Nhật ký phản hồi tự động</h3>
            <span className="rounded-full border border-white/20 bg-white/10 px-2 py-0.5 font-mono text-[9px] font-bold text-white">
              CELERY · TWILIO
            </span>
          </div>
          <div className="flex-1 space-y-2 overflow-y-auto pr-1">
            {logs.length === 0 ? (
              <div className="py-6 text-center text-xs text-[#71717A]">Chưa có nhật ký điều phối.</div>
            ) : (
              logs.map((lg) => {
                const col =
                  lg.channel === "TWILIO_115"
                    ? "border-[#10B981]/40 text-[#34D399]"
                    : lg.channel === "TELEGRAM_CSGT"
                      ? "border-[#00E5FF]/40 text-[#00E5FF]"
                      : "border-[#343442] text-[#A1A1AA]";
                const ts = new Date(lg.created_at).toLocaleTimeString("vi-VN", { hour12: false });
                return (
                  <div key={lg.id} className={`rounded-xl border bg-[#0A0A0E] p-2.5 ${col.split(" ")[0]}`}>
                    <div className="mb-1 flex items-center justify-between font-mono text-[10px]">
                      <span className={`font-bold ${col.split(" ")[1]}`}>
                        [{ts}] {lg.channel}
                      </span>
                      <span className="uppercase text-[#A1A1AA]">{lg.status}</span>
                    </div>
                    <p className="text-[11px] leading-relaxed text-[#D4D4D8]">{lg.message}</p>
                  </div>
                );
              })
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
