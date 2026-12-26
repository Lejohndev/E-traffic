import { Activity, ArrowRight, BellRing, ScanLine, ShieldAlert } from "lucide-react";
import type { TabMode } from "../api/client";

interface HomePageProps {
  wsOnline: boolean;
  fps: number;
  onEnterDashboard: (tab?: TabMode) => void;
  onOpenSourceModal: () => void;
}

const TECH_STACK = [
  "YOLO26",
  "ByteTrack",
  "PaddleOCR",
  "OpenCV",
  "URL/RTSP LIVE",
  "Celery",
  "alert messenger",
];

const QUICK_MODULES: Array<{
  num: string;
  tab: TabMode;
  title: string;
  desc: string;
  icon: typeof BellRing;
}> = [
  {
    num: "01",
    tab: "overview",
    title: "Tổng quan Thông báo",
    desc: "Hội tụ Ùn tắc · Đèn đỏ · Tai nạn",
    icon: BellRing,
  },
  {
    num: "02",
    tab: "traffic_flow",
    title: "Phân tích lưu lượng xe",
    desc: "Đếm theo ID · Trọng số PCU",
    icon: Activity,
  },
  {
    num: "03",
    tab: "violations",
    title: "Vi phạm & Biển số",
    desc: "Stop Line · PaddleOCR VN",
    icon: ScanLine,
  },
  {
    num: "04",
    tab: "accident_sos",
    title: "Phát hiện Tai nạn",
    desc: "RF-DETR · Cảnh báo Telegram",
    icon: ShieldAlert,
  },
];

export function HomePage({ onEnterDashboard, onOpenSourceModal }: HomePageProps) {
  return (
    <div className="flex min-h-screen flex-col bg-[#050507] text-white">
      {/* 1. Top Navigation Bar */}
      <header className="flex h-16 items-center justify-between border-b border-white/[0.08] bg-[#09090B] px-6 lg:px-10">
        <div className="flex items-center gap-2.5">
          <img
            src="/logo.png?v=2"
            alt="e-Traffic AI Logo"
            className="h-9 w-9 rounded-lg object-contain"
          />
          <span className="text-lg font-bold tracking-tight text-white">E-Traffic</span>
        </div>

        <div className="flex items-center gap-4">
          <button
            onClick={() => onEnterDashboard("overview")}
            className="flex items-center gap-1.5 rounded-lg bg-white px-3.5 py-2 text-xs font-bold text-[#09090B] transition hover:bg-white/90"
          >
            Mở Dashboard
            <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </header>

      {/* 2. Full-Bleed Video Hero */}
      <section className="relative flex min-h-[540px] flex-1 items-center justify-center overflow-hidden bg-[#050507] px-6 py-16">
        {/* Subtle SVG Sharpen Filter for crisp video edges on high-DPI displays */}
        <svg className="pointer-events-none absolute h-0 w-0" aria-hidden="true">
          <defs>
            <filter id="homepage-video-sharpen">
              <feConvolveMatrix
                order="3"
                preserveAlpha="true"
                kernelMatrix="0 -0.15 0 -0.15 1.6 -0.15 0 -0.15 0"
              />
            </filter>
          </defs>
        </svg>

        {/* Background Looping Video (crisp, no blur overlay) */}
        <video
          className="pointer-events-none absolute inset-0 h-full w-full object-cover [transform:translateZ(0)]"
          style={{ filter: "url(#homepage-video-sharpen) contrast(1.04) saturate(1.04)" }}
          src="/homepage.mp4"
          autoPlay
          loop
          muted
          playsInline
          preload="auto"
        />
        {/* Chỉ phủ tối rất nhẹ ở vùng trung tâm sau chữ để giữ video sắc nét tối đa */}
        <div
          className="pointer-events-none absolute inset-0"
          style={{
            background:
              "radial-gradient(ellipse at center, rgba(5,5,7,0.38) 0%, rgba(5,5,7,0.08) 65%, rgba(5,5,7,0.0) 100%)",
          }}
        />

        {/* Centered Hero Content */}
        <div className="relative z-10 mx-auto flex max-w-3xl flex-col items-center text-center">
          <h1 className="text-4xl font-bold leading-[1.12] tracking-tight text-white drop-shadow-[0_2px_16px_rgba(0,0,0,0.9)] sm:text-5xl">
            e-Traffic AI, giải pháp
            <br />
            giám sát giao thông thông minh
          </h1>
          <p className="mt-4 max-w-2xl text-sm leading-relaxed text-white drop-shadow-[0_2px_12px_rgba(0,0,0,0.95)] sm:text-[15px]">
            Nền tảng thị giác máy tính thời gian thực tối ưu cho Video cục bộ &amp; URL/RTSP —
            theo dõi lưu lượng, cảnh báo mật độ xe cao, bắt lỗi vượt đèn đỏ bằng PaddleOCR và phát hiện
            tai nạn gửi cảnh báo Telegram tự động.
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
              Chọn Video / URL/RTSP
            </button>
          </div>
        </div>
      </section>

      {/* 3. Bottom Tech Stack & 4 Quick Launch Modules */}
      <footer className="border-t border-white/10 bg-[#050507] px-6 py-10">
        <div className="mx-auto flex max-w-6xl flex-col items-center gap-7">
         
          <div className="flex flex-wrap items-center justify-center gap-x-10 gap-y-3">
            {TECH_STACK.map((t) => (
              <span key={t} className="font-mono text-base font-bold tracking-tight text-[#71717A]">
                {t}
              </span>
            ))}
          </div>
          {/* Slide chạy vô hạn từ phải sang trái (tạm dừng khi rê chuột để bấm chọn dễ dàng) */}
          <div className="relative w-full overflow-hidden py-2">
            {/* Fade viền trái/phải */}
            <div className="pointer-events-none absolute inset-y-0 left-0 z-10 w-16 bg-gradient-to-r from-[#050507] to-transparent" />
            <div className="pointer-events-none absolute inset-y-0 right-0 z-10 w-16 bg-gradient-to-l from-[#050507] to-transparent" />

            <div className="animate-marquee-rtl gap-4 pr-4">
              {[...QUICK_MODULES, ...QUICK_MODULES].map((m, idx) => {
                const Icon = m.icon;
                return (
                  <button
                    key={`${m.num}-${idx}`}
                    onClick={() => onEnterDashboard(m.tab)}
                    className="group flex min-w-[300px] shrink-0 items-center justify-between gap-4 rounded-xl border border-white/[0.08] bg-[#121216] px-4 py-3.5 text-left transition duration-200 hover:border-white/20 hover:bg-[#18181E]"
                  >
                    <div className="flex items-center gap-3.5">
                      <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-white/[0.08] bg-white/[0.04] text-[#E4E4E7]">
                        <Icon className="h-4.5 w-4.5 text-white" />
                      </span>
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-[10px] font-semibold text-[#71717A]">
                            {m.num}
                          </span>
                          <span className="text-[13px] font-semibold text-white">{m.title}</span>
                        </div>
                        <div className="mt-0.5 text-[11px] text-[#A1A1AA]">{m.desc}</div>
                      </div>
                    </div>

                    <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-white/[0.08] text-white transition group-hover:bg-white group-hover:text-[#09090B]">
                      <ArrowRight className="h-4 w-4 transition-transform duration-200 group-hover:translate-x-0.5" />
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
          <p className="text-center text-xs font-medium text-[#71717A]">
            Vận hành bởi các công nghệ thị giác máy tính &amp; điều phối thời gian thực
          </p>
        </div>
      </footer>
    </div>
  );
}
