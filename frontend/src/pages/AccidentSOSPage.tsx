import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, Eye, MapPin, X } from "lucide-react";
import {
  api,
  type AccidentIncident,
  type DispatchLogItem,
  type TelemetrySnapshot,
} from "../api/client";
import { ImagePreviewModal, type ImagePreviewMetaItem } from "../components/ImagePreviewModal";
import { VideoFeed } from "../components/VideoFeed";

function stripHtmlTags(raw?: string | null): string {
  if (!raw) return "";
  return raw
    .replace(/<[^>]+>/g, "")
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&#x27;|&#39;/g, "'")
    .replace(/\s*\n+\s*/g, " · ")
    .replace(/\s{2,}/g, " ")
    .trim();
}

interface AccidentPreviewState {
  title: string;
  subtitle?: string;
  badge?: string;
  snapshotUrl?: string | null;
  meta: ImagePreviewMetaItem[];
}

interface AccidentSOSPageProps {
  snapshot: TelemetrySnapshot;
  currentLocation: string;
  onStart: () => void;
  onPause: () => void;
  onResume: () => void;
  onStop: () => void;
  onDrawRoi: () => void;
  onActiveCountChange: (count: number) => void;
}

export function AccidentSOSPage({
  snapshot,
  currentLocation,
  onStart,
  onPause,
  onResume,
  onStop,
  onDrawRoi,
  onActiveCountChange,
}: AccidentSOSPageProps) {
  const [incident, setIncident] = useState<AccidentIncident | null>(null);
  const [logs, setLogs] = useState<DispatchLogItem[]>([]);
  const [preview, setPreview] = useState<AccidentPreviewState | null>(null);
  const [busy, setBusy] = useState(false);

  const loadData = useCallback(async () => {
    try {
      const [inc, lg] = await Promise.all([api.getActiveIncident(), api.getDispatchLogs(25)]);
      setIncident(inc);
      setLogs(lg);
      onActiveCountChange(inc && inc.status === "active" ? 1 : 0);
    } catch {
      // ignore
    }
  }, [onActiveCountChange]);

  useEffect(() => {
    loadData();
    const poll = window.setInterval(loadData, 4000);
    return () => window.clearInterval(poll);
  }, [loadData]);

  const handleCancel = async () => {
    if (!incident) return;
    setBusy(true);
    try {
      await api.cancelSOS(incident.id);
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
        location_name: currentLocation || snapshot.telemetry.location_name || "Chưa cập nhật địa chỉ",
        confidence: 0.974,
        involved_track_ids: [104, 219],
      });
      setIncident(inc);
      await loadData();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="grid h-full min-h-0 grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Left 65% (8 cols): Accident Surveillance Video */}
      <div className="flex min-h-[460px] flex-col gap-3 lg:col-span-8">

        <div className="min-h-0 flex-1">
          <VideoFeed
            title="Quỹ đạo di chuyển & Phát hiện Va chạm — RF-DETR + Kinematic Filter"
            expectedMode="accident_sos"
            actionLabel="Chạy Phát hiện Tai nạn"
            badge={snapshot.telemetry.accident_active ? "VA CHẠM PHÁT HIỆN" : "GIÁM SÁT SOS"}
            badgeColor="border-red-500/35 bg-red-500/10 text-red-300"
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
          className={`rounded-2xl border p-4 ${
            incident
              ? "border-red-500/45 bg-[#191113]"
              : "border-white/[0.08] bg-[#121216]"
          }`}
        >
          <div className="mb-3 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-red-400" />
              <h3 className="text-sm font-semibold text-white">CẢNH BÁO TAI NẠN KHẨN CẤP</h3>
            </div>
            
          </div>

          {incident ? (
            <>
              <button
                type="button"
                onClick={() =>
                  setPreview({
                    title: "Ảnh hiện trường Tai nạn giao thông",
                    subtitle: `Ghi nhận lúc ${new Date(incident.detected_at).toLocaleString("vi-VN", { hour12: false })} · Camera ${incident.camera_code}`,
                    badge: "SOS KHẨN CẤP",
                    snapshotUrl: incident.snapshot_url,
                    meta: [
                      { label: "Địa điểm", value: incident.location_name },
                      { label: "Camera", value: incident.camera_code },
                      { label: "Độ tin cậy", value: `${(incident.confidence * 100).toFixed(1)}%` },
                      { label: "Trạng thái", value: incident.status.toUpperCase() },
                    ],
                  })
                }
                title="Nhấn để phóng to ảnh hiện trường tai nạn"
                className="group flex w-full items-center gap-3 rounded-xl border border-white/[0.08] bg-[#0D0D10] p-2.5 text-left transition hover:border-red-400/50 hover:bg-[#14141A]"
              >
                <div className="relative flex h-16 w-24 shrink-0 items-center justify-center overflow-hidden rounded-lg border border-white/[0.10] bg-[#14141B]">
                  {incident.snapshot_url ? (
                    <img
                      src={incident.snapshot_url}
                      alt="Hiện trường tai nạn"
                      className="h-full w-full object-cover transition group-hover:scale-105"
                    />
                  ) : (
                    <span className="font-mono text-[9px] text-[#71717A]">SNAPSHOT</span>
                  )}
                  <span className="absolute bottom-1 right-1 rounded bg-black/75 p-0.5 text-white opacity-0 transition group-hover:opacity-100">
                    <Eye className="h-3 w-3" />
                  </span>
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-2">
                    <div className="text-xs font-semibold text-red-400">Phát hiện tai nạn giao thông</div>
                    <span className="text-[10px] font-medium text-[#A1A1AA] group-hover:text-white">
                      Xem ảnh
                    </span>
                  </div>
                  <div className="mt-0.5 flex items-start gap-1 text-[11px] font-medium text-white">
                    <MapPin className="mt-0.5 h-3 w-3 shrink-0 text-[#A1A1AA]" />
                    <span className="line-clamp-2">{incident.location_name}</span>
                  </div>
                </div>
              </button>

              {/* Action Button */}
              <div className="mt-3">
                <button
                  onClick={handleCancel}
                  disabled={busy}
                  className="flex w-full items-center justify-center gap-1.5 rounded-xl border border-white/[0.12] bg-[#1C1C22] py-2.5 text-xs font-semibold text-[#E4E4E7] transition hover:bg-[#26262E] disabled:opacity-50"
                >
                  <X className="h-3.5 w-3.5" />
                  ĐÓNG / HỦY BÁO ĐỘNG
                </button>
              </div>
            </>
          ) : (
            <div className="rounded-xl border border-white/[0.06] bg-[#0D0D10] p-5 text-center">
              <div className="text-xs font-semibold text-white">Không có sự cố tai nạn đang kích hoạt</div>
              <p className="mt-1 text-[11px] text-[#71717A]">
                Hệ thống sẽ tự động bật cảnh báo và gửi ảnh hiện trường qua Telegram khi phát hiện va chạm, hoặc
                bấm <strong>Giả lập Tai nạn (Demo SOS)</strong> để kiểm thử.
              </p>
            </div>
          )}
        </div>

        {/* 2. Dispatch Log */}
        <div className="flex min-h-0 flex-1 flex-col rounded-2xl border border-white/[0.08] bg-[#121216] p-4">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-xs font-semibold text-white">Nhật ký phản hồi tự động</h3>
            <span className="rounded-md border border-white/[0.12] bg-white/[0.05] px-2 py-0.5 font-mono text-[9px] font-semibold text-[#A1A1AA]">
              CELERY · TELEGRAM
            </span>
          </div>
          <div className="flex-1 space-y-2 overflow-y-auto pr-1">
            {logs.length === 0 ? (
              <div className="py-6 text-center text-xs text-[#71717A]">Chưa có nhật ký cảnh báo.</div>
            ) : (
              logs.map((lg) => {
                const col =
                  lg.channel === "TELEGRAM_CSGT"
                    ? "border-blue-500/25 text-blue-300"
                    : "border-white/[0.08] text-[#A1A1AA]";
                const ts = new Date(lg.created_at).toLocaleTimeString("vi-VN", { hour12: false });
                const fullTime = new Date(lg.created_at).toLocaleString("vi-VN", { hour12: false });
                return (
                  <button
                    key={lg.id}
                    type="button"
                    onClick={() =>
                      setPreview({
                        title: `Ảnh cảnh báo Tai nạn${lg.incident_id ? ` #${lg.incident_id}` : ""}`,
                        subtitle: `${fullTime} · Kênh ${lg.channel}`,
                        badge: lg.status.toUpperCase(),
                        snapshotUrl: lg.snapshot_url,
                        meta: [
                          { label: "Địa điểm", value: lg.location_name || currentLocation || "Chưa cập nhật" },
                          { label: "Kênh gửi", value: lg.channel },
                          { label: "Thời gian", value: fullTime },
                          { label: "Chế độ", value: lg.mode.toUpperCase() },
                        ],
                      })
                    }
                    title="Nhấn để xem ảnh hiện trường đã ghi lại"
                    className={`group w-full rounded-xl border bg-[#0D0D10] p-2.5 text-left transition hover:border-white/30 hover:bg-[#14141B] ${col.split(" ")[0]}`}
                  >
                    <div className="mb-1 flex items-center justify-between gap-2 font-mono text-[10px]">
                      <span className={`font-semibold ${col.split(" ")[1]}`}>
                        [{ts}] {lg.channel}
                      </span>
                      <div className="flex items-center gap-1.5">
                        {lg.snapshot_url && (
                          <span className="flex items-center gap-0.5 rounded bg-white/10 px-1.5 py-0.5 text-[9px] font-sans font-semibold text-white">
                            <Eye className="h-2.5 w-2.5" />
                            Ảnh
                          </span>
                        )}
                        <span className="uppercase text-[#71717A]">{lg.status}</span>
                      </div>
                    </div>
                    <p className="text-[11px] leading-relaxed text-[#D4D4D8]">{stripHtmlTags(lg.message)}</p>
                  </button>
                );
              })
            )}
          </div>
        </div>
      </div>

      <ImagePreviewModal
        open={Boolean(preview)}
        onClose={() => setPreview(null)}
        title={preview?.title || ""}
        subtitle={preview?.subtitle}
        badge={preview?.badge}
        images={[
          {
            label: "Ảnh hiện trường tai nạn được ghi lại",
            url: preview?.snapshotUrl,
            emptyText: "Bản ghi cảnh báo này không có ảnh hiện trường đi kèm.",
          },
        ]}
        meta={preview?.meta || []}
      />
    </div>
  );
}
