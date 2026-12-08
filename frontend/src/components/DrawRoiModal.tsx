import { useCallback, useEffect, useRef, useState } from "react";
import { Check, Layers, Minus, Plus, RotateCcw, Save, Trash2, X } from "lucide-react";
import { api, type TabMode } from "../api/client";

type Pt = [number, number];

interface ZoneDraft {
  id: string;
  name: string;
  points: Pt[];
}

type DragTarget =
  | { kind: "stop_line"; index: number }
  | { kind: "right_turn"; index: number }
  | { kind: "roi"; zoneIdx: number; index: number }
  | null;

interface DrawRoiModalProps {
  open: boolean;
  onClose: () => void;
  source: string;
  activeMode: TabMode;
  onSaved: (kind: "roi" | "red_light") => void;
}

const ZONE_HEX_COLORS = ["#00E5FF", "#E1FF25", "#FF64DA", "#10B981", "#F59E0B", "#4C6BFF"];

export function DrawRoiModal({ open, onClose, source, activeMode, onSaved }: DrawRoiModalProps) {
  const [drawTab, setDrawTab] = useState<"roi" | "red_light">(
    activeMode === "violations" ? "red_light" : "roi"
  );
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Preview frame & native dimensions
  const [imgSrc, setImgSrc] = useState<string | null>(null);
  const [frameSize, setFrameSize] = useState<[number, number]>([1280, 720]);
  const [roiId, setRoiId] = useState<string>("");

  // Multi-Zone Polygon ROI state
  const [zones, setZones] = useState<ZoneDraft[]>([{ id: "zone_1", name: "Zone 1", points: [] }]);
  const [activeZoneIdx, setActiveZoneIdx] = useState<number>(0);

  // Red-light Stop Line & Right-Turn Zone state
  const [redSubMode, setRedSubMode] = useState<"stop_line" | "right_turn">("stop_line");
  const [stopLine, setStopLine] = useState<Pt[]>([]);
  const [rightTurnZone, setRightTurnZone] = useState<Pt[]>([]);
  const [allowRightTurn, setAllowRightTurn] = useState<boolean>(false);

  // Interactive cursor preview & vertex dragging
  const [hoverPt, setHoverPt] = useState<Pt | null>(null);
  const [dragTarget, setDragTarget] = useState<DragTarget>(null);
  const didDragRef = useRef(false);
  const svgRef = useRef<SVGSVGElement | null>(null);

  useEffect(() => {
    if (!open) return;
    setDrawTab(activeMode === "violations" ? "red_light" : "roi");
    setError(null);
    setNotice(null);
    setHoverPt(null);
    setDragTarget(null);

    if (!source) {
      setError("Hãy chọn một Video cục bộ hoặc link YouTube Live trước khi vẽ ROI.");
      return;
    }

    let cancelled = false;
    const loadFrameAndRoi = async () => {
      setLoading(true);
      try {
        const preview = await api.getPreviewFrame(source);
        if (cancelled) return;
        setImgSrc(preview.image_base64);
        setFrameSize([preview.width, preview.height]);

        const cfg = await api.getRoiConfig(source, preview.width, preview.height);
        if (cancelled) return;
        setRoiId(cfg.roi_id);

        if (cfg.zones && cfg.zones.length > 0) {
          setZones(cfg.zones);
          setActiveZoneIdx(0);
        } else {
          setZones([{ id: "zone_1", name: "Zone 1", points: [] }]);
          setActiveZoneIdx(0);
        }

        const hasSL = Boolean(cfg.red_light?.stop_line && cfg.red_light.stop_line.length === 2);
        setStopLine(hasSL ? (cfg.red_light.stop_line as Pt[]) : []);
        setRightTurnZone(cfg.red_light?.right_turn_zone || []);
        setAllowRightTurn(Boolean(cfg.red_light?.allow_right_turn));

        const loadedNotes: string[] = [];
        if (cfg.zones?.length) loadedNotes.push(`${cfg.zones.length} vùng ROI`);
        if (hasSL) loadedNotes.push("Vạch dừng đèn đỏ");
        if (loadedNotes.length > 0) {
          setNotice(`Đã nạp sẵn ${loadedNotes.join(" & ")} (${cfg.roi_id}). Kéo điểm để tinh chỉnh.`);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Không thể tải khung hình video.");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    };

    loadFrameAndRoi();
    return () => {
      cancelled = true;
    };
  }, [open, source, activeMode]);

  const handleUndo = useCallback(() => {
    if (drawTab === "roi") {
      setZones((prev) =>
        prev.map((z, idx) => (idx === activeZoneIdx ? { ...z, points: z.points.slice(0, -1) } : z))
      );
    } else if (redSubMode === "stop_line") {
      setStopLine((prev) => prev.slice(0, -1));
    } else {
      setRightTurnZone((prev) => prev.slice(0, -1));
    }
  }, [drawTab, activeZoneIdx, redSubMode]);

  const handleSave = useCallback(async () => {
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      if (drawTab === "roi") {
        const validZones = zones.filter((z) => z.points.length >= 3);
        if (validZones.length === 0) {
          setError("Mỗi vùng ROI cần chấm ít nhất 3 điểm tạo thành đa giác.");
          setSaving(false);
          return;
        }
        const res = await api.saveRoiConfig({
          video_source: source,
          frame_size: frameSize,
          zones: validZones,
        });
        setNotice(`Đã lưu ${res.zones_count} vùng ROI vào Core (${res.roi_id}).`);
        onSaved("roi");
        window.setTimeout(() => onClose(), 500);
      } else {
        if (stopLine.length !== 2) {
          setError("Vạch dừng đèn đỏ (Stop Line) cần đúng 2 điểm (S1 và S2).");
          setSaving(false);
          return;
        }
        const hasRt = rightTurnZone.length >= 3;
        await api.saveRedLightLine({
          video_source: source,
          stop_line: stopLine,
          right_turn_zone: hasRt ? rightTurnZone : null,
          allow_right_turn: allowRightTurn || hasRt,
          frame_size: frameSize,
        });
        setNotice("Đã lưu Vạch dừng đèn đỏ & Vùng rẽ phải vào Core.");
        onSaved("red_light");
        window.setTimeout(() => onClose(), 500);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Lưu cấu hình thất bại.");
    } finally {
      setSaving(false);
    }
  }, [drawTab, zones, source, frameSize, stopLine, rightTurnZone, allowRightTurn, onSaved, onClose]);

  // Keyboard shortcuts: Ctrl+Z (Undo), Enter (Save), Esc (Close)
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        handleUndo();
      } else if (e.key === "Enter" && !saving && !loading && imgSrc) {
        e.preventDefault();
        handleSave();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose, handleUndo, handleSave, saving, loading, imgSrc]);

  if (!open) return null;

  const clientToFramePt = (clientX: number, clientY: number, snapOrigin?: Pt, shiftKey?: boolean): Pt => {
    if (!svgRef.current) return [0, 0];
    const rect = svgRef.current.getBoundingClientRect();
    let x = Math.max(0, Math.min(frameSize[0], Math.round(((clientX - rect.left) / rect.width) * frameSize[0])));
    let y = Math.max(0, Math.min(frameSize[1], Math.round(((clientY - rect.top) / rect.height) * frameSize[1])));

    // Giữ Shift để tự động khóa thẳng ngang (0°) hoặc thẳng đứng (90°)
    if (shiftKey && snapOrigin) {
      const dx = Math.abs(x - snapOrigin[0]);
      const dy = Math.abs(y - snapOrigin[1]);
      if (dx >= dy) y = snapOrigin[1];
      else x = snapOrigin[0];
    }
    return [x, y];
  };

  const handleMouseMove = (e: React.MouseEvent<SVGSVGElement>) => {
    const snapOrigin =
      drawTab === "red_light" && redSubMode === "stop_line"
        ? dragTarget?.kind === "stop_line"
          ? stopLine[1 - dragTarget.index]
          : stopLine.length === 1
            ? stopLine[0]
            : undefined
        : undefined;

    const pt = clientToFramePt(e.clientX, e.clientY, snapOrigin, e.shiftKey);
    setHoverPt(pt);

    if (!dragTarget) return;
    didDragRef.current = true;
    if (dragTarget.kind === "stop_line") {
      setStopLine((prev) => prev.map((p, i) => (i === dragTarget.index ? pt : p)));
    } else if (dragTarget.kind === "right_turn") {
      setRightTurnZone((prev) => prev.map((p, i) => (i === dragTarget.index ? pt : p)));
    } else if (dragTarget.kind === "roi") {
      setZones((prev) =>
        prev.map((z, zi) =>
          zi === dragTarget.zoneIdx
            ? { ...z, points: z.points.map((p, pi) => (pi === dragTarget.index ? pt : p)) }
            : z
        )
      );
    }
  };

  const handleMouseUp = () => {
    if (dragTarget) {
      setDragTarget(null);
      window.setTimeout(() => {
        didDragRef.current = false;
      }, 30);
    }
  };

  const handleCanvasClick = (e: React.MouseEvent<SVGSVGElement>) => {
    if (didDragRef.current) return;
    const snapOrigin =
      drawTab === "red_light" && redSubMode === "stop_line" && stopLine.length === 1
        ? stopLine[0]
        : undefined;
    const pt = clientToFramePt(e.clientX, e.clientY, snapOrigin, e.shiftKey);

    setError(null);
    if (drawTab === "roi") {
      setZones((prev) =>
        prev.map((z, idx) => (idx === activeZoneIdx ? { ...z, points: [...z.points, pt] } : z))
      );
    } else if (redSubMode === "stop_line") {
      setStopLine((prev) => (prev.length >= 2 ? [prev[0], pt] : [...prev, pt]));
    } else {
      setRightTurnZone((prev) => [...prev, pt]);
      setAllowRightTurn(true);
    }
  };

  const handleRightClick = (e: React.MouseEvent<SVGSVGElement>) => {
    e.preventDefault();
    handleUndo();
  };

  const handleHorizontalPreset = () => {
    const [w, h] = frameSize;
    const y = Math.round(h * 0.65);
    setStopLine([
      [Math.round(w * 0.16), y],
      [Math.round(w * 0.84), y],
    ]);
    setRedSubMode("stop_line");
    setError(null);
    setNotice("Đã tạo vạch ngang mẫu — kéo 2 đầu S1 / S2 để căn khớp vạch đường thực tế.");
  };

  const handleAddZone = () => {
    const nextNum = zones.length + 1;
    setZones((prev) => [...prev, { id: `zone_${nextNum}`, name: `Zone ${nextNum}`, points: [] }]);
    setActiveZoneIdx(zones.length);
  };

  const handleDeleteActiveZone = () => {
    if (zones.length <= 1) {
      setZones([{ id: "zone_1", name: "Zone 1", points: [] }]);
      setActiveZoneIdx(0);
      return;
    }
    const next = zones.filter((_, idx) => idx !== activeZoneIdx);
    setZones(next);
    setActiveZoneIdx(Math.max(0, activeZoneIdx - 1));
  };

  const strokeUnit = Math.max(2, frameSize[0] / 380);
  const handleRadius = Math.max(7, frameSize[0] / 140);
  const fontUnit = Math.max(13, Math.round(frameSize[0] / 72));

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm">
      <div className="flex max-h-[94vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-[#24242E] bg-[#111116] shadow-2xl">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#24242E] px-5 py-3.5">
          <div className="flex items-center gap-2.5">
            <Layers className="h-4 w-4 text-[#E1FF25]" />
            <div>
              <h3 className="text-sm font-bold text-white">
                Công cụ Vẽ Vùng ROI &amp; Vạch Dừng Đèn Đỏ (Tương tác trực tiếp)
              </h3>
              <div className="font-mono text-[10px] text-[#71717A]">
                {roiId ? `Video ID: ${roiId} · ` : ""}
                Độ phân giải gốc: {frameSize[0]}×{frameSize[1]}px
                {hoverPt ? ` · Con trỏ: (${hoverPt[0]}, ${hoverPt[1]})` : ""}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <div className="flex rounded-lg bg-[#0A0A0E] p-1">
              <button
                onClick={() => setDrawTab("roi")}
                className={`rounded-md px-3 py-1 text-[11px] font-bold transition ${
                  drawTab === "roi" ? "bg-white text-[#09090B]" : "text-[#A1A1AA] hover:text-white"
                }`}
              >
                Vẽ Đa giác ROI (Multi-Zone)
              </button>
              <button
                onClick={() => setDrawTab("red_light")}
                className={`rounded-md px-3 py-1 text-[11px] font-bold transition ${
                  drawTab === "red_light" ? "bg-white text-[#09090B]" : "text-[#A1A1AA] hover:text-white"
                }`}
              >
                Vẽ Vạch Đèn Đỏ (Stop Line)
              </button>
            </div>

            <button
              onClick={onClose}
              className="rounded-lg p-1.5 text-[#A1A1AA] hover:bg-white/10 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Toolbar */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#24242E] bg-[#0A0A0E] px-5 py-2.5">
          {drawTab === "roi" ? (
            <div className="flex flex-wrap items-center gap-1.5">
              {zones.map((z, idx) => {
                const col = ZONE_HEX_COLORS[idx % ZONE_HEX_COLORS.length];
                const isAct = idx === activeZoneIdx;
                return (
                  <button
                    key={z.id}
                    onClick={() => setActiveZoneIdx(idx)}
                    className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[11px] font-bold transition ${
                      isAct
                        ? "border-white/50 bg-[#1C1C24] text-white"
                        : "border-[#24242E] bg-[#111116] text-[#A1A1AA] hover:text-white"
                    }`}
                  >
                    <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: col }} />
                    {z.name} ({z.points.length}đ)
                  </button>
                );
              })}
              <button
                onClick={handleAddZone}
                className="flex items-center gap-1 rounded-lg border border-white/20 bg-white/10 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-white/15"
              >
                <Plus className="h-3 w-3 text-[#E1FF25]" />
                Thêm Zone
              </button>
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              <button
                onClick={() => setRedSubMode("stop_line")}
                className={`rounded-lg border px-2.5 py-1 text-[11px] font-bold ${
                  redSubMode === "stop_line"
                    ? "border-[#FF2E54] bg-[#FF2E54]/20 text-white"
                    : "border-[#24242E] bg-[#111116] text-[#A1A1AA]"
                }`}
              >
                1. Vạch dừng Đèn đỏ ({stopLine.length}/2)
              </button>
              <button
                onClick={handleHorizontalPreset}
                className="flex items-center gap-1 rounded-lg border border-[#E1FF25]/40 bg-[#E1FF25]/10 px-2.5 py-1 text-[11px] font-bold text-[#E1FF25] hover:bg-[#E1FF25]/20"
                title="Tạo nhanh vạch dừng nằm ngang giữa đường rồi kéo chỉnh 2 đầu S1/S2"
              >
                <Minus className="h-3 w-3" />
                Vạch ngang nhanh
              </button>
              <button
                onClick={() => setRedSubMode("right_turn")}
                className={`rounded-lg border px-2.5 py-1 text-[11px] font-bold ${
                  redSubMode === "right_turn"
                    ? "border-[#10B981] bg-[#10B981]/20 text-white"
                    : "border-[#24242E] bg-[#111116] text-[#A1A1AA]"
                }`}
              >
                2. Vùng rẽ phải ({rightTurnZone.length}đ)
              </button>
              <label className="ml-1 flex cursor-pointer items-center gap-1.5 text-[11px] text-[#D4D4D8]">
                <input
                  type="checkbox"
                  checked={allowRightTurn}
                  onChange={(e) => setAllowRightTurn(e.target.checked)}
                  className="accent-[#E1FF25]"
                />
                Cho phép rẽ phải
              </label>
            </div>
          )}

          <div className="flex items-center gap-1.5">
            <button
              onClick={handleUndo}
              className="flex items-center gap-1 rounded-lg border border-white/15 bg-white/5 px-2.5 py-1 text-[11px] font-semibold text-[#D4D4D8] hover:bg-white/10"
              title="Hoàn tác điểm cuối (Chuột phải hoặc Ctrl+Z)"
            >
              <RotateCcw className="h-3 w-3" />
              Hoàn tác
            </button>
            <button
              onClick={() => {
                if (drawTab === "roi") handleDeleteActiveZone();
                else if (redSubMode === "stop_line") setStopLine([]);
                else setRightTurnZone([]);
              }}
              className="flex items-center gap-1 rounded-lg border border-[#FF2E54]/40 bg-[#FF2E54]/10 px-2.5 py-1 text-[11px] font-semibold text-[#FF8DA1] hover:bg-[#FF2E54]/20"
            >
              <Trash2 className="h-3 w-3" />
              Xóa vùng này
            </button>
          </div>
        </div>

        {/* Interactive Drawing Canvas */}
        <div className="relative flex flex-1 items-center justify-center overflow-auto bg-[#050507] p-4">
          {loading ? (
            <div className="py-20 font-mono text-xs text-[#A1A1AA]">
              Đang trích xuất khung hình gốc từ video...
            </div>
          ) : imgSrc ? (
            <div
              className="relative max-h-[60vh] w-full overflow-hidden rounded-xl border border-[#343442]"
              style={{ aspectRatio: `${frameSize[0]} / ${frameSize[1]}` }}
            >
              <img
                src={imgSrc}
                alt="Video Frame Preview"
                className="h-full w-full select-none object-contain"
                draggable={false}
              />
              <svg
                ref={svgRef}
                viewBox={`0 0 ${frameSize[0]} ${frameSize[1]}`}
                onClick={handleCanvasClick}
                onContextMenu={handleRightClick}
                onMouseMove={handleMouseMove}
                onMouseUp={handleMouseUp}
                onMouseLeave={() => {
                  setHoverPt(null);
                  setDragTarget(null);
                }}
                className={`absolute inset-0 h-full w-full ${dragTarget ? "cursor-grabbing" : "cursor-crosshair"}`}
              >
                {/* Precision Crosshair Guides following mouse */}
                {hoverPt && !dragTarget && (
                  <g pointerEvents="none" opacity={0.45}>
                    <line
                      x1={0}
                      y1={hoverPt[1]}
                      x2={frameSize[0]}
                      y2={hoverPt[1]}
                      stroke="#FFFFFF"
                      strokeWidth={Math.max(1, strokeUnit * 0.45)}
                      strokeDasharray={`${strokeUnit * 3} ${strokeUnit * 3}`}
                    />
                    <line
                      x1={hoverPt[0]}
                      y1={0}
                      x2={hoverPt[0]}
                      y2={frameSize[1]}
                      stroke="#FFFFFF"
                      strokeWidth={Math.max(1, strokeUnit * 0.45)}
                      strokeDasharray={`${strokeUnit * 3} ${strokeUnit * 3}`}
                    />
                  </g>
                )}

                {/* Render Polygon ROI Zones */}
                {drawTab === "roi" &&
                  zones.map((z, idx) => {
                    const col = ZONE_HEX_COLORS[idx % ZONE_HEX_COLORS.length];
                    const ptsStr = z.points.map((p) => `${p[0]},${p[1]}`).join(" ");
                    const lastPt = z.points[z.points.length - 1];
                    return (
                      <g key={z.id}>
                        {z.points.length >= 3 && (
                          <polygon
                            points={ptsStr}
                            fill={col}
                            fillOpacity={idx === activeZoneIdx ? 0.24 : 0.12}
                            stroke={col}
                            strokeWidth={strokeUnit}
                          />
                        )}
                        {z.points.length === 2 && (
                          <line
                            x1={z.points[0][0]}
                            y1={z.points[0][1]}
                            x2={z.points[1][0]}
                            y2={z.points[1][1]}
                            stroke={col}
                            strokeWidth={strokeUnit}
                          />
                        )}
                        {/* Live rubber-band preview to mouse */}
                        {idx === activeZoneIdx && lastPt && hoverPt && !dragTarget && (
                          <line
                            x1={lastPt[0]}
                            y1={lastPt[1]}
                            x2={hoverPt[0]}
                            y2={hoverPt[1]}
                            stroke={col}
                            strokeWidth={strokeUnit * 0.85}
                            strokeDasharray={`${strokeUnit * 3} ${strokeUnit * 2}`}
                            pointerEvents="none"
                          />
                        )}
                        {z.points.map((p, pi) => (
                          <circle
                            key={pi}
                            cx={p[0]}
                            cy={p[1]}
                            r={handleRadius}
                            fill={col}
                            stroke="#050507"
                            strokeWidth={strokeUnit * 0.7}
                            className="cursor-grab"
                            onMouseDown={(e) => {
                              e.stopPropagation();
                              setDragTarget({ kind: "roi", zoneIdx: idx, index: pi });
                            }}
                          />
                        ))}
                      </g>
                    );
                  })}

                {/* Render Red-Light Stop Line & Right-Turn Zone */}
                {drawTab === "red_light" && (
                  <>
                    {/* Right-Turn Zone Polygon */}
                    {rightTurnZone.length >= 3 && (
                      <polygon
                        points={rightTurnZone.map((p) => `${p[0]},${p[1]}`).join(" ")}
                        fill="#10B981"
                        fillOpacity={0.22}
                        stroke="#10B981"
                        strokeWidth={strokeUnit}
                      />
                    )}
                    {rightTurnZone.length === 2 && (
                      <line
                        x1={rightTurnZone[0][0]}
                        y1={rightTurnZone[0][1]}
                        x2={rightTurnZone[1][0]}
                        y2={rightTurnZone[1][1]}
                        stroke="#10B981"
                        strokeWidth={strokeUnit}
                      />
                    )}
                    {redSubMode === "right_turn" && rightTurnZone.length > 0 && hoverPt && !dragTarget && (
                      <line
                        x1={rightTurnZone[rightTurnZone.length - 1][0]}
                        y1={rightTurnZone[rightTurnZone.length - 1][1]}
                        x2={hoverPt[0]}
                        y2={hoverPt[1]}
                        stroke="#10B981"
                        strokeWidth={strokeUnit * 0.85}
                        strokeDasharray={`${strokeUnit * 3} ${strokeUnit * 2}`}
                        pointerEvents="none"
                      />
                    )}
                    {rightTurnZone.map((p, i) => (
                      <g key={`rt_${i}`}>
                        <circle
                          cx={p[0]}
                          cy={p[1]}
                          r={handleRadius}
                          fill="#10B981"
                          stroke="#050507"
                          strokeWidth={strokeUnit * 0.7}
                          className="cursor-grab"
                          onMouseDown={(e) => {
                            e.stopPropagation();
                            setDragTarget({ kind: "right_turn", index: i });
                          }}
                        />
                        <text
                          x={p[0] + handleRadius * 1.3}
                          y={p[1] - handleRadius * 0.6}
                          fill="#34D399"
                          fontSize={fontUnit}
                          fontWeight="700"
                          pointerEvents="none"
                        >
                          R{i + 1}
                        </text>
                      </g>
                    ))}

                    {/* Live rubber-band preview for Stop Line when only S1 is placed */}
                    {redSubMode === "stop_line" && stopLine.length === 1 && hoverPt && !dragTarget && (
                      <line
                        x1={stopLine[0][0]}
                        y1={stopLine[0][1]}
                        x2={hoverPt[0]}
                        y2={hoverPt[1]}
                        stroke="#FF2E54"
                        strokeWidth={strokeUnit * 1.4}
                        strokeDasharray={`${strokeUnit * 4} ${strokeUnit * 3}`}
                        pointerEvents="none"
                      />
                    )}

                    {/* Final Glowing Stop Line (S1 -> S2) */}
                    {stopLine.length === 2 && (() => {
                      const mx = Math.round((stopLine[0][0] + stopLine[1][0]) / 2);
                      const my = Math.round((stopLine[0][1] + stopLine[1][1]) / 2);
                      return (
                        <g pointerEvents="none">
                          <line
                            x1={stopLine[0][0]}
                            y1={stopLine[0][1]}
                            x2={stopLine[1][0]}
                            y2={stopLine[1][1]}
                            stroke="#FF2E54"
                            strokeOpacity={0.35}
                            strokeWidth={strokeUnit * 4}
                            strokeLinecap="round"
                          />
                          <line
                            x1={stopLine[0][0]}
                            y1={stopLine[0][1]}
                            x2={stopLine[1][0]}
                            y2={stopLine[1][1]}
                            stroke="#FF2E54"
                            strokeWidth={strokeUnit * 1.8}
                            strokeLinecap="round"
                          />
                          <rect
                            x={mx - fontUnit * 6.5}
                            y={my - fontUnit * 1.9}
                            width={fontUnit * 13}
                            height={fontUnit * 1.5}
                            rx={4}
                            fill="#FF2E54"
                          />
                          <text
                            x={mx}
                            y={my - fontUnit * 0.85}
                            textAnchor="middle"
                            fill="#FFFFFF"
                            fontSize={fontUnit * 0.9}
                            fontWeight="700"
                          >
                            STOP LINE · VẠCH DỪNG
                          </text>
                        </g>
                      );
                    })()}

                    {/* Draggable Stop Line Endpoints S1 & S2 */}
                    {stopLine.map((p, i) => (
                      <g key={`sl_${i}`}>
                        <circle
                          cx={p[0]}
                          cy={p[1]}
                          r={handleRadius * 1.25}
                          fill="#FF2E54"
                          stroke="#FFFFFF"
                          strokeWidth={strokeUnit * 0.9}
                          className="cursor-grab"
                          onMouseDown={(e) => {
                            e.stopPropagation();
                            setDragTarget({ kind: "stop_line", index: i });
                          }}
                        />
                        <text
                          x={p[0] + handleRadius * 1.6}
                          y={p[1] - handleRadius * 0.7}
                          fill="#FFFFFF"
                          fontSize={fontUnit * 1.05}
                          fontWeight="800"
                          pointerEvents="none"
                        >
                          S{i + 1}
                        </text>
                      </g>
                    ))}
                  </>
                )}
              </svg>
            </div>
          ) : (
            <div className="py-16 text-xs text-[#71717A]">Chưa có khung hình preview.</div>
          )}
        </div>

        {/* Footer */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#24242E] bg-[#0A0A0E] px-5 py-3">
          <div className="text-[11px]">
            {error ? (
              <span className="text-[#FF8DA1]">{error}</span>
            ) : notice ? (
              <span className="flex items-center gap-1 text-[#34D399]">
                <Check className="h-3.5 w-3.5" />
                {notice}
              </span>
            ) : (
              <span className="text-[#A1A1AA]">
                {drawTab === "roi"
                  ? "Click chấm đỉnh · Kéo điểm để chỉnh · Chuột phải / Ctrl+Z để Hoàn tác · Enter để Lưu."
                  : "Click 2 điểm S1–S2 (giữ Shift để khóa thẳng ngang/dọc) · Kéo S1/S2 để tinh chỉnh · Chuột phải để Hoàn tác."}
              </span>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              onClick={onClose}
              className="rounded-lg border border-white/20 bg-white/10 px-4 py-2 text-xs font-semibold text-white hover:bg-white/15"
            >
              Đóng
            </button>
            <button
              onClick={handleSave}
              disabled={saving || loading || !imgSrc}
              className="flex items-center gap-1.5 rounded-lg bg-white px-4 py-2 text-xs font-bold text-[#09090B] transition hover:bg-white/90 disabled:opacity-40"
            >
              <Save className="h-3.5 w-3.5" />
              {saving
                ? "Đang lưu..."
                : drawTab === "roi"
                  ? "Lưu vùng ROI vào Core"
                  : "Lưu Vạch dừng vào Core"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
