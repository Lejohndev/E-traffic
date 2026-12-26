import {
  Activity,
  AlertTriangle,
  Film,
  Layers,
  LayoutGrid,
  Radio,
  ScanLine,
  Send,
  Upload,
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
  onOpenTelegram: () => void;
  telegramLive: boolean;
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
  onOpenTelegram,
  telegramLive,
  overlays,
  onToggleOverlay,
  activeSosCount,
}: SidebarProps) {
  const youtubeCams = cameras.filter((c) => c.source_type === "youtube");

  return (
    <aside className="flex h-screen w-[248px] shrink-0 flex-col border-r border-white/[0.08] bg-[#0D0D10] px-4 py-5 select-none">
      {/* 1. Brand Header */}
      <div className="space-y-3">
        <button
          onClick={() => onSelectTab("home")}
          className="flex w-full items-center gap-2.5 text-left transition hover:opacity-90"
          title="Quay về Trang chủ"
        >
          <img
            src="/logo.png?v=2"
            alt="e-Traffic AI Logo"
            className="brand-logo-mark h-10 w-10 shrink-0 rounded-lg object-contain"
          />
          <div>
            <div className="text-[17px] font-bold leading-tight text-white">E-Traffic</div>
            <div className="font-mono text-[9px] font-semibold tracking-wider text-[#A1A1AA]">
              ULTRALYTICS VISION
            </div>
          </div>
        </button>

        {/* Online - FPS status pill */}
       
      </div>

      {/* 2. Input Selector (Tối ưu cho Video cục bộ & URL live) */}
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
                  <option value="">Chưa có link URL/RTSP</option>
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

        {/* 2 Quick Mode Pills: Video cục bộ | URL live */}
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
            <Radio className="h-3 w-3" />
            URL/RTSP
          </button>
        </div>

        {/* Secondary Neutral Button: Upload Video / URL/RTSP */}
        <button
          onClick={onOpenSourceModal}
          className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-white/[0.12] bg-[#18181E] py-2 text-[11px] font-semibold text-[#F4F4F5] transition hover:border-white/25 hover:bg-[#22222A]"
        >
          <Upload className="h-3.5 w-3.5 text-[#D4D4D8]" />
          Tải Video / URL/RTSP
        </button>

        {/* Draw ROI / Stop Line Button */}
        <button
          onClick={onOpenDrawRoi}
          className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-white/[0.10] bg-white/[0.04] py-2 text-[11px] font-semibold text-[#E4E4E7] transition hover:border-white/25 hover:bg-white/[0.08]"
        >
          <Layers className="h-3.5 w-3.5 text-[#A1A1AA]" />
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
                      ? "text-white"
                      : item.key === "accident_sos"
                        ? "text-white/80"
                        : "text-[#71717A]"
                  }`}
                />
                <div>
                  <div className="text-xs font-semibold leading-tight">{item.label}</div>
                  <div className="font-mono text-[9px] text-[#71717A]">{item.sub}</div>
                </div>
              </div>
              {item.key === "accident_sos" && activeSosCount > 0 && (
                <span className="rounded-full bg-red-600 px-1.5 py-0.5 font-mono text-[10px] font-bold text-white">
                  {activeSosCount}
                </span>
              )}
            </button>
          );
        })}
      </nav>

      {/* 4. Overlay Toggles */}
      <div className="mt-4 rounded-xl border border-white/[0.08] bg-[#121216] p-3">
        <div className="mb-2.5 font-mono text-[10px] font-semibold tracking-wider text-[#71717A]">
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
                    on ? "bg-[#F4F4F5]" : "bg-[#27272A]"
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
