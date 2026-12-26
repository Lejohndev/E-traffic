import { useEffect, useRef, useState } from "react";
import {
  Activity,
  Check,
  Eye,
  EyeOff,
  Loader2,
  Radar,
  Save,
  ScanLine,
  Send,
  ShieldAlert,
  X,
} from "lucide-react";
import { api, type TelegramCategory, type TelegramConfig } from "../api/client";

interface TelegramModalProps {
  open: boolean;
  onClose: () => void;
  onStatusChange?: (configured: boolean) => void;
}

const CHANNEL_TABS: Array<{
  key: TelegramCategory;
  shortLabel: string;
  title: string;
  desc: string;
  icon: typeof Activity;
}> = [
  {
    key: "congestion",
    shortLabel: "1. Lưu lượng",
    title: "Bot 1 · Cảnh báo Lưu lượng & Mật độ xe",
    desc: "Gửi kèm ảnh đoạn đường khi chuyển ngưỡng (Mật độ cao / cực kì cao) và nhắc lại mỗi 30s.",
    icon: Activity,
  },
  {
    key: "violations",
    shortLabel: "2. Đèn đỏ & Biển số",
    title: "Bot 2 · Cảnh báo Vượt đèn đỏ & Biển số",
    desc: "Gửi kèm ảnh bằng chứng & biển số OCR sau khi video xác nhận xong xe vi phạm (đã loại vùng cho vượt).",
    icon: ScanLine,
  },
  {
    key: "accidents",
    shortLabel: "3. Tai nạn",
    title: "Bot 3 · Cảnh báo Tai nạn giao thông",
    desc: "Gửi khẩn cấp kèm ảnh hiện trường và địa chỉ tuyến đường ngay khi phát hiện tai nạn.",
    icon: ShieldAlert,
  },
];

interface ChannelDraft {
  botToken: string;
  chatId: string;
  enabled: boolean;
}

const EMPTY_DRAFTS: Record<TelegramCategory, ChannelDraft> = {
  congestion: { botToken: "", chatId: "", enabled: true },
  violations: { botToken: "", chatId: "", enabled: true },
  accidents: { botToken: "", chatId: "", enabled: true },
};

