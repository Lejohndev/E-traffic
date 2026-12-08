import { ArrowRight, Film } from "lucide-react";
import type { TabMode } from "../api/client";

interface HomePageProps {
  wsOnline: boolean;
  fps: number;
  onEnterDashboard: (tab?: TabMode) => void;
  onOpenSourceModal: () => void;
}

const TECH_STACK = [
  "YOLOv11",
  "ByteTrack",
  "PaddleOCR",
  "OpenCV",
  "YT-DLP LIVE",
  "Celery",
  "Twilio 115",
  "Telegram CSGT",
];

const QUICK_MODULES: Array<{
  num: string;
  tab: TabMode;
  title: string;
  desc: string;
  accent: string;
}> = [
  { num: "01", tab: "overview", title: "Tổng quan Thông báo", desc: "Hội tụ Ùn tắc · Đèn đỏ · Tai nạn", accent: "#00E5FF" },
  { num: "02", tab: "traffic_flow", title: "Phân tích lưu lượng xe", desc: "Đếm theo ID · Cửa sổ 1 phút", accent: "#E1FF25" },
  { num: "03", tab: "violations", title: "Vi phạm & Biển số", desc: "Stop Line & PaddleOCR", accent: "#FF64DA" },
  { num: "04", tab: "accident_sos", title: "Tai nạn & SOS 115", desc: "Quỹ đạo & Gọi tự động", accent: "#FF2E54" },
];

