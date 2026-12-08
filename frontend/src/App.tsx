import { useCallback, useEffect, useState } from "react";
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
import { useTelemetry } from "./hooks/useTelemetry";
import { AccidentSOSPage } from "./pages/AccidentSOSPage";
import { HomePage } from "./pages/HomePage";
import { OverviewPage } from "./pages/OverviewPage";
import { TrafficFlowPage } from "./pages/TrafficFlowPage";
import { ViolationsPage } from "./pages/ViolationsPage";

const PAGE_TITLES: Record<TabMode, { title: string; subtitle: string; badge: string }> = {
  overview: {
    title: "Trung tâm Kiểm soát Thông báo",
    subtitle: "Hội tụ thời gian thực 3 luồng cảnh báo: Mật độ & Ùn tắc · Vượt đèn đỏ & Biển số · Tai nạn & SOS 115",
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
    title: "Phát hiện Tai nạn & Điều phối Khẩn cấp (SOS)",
    subtitle: "Phân tích quỹ đạo & vận tốc tức thời — Tự động cảnh báo CSGT & gọi cấp cứu 115",
    badge: "SOS MONITOR",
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
  const [overlays, setOverlays] = useState<OverlaySettings>({
    show_bbox: true,
    show_track_id: true,
    show_roi_stopline: true,
  });
  const [sourceModalOpen, setSourceModalOpen] = useState(false);
  const [drawRoiOpen, setDrawRoiOpen] = useState(false);
  const [activeSosCount, setActiveSosCount] = useState(0);
  const [clock, setClock] = useState(() => new Date());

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
    const t = window.setInterval(() => setClock(new Date()), 1000);
    return () => window.clearInterval(t);
  }, [loadSources]);

  const activeTab: TabMode = view === "home" ? "overview" : view;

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

  const handleStartStream = async (overrideMode?: TabMode, overrideSource?: string) => {
    const targetMode = overrideMode || activeTab;
    const targetSource = overrideSource || selectedSource;
    try {
      await api.startStream({
        source: targetSource || undefined,
        camera_code: selectedCameraCode,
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
          onSourceAdded={(src, code, kind, nextAction) => {
            setSelectedSource(src);
            setSelectedCameraCode(code);
            setSourceTab(kind);
            loadSources();
            setView("overview");
            if (nextAction === "draw_roi") {
              setDrawRoiOpen(true);
            } else if (kind === "video") {
              handleStartStream("overview", src);
            }
          }}
        />
      </>
    );
  }

  const meta = PAGE_TITLES[activeTab];

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[#050507] text-white">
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
        }}
        localVideos={localVideos}
        cameras={cameras}
        onOpenSourceModal={() => setSourceModalOpen(true)}
        onOpenDrawRoi={() => setDrawRoiOpen(true)}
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
            <div className="rounded-lg border border-[#24242E] bg-[#111116] px-3 py-1.5 font-mono text-[11px] text-[#A1A1AA]">
              {clock.toLocaleTimeString("vi-VN", { hour12: false })} ·{" "}
              {clock.toLocaleDateString("vi-VN")}
            </div>
            <div className="rounded-lg border border-white/20 bg-white/10 px-3 py-1.5 font-mono text-[11px] font-bold text-white">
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
        onSourceAdded={(src, code, kind, nextAction) => {
          setSelectedSource(src);
          setSelectedCameraCode(code);
          setSourceTab(kind);
          loadSources();
          if (nextAction === "draw_roi") {
            setDrawRoiOpen(true);
          } else if (kind === "video") {
            handleStartStream(activeTab, src);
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
    </div>
  );
}
