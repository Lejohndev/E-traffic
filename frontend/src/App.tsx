import { useCallback, useEffect, useState } from "react";
import { Moon, Send, Sun } from "lucide-react";
import {
  api,
  type CameraItem,
  type LocalVideoItem,
  type OverlaySettings,
  type PageView,
  type TabMode,
} from "./api/client";
import { DrawRoiModal } from "./components/DrawRoiModal";
import { Sidebar } from "./components/Sidebar";
import { SourceModal } from "./components/SourceModal";
import { TelegramModal } from "./components/TelegramModal";
import { useTelemetry } from "./hooks/useTelemetry";
import { AccidentSOSPage } from "./pages/AccidentSOSPage";
import { HomePage } from "./pages/HomePage";
import { OverviewPage } from "./pages/OverviewPage";
import { TrafficFlowPage } from "./pages/TrafficFlowPage";
import { ViolationsPage } from "./pages/ViolationsPage";

const PAGE_TITLES: Record<TabMode, { title: string; subtitle: string; badge: string }> = {
  overview: {
    title: "Trung tâm Kiểm soát Thông báo",
    subtitle: "Hội tụ thời gian thực 3 luồng cảnh báo: Mật độ & Ùn tắc · Vượt đèn đỏ & Biển số · Phát hiện Tai nạn",
    badge: "ALERT HUB · LIVE",
  },
  traffic_flow: {
    title: "Phân tích lưu lượng xe",
    subtitle: "Đếm & theo dõi phương tiện theo ID trong vùng ROI (mặc định cửa sổ 1 phút, tùy chỉnh trực tiếp)",
    badge: "FLOW · 1 MIN",
  },
  violations: {
    title: "Phát hiện Biển số & Lưu trữ Vi phạm (Vượt đèn đỏ)",
    subtitle: "Tự động bắt lỗi vượt vạch dừng khi đèn đỏ & nhận diện biển số bằng PaddleOCR",
    badge: "PADDLEOCR · LPR",
  },
  accident_sos: {
    title: "Phát hiện Tai nạn & Cảnh báo Khẩn cấp",
    subtitle: "Phân tích quỹ đạo & vận tốc tức thời — Tự động ghi nhận hiện trường & gửi cảnh báo Telegram",
    badge: "ACCIDENT MONITOR",
  },
};

