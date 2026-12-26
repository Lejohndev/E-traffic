import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowUpRight,
  Bell,
  CheckCircle2,
  Clock,
  Columns3,
  ListFilter,
  RefreshCw,
  ScanLine,
  Search,
  Send,
  ShieldAlert,
  X,
  XCircle,
} from "lucide-react";
import {
  api,
  type AccidentIncident,
  type DispatchLogItem,
  type LiveEventItem,
  type OverviewKPIs,
  type TabMode,
  type TelemetrySnapshot,
  type ViolationItem,
} from "../api/client";

interface OverviewPageProps {
  snapshot: TelemetrySnapshot;
  onNavigateTab: (tab: TabMode) => void;
}

type StreamCategory = "all" | "congestion" | "violations" | "accidents";

interface UnifiedAlert {
  id: string;
  category: Exclude<StreamCategory, "all">;
  severity: "danger" | "warning" | "info" | "success";
  badge: string;
  title: string;
  description: string;
  timestamp: string;
  plate?: string | null;
  camera?: string;
  imageUrl?: string | null;
  targetTab: TabMode;
}

const CONGESTION_TYPES = new Set([
  "CONGESTION_ALERT",
  "HIGH_DENSITY_ALERT",
  "REROUTE_DISPATCHED",
  "DENSITY_CHANGED",
]);

const ACCIDENT_TYPES = new Set([
  "ACCIDENT_CONFIRMED",
  "ACCIDENT_DETECTED",
  "SOS_DISPATCHED",
  "SOS_CANCELLED",
  "EMERGENCY_115",
]);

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

function formatTime(iso: string): string {
  try {
    return new Date(iso).toLocaleString("vi-VN", {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      day: "2-digit",
      month: "2-digit",
      hour12: false,
    });
  } catch {
    return iso;
  }
}

