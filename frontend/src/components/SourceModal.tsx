import { useState } from "react";
import { Film, Layers, MapPin, Play, Radio, Upload, X } from "lucide-react";
import { api, type TabMode } from "../api/client";

export type SourceNextAction = "draw_roi" | "run_now";

interface SourceModalProps {
  open: boolean;
  onClose: () => void;
  activeMode: TabMode;
  onSourceAdded: (
    source: string,
    cameraCode: string,
    kind: "video" | "youtube",
    nextAction: SourceNextAction,
    locationName?: string
  ) => void;
}

export function SourceModal({ open, onClose, activeMode, onSourceAdded }: SourceModalProps) {
  const [tab, setTab] = useState<"upload" | "youtube">("upload");
  const [file, setFile] = useState<File | null>(null);
  const [videoLocation, setVideoLocation] = useState("");
  const [isDragging, setIsDragging] = useState(false);
  const [ytUrl, setYtUrl] = useState("");
  const [ytName, setYtName] = useState("");
  const [ytLocation, setYtLocation] = useState("");
  const [maxHeight, setMaxHeight] = useState(720);
  const [loadingAction, setLoadingAction] = useState<SourceNextAction | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  if (!open) return null;

  const isBusy = loadingAction !== null;

  const handleDrop = (e: React.DragEvent<HTMLLabelElement>) => {
    e.preventDefault();
    setIsDragging(false);
    const dropped = e.dataTransfer.files?.[0];
    if (dropped) {
      setFile(dropped);
      setError(null);
      setSuccessMsg(null);
    }
  };

  const handleUpload = async (nextAction: SourceNextAction) => {
    if (!file) return;
    setLoadingAction(nextAction);
    setError(null);
    setSuccessMsg(null);
    try {
      const res = await api.uploadVideo(file, videoLocation);
      const savedLoc = res.location_name || videoLocation.trim() || undefined;
      if (nextAction === "run_now" && (res.has_saved_roi || res.has_red_light_line)) {
        const parts: string[] = [];
        if (res.has_saved_roi) parts.push(`${res.zones_count || 1} vùng ROI`);
        if (res.has_red_light_line) parts.push("Vạch dừng đèn đỏ");
        setSuccessMsg(`✓ Tự động nạp ${parts.join(" & ")} đã lưu cho ${res.filename}!`);
        onSourceAdded(res.saved_path, res.camera_code, "video", nextAction, savedLoc);
        window.setTimeout(() => {
          setSuccessMsg(null);
          setFile(null);
          setVideoLocation("");
          onClose();
        }, 900);
      } else {
        onSourceAdded(res.saved_path, res.camera_code, "video", nextAction, savedLoc);
        setFile(null);
        setVideoLocation("");
        onClose();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload thất bại");
    } finally {
      setLoadingAction(null);
    }
  };

  const handleYouTube = async (nextAction: SourceNextAction) => {
    if (!ytUrl.trim()) return;
    setLoadingAction(nextAction);
    setError(null);
    setSuccessMsg(null);
    try {
      const cleanLoc = ytLocation.trim() || undefined;
      const res = await api.addYouTubeSource({
        url: ytUrl.trim(),
        name: ytName.trim() || undefined,
        location_name: cleanLoc || "Camera URL/RTSP",
        max_height: maxHeight,
        auto_start: nextAction === "run_now",
        mode: activeMode,
      });
      if (res.warning) {
        setError(res.warning);
      } else {
        onSourceAdded(ytUrl.trim(), res.camera_code, "youtube", nextAction, cleanLoc || "Camera URL/RTSP");
        setYtLocation("");
        onClose();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Không thể kết nối luồng URL/RTSP");
    } finally {
      setLoadingAction(null);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="w-full max-w-md rounded-2xl border border-[#24242E] bg-[#111116] p-6 shadow-2xl">
        <div className="mb-4 flex items-center justify-between">
          <h3 className="text-base font-bold text-white">Thêm nguồn Video / URL/RTSP</h3>
          <button
            onClick={onClose}
            className="rounded-lg p-1 text-[#A1A1AA] hover:bg-white/10 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Tabs */}
        <div className="mb-5 grid grid-cols-2 gap-2 rounded-xl bg-[#0A0A0E] p-1">
          <button
            onClick={() => {
              setTab("upload");
              setError(null);
              setSuccessMsg(null);
            }}
            className={`flex items-center justify-center gap-1.5 rounded-lg py-2 text-xs font-bold transition ${
              tab === "upload" ? "bg-white text-[#09090B]" : "text-[#A1A1AA] hover:text-white"
            }`}
          >
            <Film className="h-3.5 w-3.5" />
            Upload Video cục bộ
          </button>
          <button
            onClick={() => {
              setTab("youtube");
              setError(null);
              setSuccessMsg(null);
            }}
            className={`flex items-center justify-center gap-1.5 rounded-lg py-2 text-xs font-bold transition ${
              tab === "youtube" ? "bg-white text-[#09090B]" : "text-[#A1A1AA] hover:text-white"
            }`}
          >
            <Radio className="h-3.5 w-3.5" />
            Dán link URL/RTSP
          </button>
        </div>

        {tab === "upload" ? (
          <div className="space-y-4">
            <label
              onDragOver={(e) => {
                e.preventDefault();
                setIsDragging(true);
              }}
              onDragLeave={() => setIsDragging(false)}
              onDrop={handleDrop}
              className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-4 py-8 text-center transition ${
                isDragging
                  ? "border-white/60 bg-white/[0.06]"
                  : file
                    ? "border-emerald-500/50 bg-[#0D0D10]"
                    : "border-white/[0.15] bg-[#0D0D10] hover:border-white/35"
              }`}
            >
              <Upload className={`mb-2 h-7 w-7 ${file ? "text-emerald-400" : "text-[#D4D4D8]"}`} />
              <span className="text-xs font-bold text-white">
                {file ? `✓ ${file.name}` : "Kéo & thả video vào đây hoặc bấm để chọn"}
              </span>
              <span className="mt-1 text-[11px] text-[#71717A]">
                {file
                  ? `${(file.size / (1024 * 1024)).toFixed(2)} MB — Chọn hành động bên dưới`
                  : "Hỗ trợ .mp4, .avi, .mov, .mkv · Tự động nhận ROI nếu video đã từng vẽ"}
              </span>
              <input
                type="file"
                accept=".mp4,.avi,.mov,.mkv,.webm"
                className="hidden"
                onChange={(e) => {
                  setFile(e.target.files?.[0] || null);
                  setError(null);
                  setSuccessMsg(null);
                }}
              />
            </label>

            {/* Thiết lập địa chỉ cho video để hiển thị trong cảnh báo tai nạn & SOS */}
            <div>
              <label className="mb-1 flex items-center gap-1.5 text-[11px] font-medium text-[#A1A1AA]">
                <MapPin className="h-3.5 w-3.5 text-[#D4D4D8]" />
                Địa chỉ / Vị trí tuyến đường (dùng cho cảnh báo)
              </label>
              <input
                type="text"
                value={videoLocation}
                onChange={(e) => setVideoLocation(e.target.value)}
                placeholder="VD: Ngã tư Trần Duy Hưng - Hoàng Minh Giám, Hà Nội"
                className="w-full rounded-lg border border-white/[0.12] bg-[#0D0D10] px-3 py-2 text-xs text-white placeholder-[#71717A] outline-none focus:border-white/40"
              />
            </div>

            {/* 2 lựa chọn: Vẽ Draw ROI hoặc Chạy AI luôn */}
            <div className="grid grid-cols-2 gap-2.5">
              <button
                onClick={() => handleUpload("draw_roi")}
                disabled={!file || isBusy}
                className="flex items-center justify-center gap-1.5 rounded-lg border border-white/[0.15] bg-[#1C1C22] py-2.5 text-xs font-semibold text-[#F4F4F5] transition hover:bg-[#26262E] disabled:opacity-40"
              >
                <Layers className="h-3.5 w-3.5" />
                {loadingAction === "draw_roi" ? "Đang tải..." : "Vẽ Draw ROI"}
              </button>
              <button
                onClick={() => handleUpload("run_now")}
                disabled={!file || isBusy}
                className="flex items-center justify-center gap-1.5 rounded-lg bg-[#F4F4F5] py-2.5 text-xs font-semibold text-[#09090B] transition hover:bg-white disabled:opacity-40"
              >
                <Play className="h-3.5 w-3.5 fill-current" />
                {loadingAction === "run_now" ? "Đang chạy..." : "Chạy Chương trình"}
              </button>
            </div>
          </div>
        ) : (
          <div className="space-y-3">
            <div>
              <label className="mb-1 block text-[11px] font-medium text-[#A1A1AA]">
                Đường dẫn URL / RTSP
              </label>
              <input
                type="url"
                value={ytUrl}
                onChange={(e) => setYtUrl(e.target.value)}
                placeholder="rtsp://... hoặc https://..."
                className="w-full rounded-lg border border-[#343442] bg-[#0A0A0E] px-3 py-2 text-xs text-white outline-none focus:border-white/60"
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="mb-1 block text-[11px] font-medium text-[#A1A1AA]">
                  Tên hiển thị (tùy chọn)
                </label>
                <input
                  type="text"
                  value={ytName}
                  onChange={(e) => setYtName(e.target.value)}
                  placeholder="VD: Giao thông HN Live"
                  className="w-full rounded-lg border border-[#343442] bg-[#0A0A0E] px-3 py-2 text-xs text-white outline-none focus:border-white/60"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] font-medium text-[#A1A1AA]">
                  Độ phân giải tối ưu
                </label>
                <select
                  value={maxHeight}
                  onChange={(e) => setMaxHeight(Number(e.target.value))}
                  className="w-full rounded-lg border border-[#343442] bg-[#0A0A0E] px-3 py-2 font-mono text-xs text-white outline-none"
                >
                  <option value={720}>720p (Khuyên dùng · Mượt)</option>
                  <option value={480}>480p (Nhẹ CPU)</option>
                  <option value={1080}>1080p (Full HD)</option>
                </select>
              </div>
            </div>

            <div>
              <label className="mb-1 flex items-center gap-1.5 text-[11px] font-medium text-[#A1A1AA]">
                <MapPin className="h-3.5 w-3.5 text-[#D4D4D8]" />
                Địa chỉ / Vị trí camera (dùng cho cảnh báo)
              </label>
              <input
                type="text"
                value={ytLocation}
                onChange={(e) => setYtLocation(e.target.value)}
                placeholder="VD: Ngã tư Nguyễn Trãi - Khuất Duy Tiến, Hà Nội"
                className="w-full rounded-lg border border-white/[0.12] bg-[#0D0D10] px-3 py-2 text-xs text-white placeholder-[#71717A] outline-none focus:border-white/40"
              />
            </div>

            {/* 2 lựa chọn cho YouTube Live */}
            <div className="grid grid-cols-2 gap-2.5 pt-1">
              <button
                onClick={() => handleYouTube("draw_roi")}
                disabled={!ytUrl.trim() || isBusy}
                className="flex items-center justify-center gap-1.5 rounded-lg border border-white/[0.15] bg-[#1C1C22] py-2.5 text-xs font-semibold text-[#F4F4F5] transition hover:bg-[#26262E] disabled:opacity-40"
              >
                <Layers className="h-3.5 w-3.5" />
                {loadingAction === "draw_roi" ? "Đang kết nối..." : "Vẽ Draw ROI"}
              </button>
              <button
                onClick={() => handleYouTube("run_now")}
                disabled={!ytUrl.trim() || isBusy}
                className="flex items-center justify-center gap-1.5 rounded-lg bg-[#F4F4F5] py-2.5 text-xs font-semibold text-[#09090B] transition hover:bg-white disabled:opacity-40"
              >
                <Play className="h-3.5 w-3.5 fill-current" />
                {loadingAction === "run_now" ? "Đang phát..." : "Chạy AI luôn"}
              </button>
            </div>
          </div>
        )}

        {successMsg && (
          <div className="mt-3 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs font-semibold text-emerald-300">
            {successMsg}
          </div>
        )}

        {error && (
          <div className="mt-3 rounded-lg border border-red-500/30 bg-red-500/10 px-3 py-2 text-xs text-red-300">
            {error}
          </div>
        )}
      </div>
    </div>
  );
}
