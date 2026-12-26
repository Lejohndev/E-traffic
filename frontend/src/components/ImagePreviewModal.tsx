import { useEffect } from "react";
import { Download, ImageOff, X } from "lucide-react";

export interface PreviewImageEntry {
  label: string;
  url?: string | null;
  emptyText?: string;
}

export interface ImagePreviewMetaItem {
  label: string;
  value: string;
}

interface ImagePreviewModalProps {
  open: boolean;
  onClose: () => void;
  title: string;
  subtitle?: string;
  badge?: string;
  badgeClassName?: string;
  images: PreviewImageEntry[];
  meta?: ImagePreviewMetaItem[];
}

export function ImagePreviewModal({
  open,
  onClose,
  title,
  subtitle,
  badge,
  badgeClassName = "border-red-500/35 bg-red-500/15 text-red-300",
  images,
  meta = [],
}: ImagePreviewModalProps) {
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const isMulti = images.length > 1;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm"
      onClick={onClose}
    >
      <div
        className="flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-white/15 bg-[#121216] shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="flex items-start justify-between gap-3 border-b border-white/[0.08] px-5 py-4">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-sm font-bold text-white">{title}</h3>
              {badge && (
                <span
                  className={`rounded-md border px-2 py-0.5 font-mono text-[10px] font-semibold ${badgeClassName}`}
                >
                  {badge}
                </span>
              )}
            </div>
            {subtitle && <p className="mt-1 text-xs text-[#A1A1AA]">{subtitle}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-white/10 bg-white/[0.05] p-1.5 text-[#A1A1AA] transition hover:bg-white/10 hover:text-white"
            title="Đóng (Esc)"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Body */}
        <div className="min-h-0 flex-1 overflow-y-auto p-5">
          <div className={`grid gap-4 ${isMulti ? "grid-cols-1 md:grid-cols-12" : "grid-cols-1"}`}>
            {images.map((img, idx) => {
              const colClass = isMulti ? (idx === 0 ? "md:col-span-8" : "md:col-span-4") : "";
              return (
                <div key={`${img.label}-${idx}`} className={`flex flex-col gap-2 ${colClass}`}>
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-[#E4E4E7]">{img.label}</span>
                    {img.url && (
                      <a
                        href={img.url}
                        download
                        className="flex items-center gap-1 rounded-md border border-white/15 bg-white/[0.06] px-2 py-1 text-[10px] font-semibold text-white transition hover:bg-white/15"
                      >
                        <Download className="h-3 w-3" />
                        Tải ảnh
                      </a>
                    )}
                  </div>
                  <div className="flex min-h-[260px] items-center justify-center overflow-hidden rounded-xl border border-white/10 bg-[#09090B] p-2">
                    {img.url ? (
                      <img
                        src={img.url}
                        alt={img.label}
                        className="max-h-[58vh] w-full rounded-lg object-contain"
                      />
                    ) : (
                      <div className="flex flex-col items-center gap-2 py-10 text-center text-[#71717A]">
                        <ImageOff className="h-7 w-7 opacity-60" />
                        <span className="text-xs">
                          {img.emptyText || "Không có ảnh bằng chứng được lưu cho bản ghi này."}
                        </span>
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
          </div>

          {meta.length > 0 && (
            <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
              {meta.map((m) => (
                <div
                  key={m.label}
                  className="rounded-xl border border-white/[0.07] bg-[#18181E] px-3 py-2"
                >
                  <div className="text-[10px] text-[#71717A]">{m.label}</div>
                  <div className="mt-0.5 truncate text-xs font-semibold text-white" title={m.value}>
                    {m.value}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
