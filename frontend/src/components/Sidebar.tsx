import {
  Activity,
  AlertTriangle,
  Film,
  Layers,
  LayoutGrid,
  ScanLine,
  Upload,
  Youtube,
} from "lucide-react";
import type {
  CameraItem,
  LocalVideoItem,
  OverlaySettings,
  PageView,
  TabMode,
} from "../api/client";

interface SidebarProps {
  activeTab: TabMode;
  onSelectTab: (tab: PageView) => void;
  wsOnline: boolean;
  fps: number;
  sourceTab: "video" | "youtube";
  onChangeSourceTab: (kind: "video" | "youtube") => void;
  selectedSource: string;
  onSelectSource: (source: string, cameraCode?: string) => void;
  localVideos: LocalVideoItem[];
  cameras: CameraItem[];
  onOpenSourceModal: () => void;
  onOpenDrawRoi: () => void;
  overlays: OverlaySettings;
  onToggleOverlay: (key: keyof OverlaySettings) => void;
  activeSosCount: number;
}

const NAV_ITEMS: Array<{
  key: TabMode;
  label: string;
  sub: string;
  icon: typeof LayoutGrid;
}> = [
  { key: "overview", label: "Tổng quan", sub: "Kiểm soát Thông báo", icon: LayoutGrid },
  { key: "traffic_flow", label: "Phân tích lưu lượng xe", sub: "Traffic Flow · 1 Phút", icon: Activity },
  { key: "violations", label: "Vi phạm & Biển số", sub: "Violations & LPR", icon: ScanLine },
  { key: "accident_sos", label: "Tai nạn & SOS", sub: "Accident & Emergency", icon: AlertTriangle },
];