export function HomePage({ wsOnline, fps, onEnterDashboard, onOpenSourceModal }: HomePageProps) {
  return (
    <div className="flex min-h-screen flex-col bg-[#050507] text-white">
      {/* 1. Top Navigation Bar (Ultralytics Style) */}
      <header className="flex h-16 items-center justify-between border-b border-white/10 bg-[#070A12] px-6 lg:px-10">
        <div className="flex items-center gap-2.5">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-[#042AFF]">
            <svg width="18" height="18" viewBox="0 0 32 32" fill="none">
              <path
                d="M7 12V8.5C7 7.67 7.67 7 8.5 7H12M20 7H23.5C24.33 7 25 7.67 25 8.5V12M25 20V23.5C25 24.33 24.33 25 23.5 25H20M12 25H8.5C7.67 25 7 24.33 7 23.5V20"
                stroke="#E1FF25"
                strokeWidth="2.4"
                strokeLinecap="round"
              />
              <circle cx="16" cy="16" r="3.6" fill="#FFFFFF" />
            </svg>
          </div>
          <span className="text-lg font-bold tracking-tight text-white">e-Traffic AI</span>
        </div>

        <nav className="hidden items-center gap-7 text-[13px] font-medium text-[#D1D5DB] md:flex">
          <button onClick={() => onEnterDashboard("overview")} className="hover:text-white">
            Tổng quan
          </button>
          <button onClick={() => onEnterDashboard("traffic_flow")} className="hover:text-white">
            Phân tích lưu lượng xe
          </button>
          <button onClick={() => onEnterDashboard("violations")} className="hover:text-white">
            Vi phạm & LPR
          </button>
          <button onClick={() => onEnterDashboard("accident_sos")} className="hover:text-white">
            Tai nạn & SOS
          </button>
          <button onClick={onOpenSourceModal} className="hover:text-white">
            Video & YouTube
          </button>
        </nav>

        <div className="flex items-center gap-4">
          <div className="hidden items-center gap-2 font-mono text-xs text-[#A1A1AA] sm:flex">
            <span className={`h-2 w-2 rounded-full ${wsOnline ? "bg-[#10B981]" : "bg-[#F59E0B]"}`} />
            <span>{wsOnline ? `Online · ${fps.toFixed(0)} FPS` : "Backend Offline"}</span>
          </div>
          <span className="hidden items-center gap-1.5 font-mono text-xs text-[#A1A1AA] lg:flex">
            <Film className="h-3.5 w-3.5" />
            Video · YT Live
          </span>
          <button
            onClick={() => onEnterDashboard("overview")}
            className="flex items-center gap-1.5 rounded-lg bg-white px-3.5 py-2 text-xs font-bold text-[#09090B] transition hover:bg-white/90"
          >
            Mở Dashboard
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </header>

      {/* 2. Full-Bleed Ultralytics-Style Video Hero */}
      <section className="relative flex min-h-[540px] flex-1 items-center justify-center overflow-hidden bg-[#050507] px-6 py-16">
        {/* Background Looping Video */}
        <video
          className="pointer-events-none absolute inset-0 h-full w-full object-cover"
          src="/homepage.mp4"
          poster="/homepage-poster.jpg"
          autoPlay
          loop
          muted
          playsInline
          preload="auto"
        />
        {/* Ultralytics-style dark radial + top/bottom vignette scrim for crisp readability */}
        <div
          className="pointer-events-none absolute inset-0"
          style={{
            background:
              "radial-gradient(circle at 50% 48%, rgba(5,5,7,0.58) 0%, rgba(5,5,7,0.42) 55%, rgba(5,5,7,0.78) 100%)",
          }}
        />
        <div className="pointer-events-none absolute inset-x-0 bottom-0 h-28 bg-gradient-to-t from-[#050507] to-transparent" />

        {/* Centered Hero Content */}
        <div className="relative z-10 mx-auto flex max-w-3xl flex-col items-center text-center">
          <span className="mb-4 rounded-md border border-white/20 bg-black/65 px-3 py-1 font-mono text-[11px] font-medium text-[#E2E8F0] backdrop-blur-sm">
            e-Traffic AI · YOLOv11 Vision
          </span>
          <h1 className="text-4xl font-bold leading-[1.12] tracking-tight text-white drop-shadow-[0_4px_24px_rgba(0,0,0,0.75)] sm:text-5xl">
            e-Traffic AI, giải pháp
            <br />
            giám sát giao thông thông minh
          </h1>
          <p className="mt-4 max-w-2xl text-sm leading-relaxed text-[#F1F5F9] drop-shadow-[0_2px_12px_rgba(0,0,0,0.85)] sm:text-[15px]">
            Nền tảng thị giác máy tính thời gian thực tối ưu cho Video cục bộ &amp; YouTube Live —
            theo dõi lưu lượng, cảnh báo mật độ xe cao, bắt lỗi vượt đèn đỏ bằng PaddleOCR và tự động điều
            phối cấp cứu SOS 115.
          </p>

          <div className="mt-7 flex flex-wrap items-center justify-center gap-3">
            <button
              onClick={() => onEnterDashboard("overview")}
              className="flex items-center gap-2 rounded-lg bg-white px-5 py-3 text-xs font-bold text-[#09090B] shadow-xl shadow-black/50 transition hover:bg-white/90"
            >
              Bắt đầu Giám sát
              <ArrowRight className="h-4 w-4" />
            </button>
            <button
              onClick={onOpenSourceModal}
              className="rounded-lg border border-white/25 bg-black/45 px-5 py-3 text-xs font-semibold text-white backdrop-blur-md transition hover:bg-black/65"
            >
              Chọn Video / YouTube Live
            </button>
          </div>
        </div>
      </section>

      {/* 3. Bottom Tech Stack & 4 Quick Launch Modules */}
      <footer className="border-t border-white/10 bg-[#050507] px-6 py-10">
        <div className="mx-auto flex max-w-6xl flex-col items-center gap-7">
          <p className="text-center text-xs font-medium text-[#94A3B8]">
            Vận hành bởi các công nghệ thị giác máy tính &amp; điều phối thời gian thực hàng đầu
          </p>
          <div className="flex flex-wrap items-center justify-center gap-x-10 gap-y-3">
            {TECH_STACK.map((t) => (
              <span key={t} className="font-mono text-base font-bold tracking-tight text-[#71717A]">
                {t}
              </span>
            ))}
          </div>
          <div className="grid w-full grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {QUICK_MODULES.map((m) => (
              <button
                key={m.num}
                onClick={() => onEnterDashboard(m.tab)}
                className="flex items-center gap-3 rounded-xl border border-[#24242E] bg-[#111116] p-3.5 text-left transition hover:border-white/30 hover:bg-[#18181F]"
              >
                <span
                  className="rounded-md px-2 py-1 font-mono text-xs font-bold"
                  style={{ backgroundColor: `${m.accent}25`, color: m.accent }}
                >
                  {m.num}
                </span>
                <div>
                  <div className="text-xs font-bold text-white">{m.title}</div>
                  <div className="text-[11px] text-[#A1A1AA]">{m.desc}</div>
                </div>
              </button>
            ))}
          </div>
        </div>
      </footer>

      {/* Floating Ultralytics Neon Yellow Ask AI Pill */}
      <button
        onClick={() => onEnterDashboard("overview")}
        className="fixed bottom-5 right-5 flex items-center gap-2 rounded-full bg-[#E1FF25] px-4 py-2.5 text-xs font-bold text-[#09090B] shadow-lg shadow-[#E1FF25]/30 transition hover:scale-105"
      >
        <span>Ask AI</span>
        <span className="flex h-4 w-4 items-center justify-center rounded-full bg-[#042AFF]">
          <span className="h-1.5 w-1.5 rounded-full bg-white" />
        </span>
      </button>
    </div>
  );
}