export function OverviewPage({ snapshot, onNavigateTab }: OverviewPageProps) {
  const [kpis, setKpis] = useState<OverviewKPIs | null>(null);
  const [events, setEvents] = useState<LiveEventItem[]>([]);
  const [violations, setViolations] = useState<ViolationItem[]>([]);
  const [activeIncident, setActiveIncident] = useState<AccidentIncident | null>(null);
  const [dispatchLogs, setDispatchLogs] = useState<DispatchLogItem[]>([]);
  const [loading, setLoading] = useState(false);

  const [category, setCategory] = useState<StreamCategory>("all");
  const [viewMode, setViewMode] = useState<"columns" | "timeline">("columns");
  const [searchQuery, setSearchQuery] = useState("");
  const [previewImg, setPreviewImg] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [k, ev, viols, inc, logs] = await Promise.all([
        api.getOverviewKPIs().catch(() => null),
        api.getOverviewEvents(50).catch(() => [] as LiveEventItem[]),
        api.getViolations().catch(() => [] as ViolationItem[]),
        api.getActiveIncident().catch(() => null),
        api.getDispatchLogs(25).catch(() => [] as DispatchLogItem[]),
      ]);
      if (k) setKpis(k);
      setEvents(ev);
      setViolations(viols);
      setActiveIncident(inc);
      setDispatchLogs(logs);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadAll();
    const id = window.setInterval(loadAll, 4000);
    return () => window.clearInterval(id);
  }, [loadAll]);

  const t = snapshot.telemetry;

  // Hợp nhất sự kiện WebSocket realtime + lịch sử REST (khử trùng theo id)
  const mergedLiveEvents = useMemo(() => {
    const map = new Map<string, LiveEventItem>();
    for (const ev of snapshot.events) map.set(ev.id, ev);
    for (const ev of events) {
      if (!map.has(ev.id)) map.set(ev.id, ev);
    }
    return Array.from(map.values()).sort(
      (a, b) => new Date(b.timestamp).getTime() - new Date(a.timestamp).getTime()
    );
  }, [snapshot.events, events]);

  // 1. Luồng thông báo Mật độ & Ùn tắc
  const congestionAlerts = useMemo(() => {
    const list: UnifiedAlert[] = [];

    // Thêm cảnh báo tức thời từ các làn đang vượt ngưỡng nếu Traffic Flow đang chạy
    if (t.running && t.mode === "traffic_flow" && t.zones_density) {
      for (const z of t.zones_density) {
        if (z.density_level === "HEAVY" || z.density_level === "MODERATE") {
          list.push({
            id: `live_lane_${z.zone_id}`,
            category: "congestion",
            severity: z.density_level === "HEAVY" ? "danger" : "warning",
            badge: z.density_level === "HEAVY" ? "MẬT ĐỘ CỰC KÌ CAO" : "MẬT ĐỘ XE CAO",
            title: `${z.name} · ${(z.pcu_score ?? 0).toFixed(1)} PCU`,
            description:
              z.congestion_reason ||
              `${z.window_total ?? z.active_occupancy} xe đã xác thực trên ${z.name}`,
            timestamp: new Date().toISOString(),
            camera: t.camera_code,
            targetTab: "traffic_flow",
          });
        }
      }
    }

    for (const ev of mergedLiveEvents) {
      if (CONGESTION_TYPES.has(ev.event_type)) {
        list.push({
          id: ev.id,
          category: "congestion",
          severity: ev.severity,
          badge:
            ev.event_type === "CONGESTION_ALERT"
              ? "MẬT ĐỘ CỰC KÌ CAO"
              : ev.event_type === "HIGH_DENSITY_ALERT"
                ? "MẬT ĐỘ XE CAO"
                : "PHÂN LUỒNG",
          title: ev.title,
          description: ev.description,
          timestamp: ev.timestamp,
          camera: ev.camera_code,
          targetTab: "traffic_flow",
        });
      }
    }
    return list;
  }, [t, mergedLiveEvents]);

  // 2. Luồng thông báo Vượt đèn đỏ & Biển số
  const violationAlerts = useMemo(() => {
    return violations.map<UnifiedAlert & { raw: ViolationItem }>((v) => ({
      id: `viol_${v.id}`,
      category: "violations",
      severity: v.status === "dismissed" ? "info" : "danger",
      badge: v.status === "verified" ? "ĐÃ XÁC NHẬN" : v.status === "dismissed" ? "ĐÃ BỎ QUA" : "VƯỢT ĐÈN ĐỎ",
      title: `Biển số ${v.license_plate || "CHƯA RÕ"}`,
      description: `${v.vehicle_type} · OCR ${(v.ocr_confidence * 100).toFixed(0)}% · Đèn ${v.light_state}`,
      timestamp: v.occurred_at,
      plate: v.license_plate,
      camera: v.camera_code,
      imageUrl: v.scene_image_url || v.plate_image_url,
      targetTab: "violations",
      raw: v,
    }));
  }, [violations]);

  // 3. Luồng thông báo Phát hiện Tai nạn
  const accidentAlerts = useMemo(() => {
    const list: UnifiedAlert[] = [];
    if (activeIncident && activeIncident.status !== "cancelled") {
      list.push({
        id: `active_inc_${activeIncident.id}`,
        category: "accidents",
        severity: "danger",
        badge: activeIncident.status === "dispatched" ? "ĐÃ GỬI CẢNH BÁO" : "TAI NẠN KHẨN CẤP",
        title: `Phát hiện tai nạn · ${activeIncident.location_name}`,
        description: `Độ tin cậy ${(activeIncident.confidence * 100).toFixed(1)}% · Trạng thái: ${activeIncident.status}`,
        timestamp: activeIncident.detected_at,
        camera: activeIncident.camera_code,
        imageUrl: activeIncident.snapshot_url,
        targetTab: "accident_sos",
      });
    }

    for (const ev of mergedLiveEvents) {
      if (ACCIDENT_TYPES.has(ev.event_type)) {
        list.push({
          id: ev.id,
          category: "accidents",
          severity: ev.severity,
          badge: "TAI NẠN",
          title: ev.title,
          description: ev.description,
          timestamp: ev.timestamp,
          camera: ev.camera_code,
          targetTab: "accident_sos",
        });
      }
    }

    for (const log of dispatchLogs) {
      if (log.channel.includes("TELEGRAM") || log.incident_id) {
        list.push({
          id: `log_${log.id}`,
          category: "accidents",
          severity: "warning",
          badge: `${log.channel} (${log.mode})`,
          title: log.status === "sent" || log.status === "success" ? "Đã gửi cảnh báo Telegram" : `Nhật ký cảnh báo · ${log.status}`,
          description: stripHtmlTags(log.message),
          timestamp: log.created_at,
          targetTab: "accident_sos",
        });
      }
    }
    return list;
  }, [activeIncident, mergedLiveEvents, dispatchLogs]);

  // Lọc theo từ khóa tìm kiếm
  const q = searchQuery.trim().toLowerCase();
  const matchSearch = useCallback(
    (a: UnifiedAlert) => {
      if (!q) return true;
      return (
        a.title.toLowerCase().includes(q) ||
        a.description.toLowerCase().includes(q) ||
        (a.plate || "").toLowerCase().includes(q) ||
        (a.camera || "").toLowerCase().includes(q) ||
        a.badge.toLowerCase().includes(q)
      );
    },
    [q]
  );

  const filteredCongestion = useMemo(() => congestionAlerts.filter(matchSearch), [congestionAlerts, matchSearch]);
  const filteredViolations = useMemo(() => violationAlerts.filter(matchSearch), [violationAlerts, matchSearch]);
  const filteredAccidents = useMemo(() => accidentAlerts.filter(matchSearch), [accidentAlerts, matchSearch]);

  const timelineAlerts = useMemo(() => {
    const all: UnifiedAlert[] = [];
    if (category === "all" || category === "congestion") all.push(...filteredCongestion);
    if (category === "all" || category === "violations") all.push(...filteredViolations);
    if (category === "all" || category === "accidents") all.push(...filteredAccidents);
    return all.sort((a, b) => new Date(b.timestamp).getTime() - new Date(a.timestamp).getTime());
  }, [category, filteredCongestion, filteredViolations, filteredAccidents]);

  const handleQuickViolationStatus = async (id: number, status: ViolationItem["status"]) => {
    setBusyId(id);
    try {
      await api.updateViolationStatus(id, status);
      await loadAll();
    } finally {
      setBusyId(null);
    }
  };

  const totalAlerts = congestionAlerts.length + violationAlerts.length + accidentAlerts.length;
  const pendingViolations = violations.filter((v) => v.status === "pending").length;

  const summaryCards: Array<{
    key: StreamCategory;
    title: string;
    badge: string;
    badgeCls: string;
    value: string;
    valueCls: string;
    sub: string;
    bar: string;
  }> = [
    {
      key: "all",
      title: "Tổng thông báo hội tụ",
      badge: t.running ? `LIVE · ${t.mode.toUpperCase()}` : "HỘI TỤ 3 LUỒNG",
      badgeCls: "border-white/[0.12] bg-white/[0.06] text-[#E4E4E7]",
      value: String(totalAlerts).padStart(2, "0"),
      valueCls: "font-mono text-[#FAFAFA]",
      sub: t.running
        ? `Luồng AI đang chạy (${t.fps.toFixed(0)} FPS) — tự động cập nhật`
        : "Tất cả thông báo từ 3 phân hệ AI hội tụ tại đây",
      bar: "#A1A1AA",
    },
    {
      key: "congestion",
      title: "Thông báo Mật độ & Ùn tắc",
      badge: t.running && t.mode === "traffic_flow" ? t.density_label.toUpperCase() : "PCU · LÀN",
      badgeCls: "border-amber-500/25 bg-amber-500/10 text-amber-300",
      value: String(congestionAlerts.length).padStart(2, "0"),
      valueCls: "font-mono text-[#FAFAFA]",
      sub:
        t.running && t.mode === "traffic_flow"
          ? `Hiện tại: ${(t.pcu_total ?? 0).toFixed(1)} PCU · ${t.window_total ?? 0} xe xác thực`
          : "Cảnh báo mật độ xe cao & cực kì cao theo từng làn",
      bar: "#A1A1AA",
    },
    {
      key: "violations",
      title: "Vượt đèn đỏ & Biển số (LPR)",
      badge: pendingViolations > 0 ? `${pendingViolations} CHỜ DUYỆT` : "PADDLEOCR",
      badgeCls: "border-white/[0.12] bg-white/[0.06] text-[#D4D4D8]",
      value: String(Math.max(violations.length, kpis?.red_light_violations_today ?? 0)).padStart(2, "0"),
      valueCls: "font-mono text-[#FAFAFA]",
      sub: "Nhận diện biển số tự động & duyệt nhanh ngay tại đây",
      bar: "#A1A1AA",
    },
    {
      key: "accidents",
      title: "Phát hiện Tai nạn & Cảnh báo",
      badge: activeIncident ? "CẢNH BÁO TAI NẠN" : "GIÁM SÁT 24/7",
      badgeCls: "border-red-500/30 bg-red-500/10 text-red-300",
      value: String(Math.max(accidentAlerts.length, kpis?.accidents_today ?? 0)).padStart(2, "0"),
      valueCls: "font-mono text-red-400",
      sub: activeIncident
        ? `Đang có sự cố tai nạn tại ${activeIncident.location_name}`
        : "Thông báo va chạm & cảnh báo Telegram tự động",
      bar: "#A1A1AA",
    },
  ];

  return (
    <div className="flex h-full flex-col gap-4">
      {/* Row 1: 4 Summary Filter Cards */}
      <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 xl:grid-cols-4">
        {summaryCards.map((c) => {
          const selected = category === c.key;
          return (
            <button
              key={c.key}
              type="button"
              onClick={() => setCategory(c.key)}
              className={`flex flex-col justify-between gap-2 rounded-2xl border p-4 text-left transition ${
                selected
                  ? "border-white/45 bg-[#181822] shadow-lg shadow-black/40"
                  : "border-[#24242E] bg-[#111116] hover:border-white/25"
              }`}
            >
              <div className="flex w-full items-center justify-between gap-2">
                <span className="text-[11px] font-medium text-[#A1A1AA]">{c.title}</span>
                <span className={`rounded-full border px-2 py-0.5 font-mono text-[9px] font-bold ${c.badgeCls}`}>
                  {c.badge}
                </span>
              </div>
              <div className={`text-[28px] font-bold leading-none ${c.valueCls}`}>{c.value}</div>
              <div className="line-clamp-1 text-[11px] text-[#71717A]">{c.sub}</div>
            </button>
          );
        })}
      </div>

      {/* Row 2: Control Toolbar (Filter + Search + View Switch + Refresh) */}
      <div className="flex flex-wrap items-center justify-between gap-2.5 rounded-2xl border border-[#24242E] bg-[#111116] px-4 py-2.5">
        <div className="flex flex-wrap items-center gap-1.5">
          {(
            [
              ["all", "Tất cả", totalAlerts],
              ["congestion", "Mật độ & Ùn tắc", congestionAlerts.length],
              ["violations", "Vượt đèn đỏ & Biển số", violationAlerts.length],
              ["accidents", "Tai nạn & SOS", accidentAlerts.length],
            ] as const
          ).map(([key, label, count]) => (
            <button
              key={key}
              type="button"
              onClick={() => {
                setCategory(key);
                if (key !== "all") setViewMode("timeline");
              }}
              className={`flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[11px] font-bold transition ${
                category === key
                  ? "bg-white text-[#09090B]"
                  : "border border-[#24242E] bg-[#18181F] text-[#A1A1AA] hover:text-white"
              }`}
            >
              <span>{label}</span>
              <span
                className={`rounded-full px-1.5 py-0.2 font-mono text-[10px] ${
                  category === key ? "bg-black/15 text-[#09090B]" : "bg-white/10 text-[#D4D4D8]"
                }`}
              >
                {count}
              </span>
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#71717A]" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Tìm biển số, tên làn, sự cố..."
              className="w-52 rounded-lg border border-[#24242E] bg-[#18181F] py-1.5 pl-8 pr-3 text-xs text-white placeholder-[#71717A] outline-none focus:border-white/40"
            />
          </div>

          <div className="flex rounded-lg border border-[#24242E] bg-[#18181F] p-0.5">
            <button
              type="button"
              onClick={() => {
                setViewMode("columns");
                setCategory("all");
              }}
              className={`flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-bold transition ${
                viewMode === "columns" ? "bg-white text-[#09090B]" : "text-[#A1A1AA] hover:text-white"
              }`}
            >
              <Columns3 className="h-3.5 w-3.5" />
              3 Luồng
            </button>
            <button
              type="button"
              onClick={() => setViewMode("timeline")}
              className={`flex items-center gap-1 rounded-md px-2.5 py-1 text-[11px] font-bold transition ${
                viewMode === "timeline" ? "bg-white text-[#09090B]" : "text-[#A1A1AA] hover:text-white"
              }`}
            >
              <ListFilter className="h-3.5 w-3.5" />
              Dòng thời gian
            </button>
          </div>

          <button
            type="button"
            onClick={loadAll}
            disabled={loading}
            className="flex items-center gap-1.5 rounded-lg border border-[#24242E] bg-[#18181F] px-3 py-1.5 text-[11px] font-semibold text-white transition hover:border-white/30 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Làm mới
          </button>
        </div>
      </div>

      {/* Row 3: Converged Alert Streams */}
      {viewMode === "columns" ? (
        <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 lg:grid-cols-3">
          {/* Cột 1: Mật độ & Ùn tắc */}
          <section className="flex min-h-[380px] flex-col rounded-2xl border border-white/[0.08] bg-[#121216] p-4">
            <div className="mb-3 flex items-center justify-between border-b border-white/[0.08] pb-2.5">
              <div className="flex items-center gap-2">
                <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-white/[0.06] text-[#E4E4E7]">
                  <Activity className="h-4 w-4" />
                </span>
                <div>
                  <h2 className="text-xs font-semibold text-white">Mật độ xe &amp; Ùn tắc</h2>
                  <p className="font-mono text-[10px] text-[#71717A]">
                    {filteredCongestion.length} thông báo · PCU theo làn
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => onNavigateTab("traffic_flow")}
                className="flex items-center gap-1 rounded-lg border border-white/[0.12] bg-[#1C1C22] px-2.5 py-1 text-[10px] font-semibold text-[#E4E4E7] transition hover:bg-[#26262E]"
              >
                Mở tab
                <ArrowUpRight className="h-3 w-3" />
              </button>
            </div>

            <div className="flex-1 space-y-2.5 overflow-y-auto pr-1">
              {filteredCongestion.length === 0 ? (
                <div className="rounded-xl border border-dashed border-white/[0.08] bg-white/[0.02] p-5 text-center text-xs text-[#71717A]">
                  Chưa có cảnh báo mật độ xe cao / cực kì cao nào.
                </div>
              ) : (
                filteredCongestion.map((item) => (
                  <div
                    key={item.id}
                    className={`rounded-xl border p-3 ${
                      item.severity === "danger"
                        ? "border-red-500/30 bg-red-500/[0.06]"
                        : "border-amber-500/25 bg-amber-500/[0.05]"
                    }`}
                  >
                    <div className="mb-1 flex items-center justify-between gap-2 font-mono text-[9px]">
                      <span
                        className={`rounded-md px-2 py-0.5 font-semibold ${
                          item.severity === "danger"
                            ? "bg-red-500/20 text-red-300"
                            : "bg-amber-500/20 text-amber-300"
                        }`}
                      >
                        {item.badge}
                      </span>
                      <span className="flex items-center gap-1 text-[#A1A1AA]">
                        <Clock className="h-2.5 w-2.5" />
                        {formatTime(item.timestamp)}
                      </span>
                    </div>
                    <div className="text-xs font-semibold text-white">{item.title}</div>
                    <div className="mt-0.5 text-[11px] text-[#A1A1AA]">{item.description}</div>
                    <div className="mt-2 flex items-center justify-between">
                      <span className="font-mono text-[9px] text-[#71717A]">{item.camera || "cam_tuyen_duong"}</span>
                      <button
                        type="button"
                        onClick={() => onNavigateTab("traffic_flow")}
                        className="flex items-center gap-1 text-[10px] font-semibold text-[#E4E4E7] hover:text-white hover:underline"
                      >
                        <Send className="h-2.5 w-2.5" />
                        Kiểm tra làn
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>
          </section>

          {/* Cột 2: Vượt đèn đỏ & Biển số */}
          <section className="flex min-h-[380px] flex-col rounded-2xl border border-white/[0.08] bg-[#121216] p-4">
            <div className="mb-3 flex items-center justify-between border-b border-white/[0.08] pb-2.5">
              <div className="flex items-center gap-2">
                <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-white/[0.06] text-[#E4E4E7]">
                  <ScanLine className="h-4 w-4" />
                </span>
                <div>
                  <h2 className="text-xs font-semibold text-white">Vượt đèn đỏ &amp; Biển số</h2>
                  <p className="font-mono text-[10px] text-[#71717A]">
                    {filteredViolations.length} vi phạm · PaddleOCR LPR
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => onNavigateTab("violations")}
                className="flex items-center gap-1 rounded-lg border border-white/[0.12] bg-[#1C1C22] px-2.5 py-1 text-[10px] font-semibold text-[#E4E4E7] transition hover:bg-[#26262E]"
              >
                Mở tab
                <ArrowUpRight className="h-3 w-3" />
              </button>
            </div>

            <div className="flex-1 space-y-2.5 overflow-y-auto pr-1">
              {filteredViolations.length === 0 ? (
                <div className="rounded-xl border border-dashed border-white/[0.08] bg-white/[0.02] p-5 text-center text-xs text-[#71717A]">
                  Chưa ghi nhận phương tiện vượt đèn đỏ nào.
                </div>
              ) : (
                filteredViolations.map((item) => {
                  const v = item.raw;
                  return (
                    <div
                      key={item.id}
                      className="rounded-xl border border-white/[0.08] bg-[#18181E] p-3"
                    >
                      <div className="mb-1.5 flex items-center justify-between gap-2">
                        <span className="rounded-md border border-white/[0.15] bg-white/[0.06] px-2 py-0.5 font-mono text-xs font-bold tracking-wider text-white">
                          {v.license_plate || "UNKNOWN"}
                        </span>
                        <span className="font-mono text-[9px] text-[#A1A1AA]">
                          {formatTime(v.occurred_at)}
                        </span>
                      </div>
                      <div className="flex items-start justify-between gap-2.5">
                        <div className="min-w-0 flex-1">
                          <div className="text-[11px] font-medium text-[#E4E4E7]">
                            {v.vehicle_type} · OCR {(v.ocr_confidence * 100).toFixed(0)}%
                          </div>
                          <div className="mt-0.5 font-mono text-[10px] text-[#A1A1AA]">
                            Tín hiệu: <span className="font-semibold text-red-400">{v.light_state}</span> ·{" "}
                            <span
                              className={
                                v.status === "verified"
                                  ? "text-emerald-400"
                                  : v.status === "dismissed"
                                    ? "text-[#71717A]"
                                    : "text-amber-300"
                              }
                            >
                              {item.badge}
                            </span>
                          </div>
                        </div>
                        {item.imageUrl && (
                          <button
                            type="button"
                            onClick={() => setPreviewImg(item.imageUrl || null)}
                            className="h-12 w-16 shrink-0 overflow-hidden rounded-lg border border-white/[0.12] bg-black"
                            title="Xem ảnh bằng chứng"
                          >
                            <img
                              src={item.imageUrl}
                              alt={v.license_plate}
                              className="h-full w-full object-cover"
                            />
                          </button>
                        )}
                      </div>
                      {v.status === "pending" && (
                        <div className="mt-2 flex items-center gap-1.5 border-t border-white/[0.06] pt-2">
                          <button
                            type="button"
                            disabled={busyId === v.id}
                            onClick={() => handleQuickViolationStatus(v.id, "verified")}
                            className="flex flex-1 items-center justify-center gap-1 rounded-md bg-emerald-500/15 py-1 text-[10px] font-semibold text-emerald-300 transition hover:bg-emerald-500/25 disabled:opacity-50"
                          >
                            <CheckCircle2 className="h-3 w-3" />
                            Xác nhận
                          </button>
                          <button
                            type="button"
                            disabled={busyId === v.id}
                            onClick={() => handleQuickViolationStatus(v.id, "dismissed")}
                            className="flex flex-1 items-center justify-center gap-1 rounded-md bg-white/[0.05] py-1 text-[10px] font-semibold text-[#A1A1AA] transition hover:bg-white/10 hover:text-white disabled:opacity-50"
                          >
                            <XCircle className="h-3 w-3" />
                            Bỏ qua
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </div>
          </section>

          {/* Cột 3: Phát hiện Tai nạn & Cảnh báo */}
          <section className="flex min-h-[380px] flex-col rounded-2xl border border-white/[0.08] bg-[#121216] p-4">
            <div className="mb-3 flex items-center justify-between border-b border-white/[0.08] pb-2.5">
              <div className="flex items-center gap-2">
                <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-red-500/10 text-red-400">
                  <ShieldAlert className="h-4 w-4" />
                </span>
                <div>
                  <h2 className="text-xs font-semibold text-white">Phát hiện Tai nạn</h2>
                  <p className="font-mono text-[10px] text-[#71717A]">
                    {filteredAccidents.length} thông báo · Telegram
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => onNavigateTab("accident_sos")}
                className="flex items-center gap-1 rounded-lg border border-white/[0.12] bg-[#1C1C22] px-2.5 py-1 text-[10px] font-semibold text-[#E4E4E7] transition hover:bg-[#26262E]"
              >
                Mở tab
                <ArrowUpRight className="h-3 w-3" />
              </button>
            </div>

            <div className="flex-1 space-y-2.5 overflow-y-auto pr-1">
              {filteredAccidents.length === 0 ? (
                <div className="rounded-xl border border-dashed border-white/[0.08] bg-white/[0.02] p-5 text-center text-xs text-[#71717A]">
                  Không có sự cố tai nạn nào. Hệ thống đang giám sát an toàn.
                </div>
              ) : (
                filteredAccidents.map((item) => (
                  <div
                    key={item.id}
                    className={`rounded-xl border p-3 ${
                      item.severity === "danger"
                        ? "border-red-500/35 bg-red-500/[0.07]"
                        : "border-white/[0.08] bg-[#18181E]"
                    }`}
                  >
                    <div className="mb-1 flex items-center justify-between gap-2 font-mono text-[9px]">
                      <span
                        className={`rounded-md px-2 py-0.5 font-semibold ${
                          item.severity === "danger"
                            ? "bg-red-500/20 text-red-300"
                            : "bg-amber-500/15 text-amber-300"
                        }`}
                      >
                        {item.badge}
                      </span>
                      <span className="text-[#A1A1AA]">{formatTime(item.timestamp)}</span>
                    </div>
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0 flex-1">
                        <div className="text-xs font-semibold text-white">{item.title}</div>
                        <div className="mt-0.5 text-[11px] leading-snug text-[#A1A1AA]">
                          {item.description}
                        </div>
                      </div>
                      {item.imageUrl && (
                        <button
                          type="button"
                          onClick={() => setPreviewImg(item.imageUrl || null)}
                          className="h-12 w-16 shrink-0 overflow-hidden rounded-lg border border-white/[0.12] bg-black"
                        >
                          <img src={item.imageUrl} alt="Tai nạn" className="h-full w-full object-cover" />
                        </button>
                      )}
                    </div>
                    <div className="mt-2 flex justify-end">
                      <button
                        type="button"
                        onClick={() => onNavigateTab("accident_sos")}
                        className="flex items-center gap-1 text-[10px] font-semibold text-red-300 hover:underline"
                      >
                        <AlertTriangle className="h-2.5 w-2.5" />
                        Xem chi tiết tai nạn
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>
          </section>
        </div>
      ) : (
        /* Unified Chronological Timeline View */
        <div className="flex min-h-[380px] flex-1 flex-col rounded-2xl border border-[#24242E] bg-[#111116] p-4">
          <div className="mb-3 flex items-center justify-between border-b border-white/[0.08] pb-2.5">
            <div className="flex items-center gap-2">
              <Bell className="h-4 w-4 text-[#D4D4D8]" />
              <h2 className="text-xs font-semibold text-white">
                Dòng thời gian Thông báo Hội tụ ({timelineAlerts.length} sự kiện)
              </h2>
            </div>
            <span className="flex items-center gap-1.5 rounded-full border border-white/[0.12] bg-white/[0.04] px-2.5 py-0.5 font-mono text-[9px] font-semibold text-[#D4D4D8]">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
              REALTIME SYNC
            </span>
          </div>

          <div className="flex-1 space-y-2 overflow-y-auto pr-1">
            {timelineAlerts.length === 0 ? (
              <div className="rounded-xl border border-dashed border-[#24242E] p-8 text-center text-xs text-[#71717A]">
                Không tìm thấy thông báo phù hợp với bộ lọc hiện tại.
              </div>
            ) : (
              timelineAlerts.map((item) => {
                const catStyle =
                  item.category === "congestion"
                    ? "border-amber-500/30 text-amber-300 bg-amber-500/10"
                    : item.category === "violations"
                      ? "border-white/[0.15] text-[#E4E4E7] bg-white/[0.06]"
                      : "border-red-500/30 text-red-300 bg-red-500/10";
                const catLabel =
                  item.category === "congestion"
                    ? "MẬT ĐỘ & ÙN TẮC"
                    : item.category === "violations"
                      ? "VƯỢT ĐÈN ĐỎ · LPR"
                      : "TAI NẠN & SOS";
                return (
                  <div
                    key={item.id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#24242E] bg-[#18181F]/70 px-3.5 py-2.5 transition hover:border-white/20"
                  >
                    <div className="flex min-w-0 flex-1 items-start gap-3">
                      <span className={`mt-0.5 shrink-0 rounded-md border px-2 py-0.5 font-mono text-[9px] font-bold ${catStyle}`}>
                        {catLabel}
                      </span>
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-xs font-bold text-white">{item.title}</span>
                          <span className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-[9px] text-[#D4D4D8]">
                            {item.badge}
                          </span>
                        </div>
                        <div className="mt-0.5 text-[11px] text-[#A1A1AA]">{item.description}</div>
                      </div>
                    </div>

                    <div className="flex items-center gap-3">
                      {item.imageUrl && (
                        <button
                          type="button"
                          onClick={() => setPreviewImg(item.imageUrl || null)}
                          className="h-10 w-14 overflow-hidden rounded-md border border-white/15 bg-black"
                        >
                          <img src={item.imageUrl} alt="" className="h-full w-full object-cover" />
                        </button>
                      )}
                      <span className="font-mono text-[10px] text-[#71717A]">
                        {formatTime(item.timestamp)}
                      </span>
                      <button
                        type="button"
                        onClick={() => onNavigateTab(item.targetTab)}
                        className="flex items-center gap-1 rounded-lg border border-white/15 bg-white/5 px-2.5 py-1 text-[10px] font-bold text-white transition hover:bg-white/15"
                      >
                        Chi tiết
                        <ArrowUpRight className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>
      )}

      {/* Lightbox xem ảnh bằng chứng vi phạm / tai nạn */}
      {previewImg && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-6 backdrop-blur-sm"
          onClick={() => setPreviewImg(null)}
        >
          <div className="relative max-h-[85vh] max-w-4xl overflow-hidden rounded-2xl border border-white/20 bg-[#111116]">
            <button
              type="button"
              onClick={() => setPreviewImg(null)}
              className="absolute right-3 top-3 rounded-full bg-black/70 p-1.5 text-white hover:bg-black"
            >
              <X className="h-4 w-4" />
            </button>
            <img src={previewImg} alt="Bằng chứng" className="max-h-[85vh] w-auto object-contain" />
          </div>
        </div>
      )}
    </div>
  );
}