export function Sidebar({
  activeTab,
  onSelectTab,
  wsOnline,
  fps,
  sourceTab,
  onChangeSourceTab,
  selectedSource,
  onSelectSource,
  localVideos,
  cameras,
  onOpenSourceModal,
  onOpenDrawRoi,
  overlays,
  onToggleOverlay,
  activeSosCount,
}: SidebarProps) {
  const youtubeCams = cameras.filter((c) => c.source_type === "youtube");

  return (
    <aside className="flex h-screen w-[248px] shrink-0 flex-col border-r border-[#24242E] bg-[#0A0A0E] px-4 py-5 select-none">
      {/* 1. Brand Header */}
      <div className="space-y-3">
        <button
          onClick={() => onSelectTab("home")}
          className="flex w-full items-center gap-2.5 text-left transition hover:opacity-90"
          title="Quay về Trang chủ"
        >
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#042AFF]">
            <svg width="20" height="20" viewBox="0 0 32 32" fill="none">
              <path
                d="M7 12V8.5C7 7.67 7.67 7 8.5 7H12M20 7H23.5C24.33 7 25 7.67 25 8.5V12M25 20V23.5C25 24.33 24.33 25 23.5 25H20M12 25H8.5C7.67 25 7 24.33 7 23.5V20"
                stroke="#E1FF25"
                strokeWidth="2.4"
                strokeLinecap="round"
              />
              <circle cx="16" cy="16" r="3.6" fill="#FFFFFF" />
            </svg>
          </div>
          <div>
            <div className="text-[17px] font-bold leading-tight text-white">e-Traffic AI</div>
            <div className="font-mono text-[9px] font-semibold tracking-wider text-[#A1A1AA]">
              ULTRALYTICS VISION
            </div>
          </div>
        </button>

        {/* Online - 30 FPS pill */}
        <div
          className={`flex items-center gap-2 rounded-lg border px-2.5 py-1.5 font-mono text-[11px] font-semibold ${
            wsOnline
              ? "border-[#10B981]/40 bg-[#10B981]/12 text-[#34D399]"
              : "border-[#F59E0B]/40 bg-[#F59E0B]/12 text-[#FBBF24]"
          }`}
        >
          <span
            className={`h-2 w-2 rounded-full ${
              wsOnline ? "animate-pulse bg-[#10B981]" : "bg-[#F59E0B]"
            }`}
          />
          <span>{wsOnline ? `Online · ${fps.toFixed(0)} FPS` : "Connecting Backend..."}</span>
        </div>
      </div>

      {/* 2. Input Selector (Tối ưu cho Video cục bộ & YouTube Live) */}
      <div className="mt-5 space-y-2">
        <div className="font-mono text-[10px] font-bold tracking-wider text-[#71717A]">
          NGUỒN ĐẦU VÀO
        </div>

        {/* Source Select Dropdown */}
        <div className="relative">
          <select
            value={selectedSource}
            onChange={(e) => {
              const val = e.target.value;
              const matchCam = cameras.find((c) => c.source === val);
              onSelectSource(val, matchCam?.code);
            }}
            className="w-full appearance-none rounded-lg border border-[#343442] bg-[#111116] py-2 pl-3 pr-7 text-xs font-semibold text-white outline-none transition focus:border-white/50"
          >
            {sourceTab === "video" ? (
              <>
                <optgroup label="Video cục bộ (Video mẫu & Uploads)">
                  {localVideos.map((v) => (
                    <option key={v.path} value={v.path}>
                      {v.has_saved_roi ? "✓ [ROI] " : "🎬 "}
                      {v.filename} ({v.size_mb} MB)
                    </option>
                  ))}
                </optgroup>
                {cameras.filter((c) => c.source_type !== "youtube").length > 0 && (
                  <optgroup label="Nguồn đã lưu">
                    {cameras
                      .filter((c) => c.source_type !== "youtube")
                      .map((c) => (
                        <option key={c.code} value={c.source}>
                          {c.name}
                        </option>
                      ))}
                  </optgroup>
                )}
              </>
            ) : (
              <>
                {youtubeCams.length === 0 ? (
                  <option value="">Chưa có link YouTube Live</option>
                ) : (
                  youtubeCams.map((c) => (
                    <option key={c.code} value={c.source}>
                      📺 {c.name}
                    </option>
                  ))
                )}
              </>
            )}
          </select>
          <span className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 text-[10px] text-[#A1A1AA]">
            ▾
          </span>
        </div>

        {/* 2 Quick Mode Pills: Video cục bộ | YouTube Live */}
        <div className="grid grid-cols-2 gap-1.5">
          <button
            onClick={() => onChangeSourceTab("video")}
            className={`flex items-center justify-center gap-1 rounded-md py-1.5 text-[11px] font-bold transition ${
              sourceTab === "video"
                ? "bg-white text-[#09090B]"
                : "border border-white/15 bg-white/5 text-[#A1A1AA] hover:text-white"
            }`}
          >
            <Film className="h-3 w-3" />
            Video cục bộ
          </button>
          <button
            onClick={() => onChangeSourceTab("youtube")}
            className={`flex items-center justify-center gap-1 rounded-md py-1.5 text-[11px] font-bold transition ${
              sourceTab === "youtube"
                ? "bg-white text-[#09090B]"
                : "border border-white/15 bg-white/5 text-[#A1A1AA] hover:text-white"
            }`}
          >
            <Youtube className="h-3 w-3" />
            YouTube Live
          </button>
        </div>

        {/* Secondary Glass Button: Upload Video / Paste YT */}
        <button
          onClick={onOpenSourceModal}
          className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-white/20 bg-white/10 py-2 text-[11px] font-semibold text-white transition hover:bg-white/15"
        >
          <Upload className="h-3.5 w-3.5 text-[#E1FF25]" />
          Tải Video / Dán link YT
        </button>

        {/* Draw ROI / Stop Line Button */}
        <button
          onClick={onOpenDrawRoi}
          className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-[#E1FF25]/40 bg-[#E1FF25]/10 py-2 text-[11px] font-bold text-[#E1FF25] transition hover:bg-[#E1FF25]/20"
        >
          <Layers className="h-3.5 w-3.5" />
          Vẽ vùng ROI / Vạch dừng
        </button>
      </div>

      {/* 3. Navigation Tabs (4 Phân hệ) */}
      <nav className="mt-5 flex-1 space-y-1.5">
        <div className="mb-2 font-mono text-[10px] font-bold tracking-wider text-[#71717A]">
          PHÂN HỆ GIÁM SÁT
        </div>
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const isActive = activeTab === item.key;
          return (
            <button
              key={item.key}
              onClick={() => onSelectTab(item.key)}
              className={`flex w-full items-center justify-between rounded-xl px-3 py-2.5 text-left transition ${
                isActive
                  ? "border border-white/22 bg-[#1C1C24] text-white shadow-lg shadow-black/40"
                  : "border border-transparent text-[#A1A1AA] hover:bg-white/5 hover:text-white"
              }`}
            >
              <div className="flex items-center gap-2.5">
                <Icon
                  className={`h-4 w-4 ${
                    isActive
                      ? "text-[#E1FF25]"
                      : item.key === "accident_sos"
                        ? "text-[#FF2E54]"
                        : "text-[#A1A1AA]"
                  }`}
                />
                <div>
                  <div className="text-xs font-bold leading-tight">{item.label}</div>
                  <div className="font-mono text-[9px] text-[#71717A]">{item.sub}</div>
                </div>
              </div>
              {item.key === "accident_sos" && activeSosCount > 0 && (
                <span className="rounded-full bg-[#FF2E54] px-1.5 py-0.5 font-mono text-[10px] font-bold text-white">
                  {activeSosCount}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      {/* 4. Overlay Toggles */}
      <div className="mt-4 rounded-xl border border-[#24242E] bg-[#111116] p-3">
        <div className="mb-2.5 font-mono text-[10px] font-bold tracking-wider text-[#71717A]">
          LỚP HIỂN THỊ (OVERLAY)
        </div>
        <div className="space-y-2.5">
          {(
            [
              ["show_bbox", "Bounding Box"],
              ["show_track_id", "ID xe (ByteTrack)"],
              ["show_roi_stopline", "ROI / Vạch đèn đỏ"],
            ] as const
          ).map(([key, label]) => {
            const on = overlays[key];
            return (
              <button
                key={key}
                onClick={() => onToggleOverlay(key)}
                className="flex w-full items-center justify-between text-left"
              >
                <span className="text-[11px] font-medium text-[#D4D4D8]">{label}</span>
                <span
                  className={`relative inline-flex h-[18px] w-8 items-center rounded-full transition ${
                    on ? "bg-[#E1FF25]" : "bg-[#24242E]"
                  }`}
                >
                  <span
                    className={`inline-block h-3 w-3 transform rounded-full transition ${
                      on ? "translate-x-[17px] bg-[#09090B]" : "translate-x-[3px] bg-[#71717A]"
                    }`}
                  />
                </span>
              </button>
            );
          })}
        </div>
      </div>
    </aside>
  );
}
