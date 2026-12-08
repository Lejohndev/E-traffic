import { useCallback, useEffect, useState } from "react";
import { Check, Download, RefreshCw, Search, X } from "lucide-react";
import { api, type TelemetrySnapshot, type ViolationItem } from "../api/client";
import { VideoFeed } from "../components/VideoFeed";

interface ViolationsPageProps {
  snapshot: TelemetrySnapshot;
  onStart: () => void;
  onPause: () => void;
  onResume: () => void;
  onStop: () => void;
  onDrawRoi: () => void;
}

export function ViolationsPage({
  snapshot,
  onStart,
  onPause,
  onResume,
  onStop,
  onDrawRoi,
}: ViolationsPageProps) {
  const [items, setItems] = useState<ViolationItem[]>([]);
  const [selected, setSelected] = useState<ViolationItem | null>(null);
  const [searchPlate, setSearchPlate] = useState("");
  const [dateFilter, setDateFilter] = useState("");
  const [syncing, setSyncing] = useState(false);

  const fetchViolations = useCallback(async () => {
    try {
      const data = await api.getViolations({
        plate: searchPlate || undefined,
        date: dateFilter || undefined,
      });
      setItems(data);
      setSelected((prev) => {
        if (prev && data.some((d) => d.id === prev.id)) {
          return data.find((d) => d.id === prev.id) || data[0] || null;
        }
        return data[0] || null;
      });
    } catch {
      // ignore
    }
  }, [searchPlate, dateFilter]);

  useEffect(() => {
    fetchViolations();
  }, [fetchViolations]);

  const handleSync = async () => {
    setSyncing(true);
    try {
      await api.syncViolationsCsv();
      await fetchViolations();
    } finally {
      setSyncing(false);
    }
  };

  const handleStatus = async (id: number, status: ViolationItem["status"]) => {
    await api.updateViolationStatus(id, status);
    await fetchViolations();
  };

  const light = snapshot.telemetry.light_state || "RED";

  return (
    <div className="grid h-full min-h-0 grid-cols-1 gap-4 lg:grid-cols-12">
      {/* Left 60% (7 cols): Violation Video Monitor */}
      <div className="min-h-[460px] lg:col-span-7">
        <VideoFeed
          title="Giám sát Vạch dừng Đèn đỏ (Stop Line) & PaddleOCR"
          expectedMode="violations"
          actionLabel="Chạy Bắt Đèn Đỏ + OCR"
          badge="STOP LINE ARMED"
          badgeColor="border-[#FF2E54]/60 bg-[#FF2E54]/20 text-[#FF8DA1]"
          telemetry={snapshot.telemetry}
          lastError={snapshot.last_error}
          onStart={onStart}
          onPause={onPause}
          onResume={onResume}
          onStop={onStop}
          onDrawRoi={onDrawRoi}
          topRightOverlay={
            <div className="flex items-center gap-2.5 rounded-xl border border-white/15 bg-[#07070A]/90 px-3 py-1.5 backdrop-blur-sm">
              <div className="flex items-center gap-1.5">
                <span
                  className={`h-3.5 w-3.5 rounded-full ${
                    light === "RED" ? "bg-[#FF2E54] shadow-[0_0_10px_#FF2E54]" : "bg-[#33141A]"
                  }`}
                />
                <span
                  className={`h-3.5 w-3.5 rounded-full ${
                    light === "YELLOW" ? "bg-[#E1FF25] shadow-[0_0_10px_#E1FF25]" : "bg-[#332E14]"
                  }`}
                />
                <span
                  className={`h-3.5 w-3.5 rounded-full ${
                    light === "GREEN" ? "bg-[#10B981] shadow-[0_0_10px_#10B981]" : "bg-[#102B22]"
                  }`}
                />
              </div>
              <span className="font-mono text-[11px] font-bold text-white">
                {light === "RED" ? "ĐÈN ĐỎ" : light === "YELLOW" ? "ĐÈN VÀNG" : light === "GREEN" ? "ĐÈN XANH" : "CHỜ TÍN HIỆU"}
              </span>
            </div>
          }
        />
      </div>

      {/* Right 40% (5 cols): Evidence Card + Violation Table */}
      <div className="flex min-h-0 flex-col gap-4 lg:col-span-5">
        {/* 1. Evidence Card */}
        <div className="rounded-2xl border border-[#24242E] bg-[#111116] p-4">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-xs font-bold text-white">Bằng chứng Vi phạm đang chọn</h3>
            <span className="rounded-full border border-[#FF2E54]/60 bg-[#FF2E54]/20 px-2.5 py-0.5 font-mono text-[9px] font-bold text-white">
              VƯỢT ĐÈN ĐỎ
            </span>
          </div>

          {selected ? (
            <>
              <div className="grid grid-cols-2 gap-2.5">
                <div className="space-y-1">
                  <div className="flex h-28 items-center justify-center overflow-hidden rounded-lg border border-[#FF2E54]/40 bg-[#09090D]">
                    {selected.scene_image_url ? (
                      <img
                        src={selected.scene_image_url}
                        alt="Toàn cảnh vi phạm"
                        className="h-full w-full object-cover"
                      />
                    ) : (
                      <span className="font-mono text-[10px] text-[#71717A]">Chưa có ảnh toàn cảnh</span>
                    )}
                  </div>
                  <div className="text-[10px] text-[#A1A1AA]">Ảnh toàn cảnh vượt vạch đỏ</div>
                </div>

                <div className="space-y-1">
                  <div className="flex h-28 flex-col items-center justify-center overflow-hidden rounded-lg border border-[#FF64DA]/40 bg-[#09090D] p-2">
                    {selected.plate_image_url ? (
                      <img
                        src={selected.plate_image_url}
                        alt="Crop biển số"
                        className="max-h-full max-w-full rounded object-contain"
                      />
                    ) : (
                      <div className="rounded border-2 border-[#0A0F29] bg-white px-3 py-1.5 font-mono text-lg font-bold text-[#09090B]">
                        {selected.license_plate}
                      </div>
                    )}
                  </div>
                  <div className="text-[10px] text-[#A1A1AA]">Ảnh crop rõ nét biển số (OCR)</div>
                </div>
              </div>

              <div className="mt-3 grid grid-cols-2 gap-2">
                <div className="rounded-lg bg-[#18181F] px-3 py-2">
                  <div className="text-[10px] text-[#71717A]">Biển số nhận diện</div>
                  <div className="font-mono text-sm font-bold text-[#E1FF25]">
                    {selected.license_plate}
                  </div>
                </div>
                <div className="rounded-lg bg-[#18181F] px-3 py-2">
                  <div className="text-[10px] text-[#71717A]">Thời gian chính xác</div>
                  <div className="font-mono text-xs font-bold text-white">
                    {new Date(selected.occurred_at).toLocaleString("vi-VN", { hour12: false })}
                  </div>
                </div>
                <div className="rounded-lg bg-[#18181F] px-3 py-2">
                  <div className="text-[10px] text-[#71717A]">Loại phương tiện</div>
                  <div className="text-xs font-bold capitalize text-white">{selected.vehicle_type}</div>
                </div>
                <div className="rounded-lg bg-[#18181F] px-3 py-2">
                  <div className="text-[10px] text-[#71717A]">Độ tin cậy OCR</div>
                  <div className="font-mono text-xs font-bold text-[#10B981]">
                    {(selected.ocr_confidence * 100).toFixed(1)}% · PaddleOCR
                  </div>
                </div>
              </div>

              <div className="mt-3 flex items-center gap-2">
                <button
                  onClick={() => handleStatus(selected.id, "verified")}
                  className="flex flex-1 items-center justify-center gap-1 rounded-lg bg-white py-1.5 text-[11px] font-bold text-[#09090B] hover:bg-white/90"
                >
                  <Check className="h-3.5 w-3.5" />
                  Xác minh vi phạm
                </button>
                <button
                  onClick={() => handleStatus(selected.id, "dismissed")}
                  className="flex items-center justify-center gap-1 rounded-lg border border-white/20 bg-white/10 px-3 py-1.5 text-[11px] font-semibold text-white hover:bg-white/15"
                >
                  <X className="h-3.5 w-3.5" />
                  Bỏ qua
                </button>
              </div>
            </>
          ) : (
            <div className="py-6 text-center text-xs text-[#71717A]">
              Chưa có bản ghi vi phạm nào.
            </div>
          )}
        </div>

        {/* 2. Violation History Table */}
        <div className="flex min-h-0 flex-1 flex-col rounded-2xl border border-[#24242E] bg-[#111116] p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-xs font-bold text-white">Lịch sử Vi phạm ({items.length})</h3>
            <div className="flex items-center gap-1.5">
              <button
                onClick={handleSync}
                disabled={syncing}
                className="flex items-center gap-1 rounded-lg border border-white/20 bg-white/10 px-2.5 py-1.5 text-[10px] font-semibold text-white hover:bg-white/15"
                title="Đồng bộ mới nhất từ red_light_violations.csv"
              >
                <RefreshCw className={`h-3 w-3 ${syncing ? "animate-spin" : ""}`} />
                Sync CSV
              </button>
              <a
                href={api.exportViolationsCsvUrl(searchPlate || undefined)}
                download
                className="flex items-center gap-1 rounded-lg bg-white px-2.5 py-1.5 text-[10px] font-bold text-[#09090B] hover:bg-white/90"
              >
                <Download className="h-3 w-3" />
                Xuất biên bản / CSV
              </a>
            </div>
          </div>

          <div className="mb-3 flex gap-2">
            <div className="relative flex-1">
              <Search className="absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#71717A]" />
              <input
                type="text"
                value={searchPlate}
                onChange={(e) => setSearchPlate(e.target.value)}
                placeholder="Tìm biển số (VD: 75-F1, 30A...)"
                className="w-full rounded-lg border border-[#24242E] bg-[#0A0A0E] py-1.5 pl-8 pr-3 text-xs text-white outline-none focus:border-white/40"
              />
            </div>
            <input
              type="date"
              value={dateFilter}
              onChange={(e) => setDateFilter(e.target.value)}
              className="rounded-lg border border-[#24242E] bg-[#0A0A0E] px-2.5 py-1.5 font-mono text-[11px] text-[#A1A1AA] outline-none focus:border-white/40"
            />
          </div>

          <div className="flex-1 space-y-1.5 overflow-y-auto pr-1">
            {items.map((v) => {
              const isSel = selected?.id === v.id;
              return (
                <button
                  key={v.id}
                  onClick={() => setSelected(v)}
                  className={`flex w-full items-center justify-between rounded-lg border px-3 py-2 text-left transition ${
                    isSel
                      ? "border-[#E1FF25]/70 bg-[#1E1E28]"
                      : "border-[#24242E] bg-[#18181F]/50 hover:bg-[#18181F]"
                  }`}
                >
                  <span className={`font-mono text-xs font-bold ${isSel ? "text-[#E1FF25]" : "text-white"}`}>
                    {v.license_plate}
                  </span>
                  <span className="font-mono text-[10px] text-[#A1A1AA]">
                    {new Date(v.occurred_at).toLocaleTimeString("vi-VN", { hour12: false })}
                  </span>
                  <span className="text-[11px] capitalize text-[#A1A1AA]">{v.vehicle_type}</span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[9px] font-bold ${
                      v.status === "verified"
                        ? "bg-[#10B981]/20 text-[#34D399]"
                        : v.status === "dismissed"
                          ? "bg-white/10 text-[#71717A]"
                          : "bg-[#E1FF25]/20 text-[#E1FF25]"
                    }`}
                  >
                    {v.status === "verified" ? "Đã xác minh" : v.status === "dismissed" ? "Đã bỏ qua" : "Chờ duyệt"}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}