export default function App() {
  const { snapshot, wsOnline } = useTelemetry();
  const [view, setView] = useState<PageView>("home");
  const [sourceTab, setSourceTab] = useState<"video" | "youtube">("video");
  const [localVideos, setLocalVideos] = useState<LocalVideoItem[]>([]);
  const [cameras, setCameras] = useState<CameraItem[]>([]);
  const [selectedSource, setSelectedSource] = useState<string>("");
  const [selectedCameraCode, setSelectedCameraCode] = useState<string>("cam_nga_tu_a");
  const [selectedLocation, setSelectedLocation] = useState<string>("");
  const [overlays, setOverlays] = useState<OverlaySettings>({
    show_bbox: true,
    show_track_id: true,
    show_roi_stopline: true,
  });
  const [sourceModalOpen, setSourceModalOpen] = useState(false);
  const [drawRoiOpen, setDrawRoiOpen] = useState(false);
  const [telegramModalOpen, setTelegramModalOpen] = useState(false);
  const [telegramLive, setTelegramLive] = useState(false);
  const [activeSosCount, setActiveSosCount] = useState(0);
  const [clock, setClock] = useState(() => new Date());
  const [theme, setTheme] = useState<"dark" | "light">(() => {
    try {
      return window.localStorage.getItem("etraffic_dashboard_theme") === "light" ? "light" : "dark";
    } catch {
      return "dark";
    }
  });

  const toggleTheme = useCallback(() => {
    setTheme((prev) => {
      const next = prev === "dark" ? "light" : "dark";
      try {
        window.localStorage.setItem("etraffic_dashboard_theme", next);
      } catch {
        // ignore storage errors
      }
      return next;
    });
  }, []);

  const loadSources = useCallback(async () => {
    try {
      const [vids, cams, ov] = await Promise.all([
        api.getLocalVideos(),
        api.getCameras(),
        api.getOverlays(),
      ]);
      setLocalVideos(vids);
      setCameras(cams);
      setOverlays(ov);
      setSelectedSource((prev) => {
        if (prev) return prev;
        const hw = vids.find((v) => v.filename.toLowerCase().includes("highway"));
        return hw?.path || vids[0]?.path || cams[0]?.source || "";
      });
    } catch {
      // Backend may not be up yet
    }
  }, []);

  useEffect(() => {
    loadSources();
    api
      .getTelegramConfig()
      .then((c) => setTelegramLive(c.configured))
      .catch(() => {});
    const t = window.setInterval(() => setClock(new Date()), 1000);
    return () => window.clearInterval(t);
  }, [loadSources]);

  const activeTab: TabMode = view === "home" ? "overview" : view;

  // Tự động xác định địa chỉ tương ứng với video/camera đang chọn
  const currentLocation =
    selectedLocation ||
    localVideos.find((v) => v.path === selectedSource)?.location_name ||
    cameras.find((c) => c.source === selectedSource || c.code === selectedCameraCode)?.location_name ||
    snapshot.telemetry.location_name ||
    "Chưa cập nhật địa chỉ";

  const handleSelectView = useCallback(
    async (next: PageView) => {
      // Giữ nguyên luồng AI đang chạy khi người dùng sang tab Tổng quan để theo dõi thông báo hội tụ realtime;
      // chỉ dừng luồng cũ khi chuyển sang một phân hệ AI khác hoặc quay về Trang chủ.
      if (next !== view && next !== "overview") {
        try {
          await api.stopStream(next === "home" ? "overview" : next);
        } catch {
          // ignore
        }
      }
      setView(next);
    },
    [view]
  );

  const handleStartStream = async (
    overrideMode?: TabMode,
    overrideSource?: string,
    overrideLocation?: string
  ) => {
    const targetMode = overrideMode || activeTab;
    const targetSource = overrideSource || selectedSource;
    const targetLocation = overrideLocation || currentLocation;
    try {
      await api.startStream({
        source: targetSource || undefined,
        camera_code: selectedCameraCode,
        location_name: targetLocation || undefined,
        mode: targetMode,
        loop_video: true,
        youtube_max_height: 720,
      });
    } catch (err) {
      console.error("Failed to start stream:", err);
    }
  };

  const handleToggleOverlay = async (key: keyof OverlaySettings) => {
    const next = { ...overlays, [key]: !overlays[key] };
    setOverlays(next);
    try {
      await api.setOverlays(next);
    } catch {
      // ignore
    }
  };

  if (view === "home") {
    return (
      <>
        <HomePage
          wsOnline={wsOnline}
          fps={snapshot.telemetry.fps}
          onEnterDashboard={(tab = "overview") => handleSelectView(tab)}
          onOpenSourceModal={() => setSourceModalOpen(true)}
        />
        <SourceModal
          open={sourceModalOpen}
          onClose={() => setSourceModalOpen(false)}
          activeMode="overview"
          onSourceAdded={(src, code, kind, nextAction, loc) => {
            setSelectedSource(src);
            setSelectedCameraCode(code);
            setSelectedLocation(loc || "");
            setSourceTab(kind);
            loadSources();
            setView("overview");
            if (nextAction === "draw_roi") {
              setDrawRoiOpen(true);
            } else if (kind === "video") {
              handleStartStream("overview", src, loc);
            }
          }}
        />
      </>
    );
  }

  const meta = PAGE_TITLES[activeTab];

  return (
    <div
      data-theme={theme}
      className="dashboard-root flex h-screen w-screen overflow-hidden bg-[#09090B] text-[#FAFAFA] transition-colors duration-200"
    >
      <Sidebar
        activeTab={activeTab}
        onSelectTab={(next) => handleSelectView(next)}
        wsOnline={wsOnline}
        fps={snapshot.telemetry.fps}
        sourceTab={sourceTab}
        onChangeSourceTab={(kind) => setSourceTab(kind)}
        selectedSource={selectedSource}
        onSelectSource={(src, code) => {
          setSelectedSource(src);
          if (code) setSelectedCameraCode(code);
          const loc =
            localVideos.find((v) => v.path === src)?.location_name ||
            cameras.find((c) => c.source === src || c.code === code)?.location_name ||
            "";
          setSelectedLocation(loc);
        }}
        localVideos={localVideos}
        cameras={cameras}
        onOpenSourceModal={() => setSourceModalOpen(true)}
        onOpenDrawRoi={() => setDrawRoiOpen(true)}
        onOpenTelegram={() => setTelegramModalOpen(true)}
        telegramLive={telegramLive}
        overlays={overlays}
        onToggleOverlay={handleToggleOverlay}
        activeSosCount={activeSosCount}
      />

      <main className="flex min-w-0 flex-1 flex-col overflow-hidden p-5">
        {/* Top Page Header */}
        <header className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold tracking-tight text-white">{meta.title}</h1>
            <p className="text-xs text-[#A1A1AA]">{meta.subtitle}</p>
          </div>
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={toggleTheme}
              className="flex items-center gap-1.5 rounded-lg border border-white/[0.12] bg-[#18181E] px-3 py-1.5 text-[11px] font-semibold text-[#F4F4F5] transition hover:border-white/25 hover:bg-[#22222A]"
              title={theme === "dark" ? "Chuyển sang giao diện Sáng" : "Chuyển sang giao diện Tối"}
            >
              {theme === "dark" ? (
                <>
                  <Sun className="h-3.5 w-3.5 text-amber-400" />
                  <span>Sáng</span>
                </>
              ) : (
                <>
                  <Moon className="h-3.5 w-3.5 text-[#A1A1AA]" />
                  <span>Tối</span>
                </>
              )}
            </button>
            <button
              type="button"
              onClick={() => setTelegramModalOpen(true)}
              className="flex items-center gap-1.5 rounded-lg border border-white/[0.12] bg-[#18181E] px-3 py-1.5 text-[11px] font-semibold text-[#F4F4F5] transition hover:border-white/25 hover:bg-[#22222A]"
              title="Thiết lập tài khoản Telegram nhận cảnh báo tự động"
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  telegramLive ? "bg-emerald-400" : "bg-amber-400"
                }`}
              />
              <Send className="h-3 w-3 text-[#A1A1AA]" />
              <span>{telegramLive ? "alert messenger" : "Cấu hình Telegram"}</span>
            </button>
            <div className="rounded-lg border border-white/[0.08] bg-[#121216] px-3 py-1.5 font-mono text-[11px] text-[#A1A1AA]">
              {clock.toLocaleTimeString("vi-VN", { hour12: false })} ·{" "}
              {clock.toLocaleDateString("vi-VN")}
            </div>
            <div className="rounded-lg border border-white/[0.12] bg-white/[0.06] px-3 py-1.5 font-mono text-[11px] font-semibold text-white">
              {meta.badge}
            </div>
          </div>
        </header>

        {/* Active Module View */}
        <div className="min-h-0 flex-1 overflow-y-auto">
          {activeTab === "overview" && (
            <OverviewPage
              snapshot={snapshot}
              onNavigateTab={(tab) => handleSelectView(tab)}
            />
          )}
          {activeTab === "traffic_flow" && (
            <TrafficFlowPage
              snapshot={snapshot}
              onStart={() => handleStartStream("traffic_flow")}
              onPause={() => api.pauseStream()}
              onResume={() => api.resumeStream()}
              onStop={() => api.stopStream("traffic_flow")}
              onDrawRoi={() => setDrawRoiOpen(true)}
            />
          )}
          {activeTab === "violations" && (
            <ViolationsPage
              snapshot={snapshot}
              onStart={() => handleStartStream("violations")}
              onPause={() => api.pauseStream()}
              onResume={() => api.resumeStream()}
              onStop={() => api.stopStream("violations")}
              onDrawRoi={() => setDrawRoiOpen(true)}
            />
          )}
          {activeTab === "accident_sos" && (
            <AccidentSOSPage
              snapshot={snapshot}
              currentLocation={currentLocation}
              onStart={() => handleStartStream("accident_sos")}
              onPause={() => api.pauseStream()}
              onResume={() => api.resumeStream()}
              onStop={() => api.stopStream("accident_sos")}
              onDrawRoi={() => setDrawRoiOpen(true)}
              onActiveCountChange={setActiveSosCount}
            />
          )}
        </div>
      </main>

      <SourceModal
        open={sourceModalOpen}
        onClose={() => setSourceModalOpen(false)}
        activeMode={activeTab}
        onSourceAdded={(src, code, kind, nextAction, loc) => {
          setSelectedSource(src);
          setSelectedCameraCode(code);
          setSelectedLocation(loc || "");
          setSourceTab(kind);
          loadSources();
          if (nextAction === "draw_roi") {
            setDrawRoiOpen(true);
          } else if (kind === "video") {
            handleStartStream(activeTab, src, loc);
          }
        }}
      />

      <DrawRoiModal
        open={drawRoiOpen}
        onClose={() => setDrawRoiOpen(false)}
        source={selectedSource}
        activeMode={activeTab}
        onSaved={() => {
          if (snapshot.telemetry.running && snapshot.telemetry.mode === activeTab) {
            handleStartStream(activeTab);
          }
        }}
      />

      <TelegramModal
        open={telegramModalOpen}
        onClose={() => setTelegramModalOpen(false)}
        onStatusChange={(live) => setTelegramLive(live)}
      />
    </div>
  );
}