export function TelegramModal({ open, onClose, onStatusChange }: TelegramModalProps) {
  const [config, setConfig] = useState<TelegramConfig | null>(null);
  const [activeCat, setActiveCat] = useState<TelegramCategory>("congestion");
  const [drafts, setDrafts] = useState<Record<TelegramCategory, ChannelDraft>>(EMPTY_DRAFTS);
  const [showToken, setShowToken] = useState(true);

  const [detectedChats, setDetectedChats] = useState<
    Array<{ chat_id: string; type: string; label: string; username: string }>
  >([]);
  const [busy, setBusy] = useState<"detect" | "save" | "test" | null>(null);
  const [notice, setNotice] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  const onStatusChangeRef = useRef(onStatusChange);
  onStatusChangeRef.current = onStatusChange;

  // Chỉ tải cấu hình ĐÚNG 1 LẦN khi mở modal — không reset ô nhập theo đồng hồ App
  useEffect(() => {
    if (!open) return;
    setNotice(null);
    setDetectedChats([]);
    let cancelled = false;
    api
      .getTelegramConfig()
      .then((res) => {
        if (cancelled) return;
        setConfig(res);
        setDrafts({
          congestion: {
            botToken: "",
            chatId: res.channels?.congestion?.chat_id || "",
            enabled: res.channels?.congestion?.enabled ?? true,
          },
          violations: {
            botToken: "",
            chatId: res.channels?.violations?.chat_id || "",
            enabled: res.channels?.violations?.enabled ?? true,
          },
          accidents: {
            botToken: "",
            chatId: res.channels?.accidents?.chat_id || "",
            enabled: res.channels?.accidents?.enabled ?? true,
          },
        });
        onStatusChangeRef.current?.(res.configured);
      })
      .catch(() => {
        if (!cancelled) {
          setNotice({ kind: "err", text: "Không tải được cấu hình Telegram từ Backend." });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [open]);

  if (!open) return null;

  const currentTab = CHANNEL_TABS.find((t) => t.key === activeCat) || CHANNEL_TABS[0];
  const currentChannel = config?.channels?.[activeCat];
  const currentDraft = drafts[activeCat];

  const updateDraft = (patch: Partial<ChannelDraft>) => {
    setDrafts((prev) => ({
      ...prev,
      [activeCat]: { ...prev[activeCat], ...patch },
    }));
  };

  const handleDetectChatId = async () => {
    setBusy("detect");
    setNotice(null);
    setDetectedChats([]);
    try {
      const res = await api.detectTelegramChatId(activeCat, currentDraft.botToken.trim() || undefined);
      if (!res.ok) {
        setNotice({ kind: "err", text: res.error || "Không tìm thấy Chat ID cho Bot này." });
      } else {
        setDetectedChats(res.chats || []);
        if (res.latest_chat_id) {
          updateDraft({ chatId: res.latest_chat_id });
        }
        setNotice({
          kind: "ok",
          text: `Đã dò thấy ${res.chats?.length || 1} tài khoản/nhóm cho ${currentTab.shortLabel}! Chat ID: ${res.latest_chat_id}`,
        });
      }
    } catch (err) {
      setNotice({ kind: "err", text: err instanceof Error ? err.message : "Lỗi dò Chat ID" });
    } finally {
      setBusy(null);
    }
  };

  const handleSave = async () => {
    setBusy("save");
    setNotice(null);
    try {
      const saved = await api.saveTelegramConfig({
        category: activeCat,
        bot_token: currentDraft.botToken.trim() || undefined,
        chat_id: currentDraft.chatId.trim(),
        enabled: currentDraft.enabled,
      });
      setConfig(saved);
      updateDraft({ botToken: "" });
      onStatusChangeRef.current?.(saved.configured);
      const ch = saved.channels?.[activeCat];
      setNotice({
        kind: "ok",
        text: ch?.configured
          ? `Đã lưu ${currentTab.title} vào Core/.env và kích hoạt LIVE ngay lập tức!`
          : `Đã lưu tùy chọn cho ${currentTab.shortLabel} (đang ở chế độ Demo/Mock vì chưa đủ Token & Chat ID).`,
      });
    } catch (err) {
      setNotice({ kind: "err", text: err instanceof Error ? err.message : "Lưu thất bại" });
    } finally {
      setBusy(null);
    }
  };

  const handleTest = async () => {
    setBusy("test");
    setNotice(null);
    try {
      // Tự động lưu trước nếu người dùng vừa nhập token hoặc sửa chat_id
      if (currentDraft.botToken.trim() || currentDraft.chatId.trim() !== (currentChannel?.chat_id || "")) {
        const saved = await api.saveTelegramConfig({
          category: activeCat,
          bot_token: currentDraft.botToken.trim() || undefined,
          chat_id: currentDraft.chatId.trim(),
          enabled: currentDraft.enabled,
        });
        setConfig(saved);
        updateDraft({ botToken: "" });
        onStatusChangeRef.current?.(saved.configured);
      }
      const res = await api.testTelegramAlert(activeCat);
      if (res.ok) {
        setNotice({
          kind: "ok",
          text:
            res.mode === "live"
              ? `✓ Đã gửi tin nhắn test thành công tới ${currentTab.shortLabel} (Message ID: ${res.external_ref})!`
              : `Đang chạy Demo/Mock — hãy nhập Bot Token & Chat ID cho ${currentTab.shortLabel} để gửi thật.`,
        });
      } else {
        setNotice({ kind: "err", text: res.message || "Gửi thử Telegram thất bại." });
      }
    } catch (err) {
      setNotice({ kind: "err", text: err instanceof Error ? err.message : "Lỗi gửi thử Telegram" });
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="w-full max-w-xl rounded-2xl border border-white/[0.10] bg-[#121216] p-6 shadow-2xl">
        {/* Header */}
        <div className="mb-4 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg border border-white/[0.12] bg-[#1C1C22] text-[#F4F4F5]">
              <Send className="h-4 w-4" />
            </span>
            <div>
              <h3 className="text-sm font-semibold text-white">Cấu hình 3 Bot Telegram Cảnh báo</h3>
              <p className="font-mono text-[10px] text-[#71717A]">
                Đã kết nối:{" "}
                <span className={(config?.configured_count || 0) > 0 ? "text-emerald-400" : "text-amber-300"}>
                  {config?.configured_count ?? 0} / {config?.total_channels ?? 3} Bot LIVE
                </span>
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="rounded-lg p-1.5 text-[#A1A1AA] transition hover:bg-white/10 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* 3 Bot Channel Tabs */}
        <div className="mb-4 grid grid-cols-3 gap-1.5 rounded-xl border border-white/[0.08] bg-[#0D0D10] p-1">
          {CHANNEL_TABS.map((tab) => {
            const Icon = tab.icon;
            const isSel = activeCat === tab.key;
            const chConf = config?.channels?.[tab.key]?.configured;
            return (
              <button
                key={tab.key}
                type="button"
                onClick={() => {
                  setActiveCat(tab.key);
                  setNotice(null);
                  setDetectedChats([]);
                }}
                className={`flex items-center justify-center gap-1.5 rounded-lg px-2 py-2 text-[11px] font-semibold transition ${
                  isSel
                    ? "bg-[#F4F4F5] text-[#09090B]"
                    : "text-[#A1A1AA] hover:bg-white/[0.04] hover:text-white"
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 shrink-0 rounded-full ${
                    chConf ? "bg-emerald-500" : isSel ? "bg-amber-600" : "bg-amber-400/70"
                  }`}
                />
                <Icon className="h-3.5 w-3.5 shrink-0" />
                <span className="truncate">{tab.shortLabel}</span>
              </button>
            );
          })}
        </div>

        {/* Selected Bot Card Description + Enable Toggle */}
        <div className="mb-4 flex items-start justify-between gap-3 rounded-xl border border-white/[0.08] bg-[#0D0D10] p-3">
          <div>
            <div className="text-xs font-semibold text-white">{currentTab.title}</div>
            <div className="mt-0.5 text-[11px] leading-relaxed text-[#A1A1AA]">{currentTab.desc}</div>
          </div>
          <button
            type="button"
            onClick={() => updateDraft({ enabled: !currentDraft.enabled })}
            className={`shrink-0 rounded-md px-2.5 py-1 font-mono text-[10px] font-semibold transition ${
              currentDraft.enabled
                ? "bg-emerald-500/15 text-emerald-300"
                : "bg-white/[0.06] text-[#71717A]"
            }`}
          >
            {currentDraft.enabled ? "ĐANG BẬT" : "ĐÃ TẮT"}
          </button>
        </div>

        {/* Form inputs for Selected Bot */}
        <div className="space-y-3">
          <div>
            <label className="mb-1 flex items-center justify-between text-[11px] font-medium text-[#A1A1AA]">
              <span>Bot Token (@BotFather) cho {currentTab.shortLabel}</span>
              {currentChannel?.has_bot_token && (
                <span className="font-mono text-[10px] text-emerald-400">
                  Đã lưu: {currentChannel.bot_token_masked}
                </span>
              )}
            </label>
            <div className="relative">
              <input
                type={showToken ? "text" : "password"}
                value={currentDraft.botToken}
                onChange={(e) => updateDraft({ botToken: e.target.value })}
                autoComplete="off"
                spellCheck={false}
                placeholder={
                  currentChannel?.has_bot_token
                    ? "Để trống để giữ Token đã lưu, hoặc dán Token mới cho Bot này..."
                    : "VD: 7123456789:AAHxxxxxxxxxxxxxxx"
                }
                className="w-full rounded-lg border border-white/[0.12] bg-[#0D0D10] py-2 pl-3 pr-9 font-mono text-xs text-white placeholder-[#71717A] outline-none focus:border-white/40"
              />
              <button
                type="button"
                onClick={() => setShowToken((v) => !v)}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[#71717A] hover:text-white"
                title={showToken ? "Ẩn Token" : "Hiện Token"}
              >
                {showToken ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
              </button>
            </div>
          </div>

          <div>
            <label className="mb-1 block text-[11px] font-medium text-[#A1A1AA]">
              Chat ID tài khoản / nhóm Telegram nhận cảnh báo {currentTab.shortLabel}
            </label>
            <div className="flex gap-2">
              <input
                type="text"
                value={currentDraft.chatId}
                onChange={(e) => updateDraft({ chatId: e.target.value })}
                placeholder="VD: 123456789 hoặc -1001234567890"
                className="flex-1 rounded-lg border border-white/[0.12] bg-[#0D0D10] px-3 py-2 font-mono text-xs text-white placeholder-[#71717A] outline-none focus:border-white/40"
              />
              <button
                type="button"
                onClick={handleDetectChatId}
                disabled={busy !== null}
                className="flex shrink-0 items-center gap-1.5 rounded-lg border border-white/[0.12] bg-[#1C1C22] px-3 py-2 text-[11px] font-semibold text-[#F4F4F5] transition hover:bg-[#26262E] disabled:opacity-50"
              >
                {busy === "detect" ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Radar className="h-3.5 w-3.5" />
                )}
                Tự lấy Chat ID
              </button>
            </div>
            {detectedChats.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {detectedChats.map((c) => (
                  <button
                    key={c.chat_id}
                    type="button"
                    onClick={() => updateDraft({ chatId: c.chat_id })}
                    className={`rounded-md border px-2 py-1 font-mono text-[10px] transition ${
                      currentDraft.chatId === c.chat_id
                        ? "border-white/40 bg-white/15 text-white"
                        : "border-white/[0.10] bg-[#18181E] text-[#A1A1AA] hover:text-white"
                    }`}
                  >
                    {c.label} ({c.chat_id})
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* Action buttons */}
          <div className="grid grid-cols-2 gap-2.5 pt-1">
            <button
              type="button"
              onClick={handleSave}
              disabled={busy !== null}
              className="flex items-center justify-center gap-1.5 rounded-lg border border-white/[0.15] bg-[#1C1C22] py-2.5 text-xs font-semibold text-[#F4F4F5] transition hover:bg-[#26262E] disabled:opacity-50"
            >
              {busy === "save" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
              Lưu {currentTab.shortLabel}
            </button>
            <button
              type="button"
              onClick={handleTest}
              disabled={busy !== null}
              className="flex items-center justify-center gap-1.5 rounded-lg bg-[#F4F4F5] py-2.5 text-xs font-semibold text-[#09090B] transition hover:bg-white disabled:opacity-50"
            >
              {busy === "test" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
              Gửi thử {currentTab.shortLabel}
            </button>
          </div>

          {notice && (
            <div
              className={`flex items-start gap-2 rounded-lg border px-3 py-2 text-xs ${
                notice.kind === "ok"
                  ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                  : "border-red-500/35 bg-red-500/10 text-red-300"
              }`}
            >
              {notice.kind === "ok" && <Check className="mt-0.5 h-3.5 w-3.5 shrink-0" />}
              <span>{notice.text}</span>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
