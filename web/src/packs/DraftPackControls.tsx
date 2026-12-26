import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { bridge } from "../bridge/client";
import { Button } from "../components/md3/Button";
import { Dialog } from "../components/md3/Dialog";
import { Icon, type IconName } from "../components/md3/Icon";
import {
  findPreviewFrame,
  formatOptionLabel,
  formatTimeCode,
  parseTimeCode,
  resolveMediaUrl,
  splitCsv,
  type DraftControl,
  type DraftPreview,
} from "./draftHelpers";

export interface DraftControlsBarProps {
  controls: DraftControl[];
  disabled?: boolean;
  onSelect: (controlId: string, value: string) => Promise<void> | void;
}

const controlValues = (c: DraftControl): string[] =>
  Array.isArray(c.values) ? c.values : c.value ? splitCsv(c.value) : [];

function controlChipLabel(c: DraftControl): string {
  if (c.isToggle) return c.title || c.id;
  const keys = controlValues(c);
  const opts = c.options ?? [];
  const first = keys[0];
  const matched = first ? opts.find((o) => o.key === first) : undefined;
  const val = !first ? (c.isMultiple ? "未选" : "关闭") : keys.length > 1 ? `${matched ? formatOptionLabel(matched) : first} +${keys.length - 1}` : matched ? formatOptionLabel(matched) : first;
  return c.title ? `${c.title}: ${val}` : val;
}

const controlIcon = (id: string): IconName =>
  id === "video" ? "video" : id === "audio" || id === "language" ? "audio" : id === "cover" ? "image" : id === "subtitles" || id === "danmaku" ? "checklist" : "tune";

const OPTION_ROW = "w-full flex items-center justify-between gap-3 min-h-[46px] px-3.5 py-2.5 rounded-[14px] text-left text-sm transition-colors cursor-pointer";
const OPTION_ACTIVE = "bg-[var(--md-sys-color-secondary-container)] text-[var(--md-sys-color-on-secondary-container)] font-medium";
const OPTION_IDLE = "hover:bg-[color-mix(in_srgb,var(--md-sys-color-on-surface)_6%,transparent)]";

export function DraftControlsBar({ controls, disabled = false, onSelect }: DraftControlsBarProps) {
  const [activeId, setActiveId] = useState<string | null>(null);
  const [multiDraft, setMultiDraft] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);
  const active = controls.find((c) => c.id === activeId) ?? null;
  const activeOpts = active?.options ?? [];

  const commit = async (id: string, value: string) => {
    if (saving) return;
    setSaving(true);
    try { await onSelect(id, value); setActiveId(null); } finally { setSaving(false); }
  };

  if (!controls.length) return null;
  return (
    <>
      <div className="flex flex-wrap items-center gap-1.5">
        {controls.map((c) => {
          const isOn = c.isMultiple ? controlValues(c).length > 0 : Boolean(c.value?.trim());
          const label = controlChipLabel(c);
          return (
            <button
              key={c.id}
              type="button"
              title={label}
              disabled={disabled || saving || (c.isToggle && isOn && !c.isOptional)}
              onClick={() => {
                if (c.isToggle) { void commit(c.id, isOn ? "" : "1"); return; }
                if (c.isMultiple) setMultiDraft(controlValues(c));
                setActiveId(c.id);
              }}
              className={`inline-flex items-center gap-1 h-8 max-w-full px-2.5 rounded-[9px] text-xs font-medium transition-colors cursor-pointer select-none disabled:opacity-45 disabled:cursor-not-allowed ${
                isOn ? `${OPTION_ACTIVE} hover:brightness-95` : `border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-low)] text-[var(--md-sys-color-on-surface-variant)] ${OPTION_IDLE}`
              }`}
            >
              <Icon name={c.isToggle && isOn ? "check" : controlIcon(c.id)} size={14} />
              <span className="truncate max-w-[195px]">{label}</span>
              {!c.isToggle && <Icon name="chevron_down" size={14} className="opacity-75" />}
            </button>
          );
        })}
      </div>

      <Dialog
        open={Boolean(active)}
        onOpenChange={(open) => !open && !saving && setActiveId(null)}
        title={active ? `选择${active.title}` : ""}
        maxWidthClass="max-w-[440px]"
        mobileBottomSheet
        footer={
          active?.isMultiple ? (
            <>
              <Button variant="text" onClick={() => setActiveId(null)} disabled={saving}>取消</Button>
              <Button
                variant="filled"
                disabled={saving || (!active.isOptional && !multiDraft.length)}
                onClick={() => commit(active.id, JSON.stringify(activeOpts.filter((o) => multiDraft.includes(o.key)).map((o) => o.key)))}
              >
                应用 ({multiDraft.length})
              </Button>
            </>
          ) : undefined
        }
      >
        {active && (
          <div className="space-y-1 pb-2">
            {!active.isMultiple && active.isOptional && (
              <button type="button" disabled={saving} onClick={() => commit(active.id, "")} className={`${OPTION_ROW} ${!active.value ? OPTION_ACTIVE : OPTION_IDLE}`}>
                <span>不下载此轨道（关闭）</span>
                {!active.value && <Icon name="check" size={18} />}
              </button>
            )}
            {!activeOpts.length ? (
              <div className="text-xs text-[var(--md-sys-color-on-surface-variant)] py-4 text-center">{active.isMultiple ? "暂无可选项" : "暂无可选流，请先探测完整媒体格式"}</div>
            ) : active.isMultiple ? (
              activeOpts.map((opt) => {
                const checked = multiDraft.includes(opt.key);
                return (
                  <label key={opt.key} className={`w-full flex items-center gap-3 min-h-[46px] px-3.5 py-2.5 rounded-[14px] text-sm transition-colors cursor-pointer select-none ${checked ? "bg-[var(--md-sys-color-secondary-container)]/60 font-medium" : OPTION_IDLE}`}>
                    <input type="checkbox" checked={checked} disabled={saving} onChange={(e) => setMultiDraft((p) => (e.target.checked ? [...new Set([...p, opt.key])] : p.filter((k) => k !== opt.key)))} className="w-4 h-4 accent-[var(--md-sys-color-primary)] rounded cursor-pointer" />
                    <span className="truncate flex-1">{formatOptionLabel(opt)}</span>
                  </label>
                );
              })
            ) : (
              activeOpts.map((opt) => (
                <button key={opt.key} type="button" disabled={saving} onClick={() => commit(active.id, opt.key)} className={`${OPTION_ROW} ${opt.key === active.value ? OPTION_ACTIVE : OPTION_IDLE}`}>
                  <span className="truncate">{formatOptionLabel(opt)}</span>
                  {opt.key === active.value && <Icon name="check" size={18} />}
                </button>
              ))
            )}
          </div>
        )}
      </Dialog>
    </>
  );
}

export function DraftCoverThumbnail({ coverUrl, fallbackIcon, isError = false, alt }: { coverUrl?: string; fallbackIcon: IconName; isError?: boolean; alt: string }) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  const resolved = coverUrl ? resolveMediaUrl(coverUrl) : "";
  if (!resolved || failedUrl === resolved || isError) {
    return (
      <div className={`w-9 h-9 rounded-[10px] flex items-center justify-center shrink-0 ${isError ? "bg-[var(--md-sys-color-error-container)]/50 text-[var(--md-sys-color-error)]" : "bg-[var(--md-sys-color-surface-container-low)] text-[var(--md-sys-color-on-surface-variant)]"}`}>
        <Icon name={fallbackIcon} size={20} />
      </div>
    );
  }
  return (
    <div className="w-[84px] h-[48px] sm:w-[96px] sm:h-[54px] rounded-[10px] overflow-hidden bg-[var(--md-sys-color-surface-container-highest)] shrink-0 border border-[var(--md-sys-color-outline-variant)]/40">
      <img src={resolved} alt={alt} loading="lazy" decoding="async" onError={() => setFailedUrl(resolved)} className="w-full h-full object-cover block" />
    </div>
  );
}

interface ScrubState { visible: boolean; seconds: number; label: string; anchorX: number; anchorY: number }

function ScrubPreviewPopover({ state, preview, loadedImg, loading, error, onRetry }: {
  state: ScrubState; preview: DraftPreview | null; loadedImg: { sheetIdx: number; img: HTMLImageElement } | null; loading: boolean; error: string | null; onRetry: () => void;
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const target = useMemo(() => findPreviewFrame(preview, state.seconds), [preview, state.seconds]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !preview || !target || !loadedImg || loadedImg.sheetIdx !== target.sheetIdx) return;
    const sheet = preview.sheets[target.sheetIdx];
    const cw = Math.floor(loadedImg.img.naturalWidth / sheet.columns);
    const ch = Math.floor(loadedImg.img.naturalHeight / sheet.rows);
    if (cw <= 0 || ch <= 0) return;
    if (canvas.width !== cw || canvas.height !== ch) { canvas.width = cw; canvas.height = ch; }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, cw, ch);
    ctx.drawImage(loadedImg.img, (target.frameIdx % sheet.columns) * cw, Math.floor(target.frameIdx / sheet.columns) * ch, cw, ch, 0, 0, cw, ch);
  }, [preview, target, loadedImg]);

  if (typeof document === "undefined") return null;
  const vw = typeof window !== "undefined" ? window.innerWidth : 1024;
  const cardW = vw < 640 ? 168 : 204;
  const half = cardW / 2;
  const cx = Math.max(half + 12, Math.min(vw - half - 12, state.anchorX));
  const arrowDx = Math.max(-(half - 18), Math.min(half - 18, state.anchorX - cx));

  return createPortal(
    <div
      style={{ position: "fixed", left: `${cx}px`, top: `${Math.max(124, state.anchorY - 12)}px`, width: `${cardW}px`, transform: state.visible ? "translate(-50%, -100%)" : "translate(-50%, calc(-100% + 6px))" }}
      className={`z-[70] transition-[opacity,transform] duration-150 ease-out ${state.visible ? "opacity-100" : "opacity-0 pointer-events-none"} ${!state.visible || !error ? "pointer-events-none" : "pointer-events-auto"}`}
    >
      <div className="relative rounded-2xl p-1.5 bg-[var(--md-sys-color-surface-container-high)] border border-[var(--md-sys-color-outline-variant)]/60 shadow-[var(--md-sys-elevation-3)]">
        <div className="relative w-full aspect-video rounded-[12px] overflow-hidden bg-black/90 flex items-center justify-center">
          <canvas ref={canvasRef} className={`max-w-full max-h-full w-auto h-auto object-contain ${loadedImg && !error ? "opacity-100" : "opacity-0"}`} />
          {loading && <div className="absolute inset-0 flex items-center justify-center bg-black/50"><span className="w-4 h-4 rounded-full border-2 border-white/85 border-t-transparent animate-spin" /></div>}
          {!loading && error && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-1 px-2 text-center bg-black/75">
              <span className="text-[11px] text-white/85 leading-tight">{error}</span>
              <button type="button" onClick={onRetry} className="text-[11px] font-medium text-[var(--md-sys-color-primary-container)] hover:underline cursor-pointer">点击重试</button>
            </div>
          )}
          <span className="absolute bottom-1 left-1.5 px-1.5 py-0.5 rounded-md bg-black/65 text-white/90 text-[10px] font-medium">{state.label}</span>
          <span className="absolute bottom-1 right-1.5 px-1.5 py-0.5 rounded-md bg-black/75 text-white text-[10px] font-medium tabular-nums">{formatTimeCode(state.seconds)}</span>
        </div>
        <div style={{ left: `calc(50% + ${arrowDx}px)` }} className="absolute -bottom-[5px] -translate-x-1/2 w-2.5 h-2.5 rotate-45 bg-[var(--md-sys-color-surface-container-high)] border-r border-b border-[var(--md-sys-color-outline-variant)]/60" />
      </div>
    </div>,
    document.body
  );
}

function DraftTrimEditor({ url, duration, startTime, endTime, hasPreview = false, onChange }: {
  url: string; duration: number; startTime: number; endTime: number; hasPreview?: boolean; onChange: (start: number, end: number) => Promise<void> | void;
}) {
  const propStart = startTime || 0;
  const propEnd = endTime > 0 ? Math.min(endTime, duration) : duration;
  const [dragRange, setDragRange] = useState<[number, number] | null>(null);
  const [expanded, setExpanded] = useState(propStart > 0 || propEnd < duration);
  const [activeThumb, setActiveThumb] = useState<"start" | "end" | null>(null);
  const [popover, setPopover] = useState<ScrubState>({ visible: false, seconds: 0, label: "预览", anchorX: 0, anchorY: 0 });
  const [preview, setPreview] = useState<DraftPreview | null>(null);
  const [status, setStatus] = useState<{ loading: boolean; error: string | null }>({ loading: false, error: null });
  const [retryKey, setRetryKey] = useState(0);
  const [loadedImg, setLoadedImg] = useState<{ sheetIdx: number; img: HTMLImageElement } | null>(null);

  const trackRef = useRef<HTMLDivElement | null>(null);
  const cacheRef = useRef<Map<string, HTMLImageElement>>(new Map());
  const start = dragRange ? dragRange[0] : propStart;
  const end = dragRange ? dragRange[1] : propEnd;
  const rangeRef = useRef<[number, number]>([start, end]);
  rangeRef.current = [start, end];

  useEffect(() => {
    if (!expanded || !hasPreview) return;
    let dead = false;
    setStatus({ loading: true, error: null });
    bridge.query<DraftPreview>("draftPreview", url)
      .then((res) => { if (!dead) { if (res?.sheets?.length) { setPreview(res); setStatus({ loading: false, error: null }); } else setStatus({ loading: false, error: "暂无可用预览帧" }); } })
      .catch((e) => !dead && setStatus({ loading: false, error: e instanceof Error ? e.message : "预览加载失败" }));
    return () => { dead = true; };
  }, [url, expanded, hasPreview, retryKey]);

  const targetSheetIdx = useMemo(() => findPreviewFrame(preview, popover.seconds)?.sheetIdx ?? -1, [preview, popover.seconds]);

  useEffect(() => {
    if (!expanded || !hasPreview || !preview || targetSheetIdx < 0) return;
    const sheetUrl = preview.sheets[targetSheetIdx]?.url;
    if (!sheetUrl) return;
    const resolved = resolveMediaUrl(sheetUrl);
    const cached = cacheRef.current.get(resolved);
    if (cached) { setLoadedImg({ sheetIdx: targetSheetIdx, img: cached }); setStatus((s) => (s.error ? { loading: false, error: null } : s)); return; }
    let dead = false;
    setStatus({ loading: true, error: null });
    const img = new Image();
    img.decoding = "async";
    img.onload = () => {
      if (dead) return;
      if (cacheRef.current.size >= 4) { const k = cacheRef.current.keys().next().value; if (k !== undefined) cacheRef.current.delete(k); }
      cacheRef.current.set(resolved, img);
      setLoadedImg({ sheetIdx: targetSheetIdx, img });
      setStatus({ loading: false, error: null });
    };
    img.onerror = () => !dead && setStatus({ loading: false, error: "预览图加载失败" });
    img.src = resolved;
    return () => { dead = true; };
  }, [expanded, hasPreview, preview, targetSheetIdx, retryKey]);

  const commit = (s: number, e: number) => {
    const cs = Math.max(0, Math.min(s, duration - 1));
    const ce = Math.max(cs + 1, Math.min(e, duration));
    onChange(cs === 0 && ce === duration ? 0 : cs, cs === 0 && ce === duration ? 0 : ce);
  };

  const posFromClientX = (clientX: number) => {
    const rect = trackRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0) return { sec: 0, anchorY: 0 };
    return { sec: Math.round(Math.max(0, Math.min(1, (clientX - rect.left) / rect.width)) * duration), anchorY: rect.top };
  };

  const showPop = (sec: number, label: string, anchorY?: number) => {
    const rect = trackRef.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0) return;
    setPopover({ visible: true, seconds: sec, label, anchorX: rect.left + (duration > 0 ? Math.max(0, Math.min(1, sec / duration)) : 0) * rect.width, anchorY: anchorY ?? rect.top });
  };

  const applyDrag = (thumb: "start" | "end", sec: number, anchorY: number) => {
    const [cs, ce] = rangeRef.current;
    if (thumb === "start") { const ns = Math.max(0, Math.min(sec, ce - 1)); setDragRange([ns, ce]); showPop(ns, "起点", anchorY); }
    else { const ne = Math.min(duration, Math.max(sec, cs + 1)); setDragRange([cs, ne]); showPop(ne, "终点", anchorY); }
  };

  const onDown = (e: React.PointerEvent<HTMLDivElement>, forced?: "start" | "end") => {
    e.preventDefault();
    e.stopPropagation();
    const { sec, anchorY } = posFromClientX(e.clientX);
    const [cs, ce] = rangeRef.current;
    const thumb = forced ?? (Math.abs(sec - cs) <= Math.abs(sec - ce) ? "start" : "end");
    setActiveThumb(thumb);
    trackRef.current?.setPointerCapture(e.pointerId);
    applyDrag(thumb, sec, anchorY);
  };

  const onUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!activeThumb) return;
    if (trackRef.current?.hasPointerCapture(e.pointerId)) trackRef.current.releasePointerCapture(e.pointerId);
    const [cs, ce] = rangeRef.current;
    setActiveThumb(null);
    setDragRange(null);
    setPopover((p) => ({ ...p, visible: false }));
    commit(cs, ce);
  };

  const startPct = duration > 0 ? (start / duration) * 100 : 0;
  const endPct = duration > 0 ? (end / duration) * 100 : 100;

  return (
    <div className="rounded-[12px] bg-[var(--md-sys-color-surface-container-low)] p-2.5 space-y-2.5 overflow-visible">
      <div className="flex items-center justify-between gap-2">
        <button type="button" onClick={() => setExpanded((v) => !v)} className="flex items-center gap-1.5 text-xs font-medium text-[var(--md-sys-color-on-surface-variant)] cursor-pointer">
          <Icon name={expanded ? "chevron_down" : "chevron_right"} size={16} className="text-[var(--md-sys-color-primary)]" />
          <span>片段裁剪</span>
          <span className="tabular-nums text-[var(--md-sys-color-primary)]">{formatTimeCode(start)} – {formatTimeCode(end)}</span>
          <span className="opacity-70 tabular-nums">/ {formatTimeCode(duration)}</span>
        </button>
        {(start > 0 || end < duration) && (
          <button type="button" onClick={() => { setDragRange(null); onChange(0, 0); }} className="text-[11px] font-medium text-[var(--md-sys-color-primary)] px-1.5 py-0.5 rounded hover:bg-[color-mix(in_srgb,var(--md-sys-color-primary)_10%,transparent)] cursor-pointer">重置</button>
        )}
      </div>

      {expanded && (
        <div className="space-y-2.5 pt-0.5 overflow-visible">
          <div className="px-2">
            <div
              ref={trackRef}
              onPointerDown={(e) => onDown(e)}
              onPointerMove={(e) => {
                const { sec, anchorY } = posFromClientX(e.clientX);
                if (activeThumb) applyDrag(activeThumb, sec, anchorY);
                else if (e.pointerType === "mouse" && hasPreview) showPop(sec, "预览", anchorY);
              }}
              onPointerUp={onUp}
              onPointerCancel={onUp}
              onPointerLeave={(e) => !activeThumb && e.pointerType === "mouse" && setPopover((p) => ({ ...p, visible: false }))}
              className="relative h-9 flex items-center touch-none select-none cursor-pointer"
              role="group"
              aria-label="视频裁剪时间轴"
            >
              <div className="w-full h-1.5 rounded-full bg-[var(--md-sys-color-surface-container-highest)]" />
              <div style={{ left: `${startPct}%`, width: `${Math.max(0, endPct - startPct)}%` }} className="absolute h-1.5 rounded-full bg-[var(--md-sys-color-primary)]" />
              {(["start", "end"] as const).map((kind) => (
                <div
                  key={kind}
                  role="slider"
                  aria-label={kind === "start" ? "起始时间" : "结束时间"}
                  aria-valuemin={kind === "start" ? 0 : Math.min(duration, start + 1)}
                  aria-valuemax={kind === "start" ? Math.max(0, end - 1) : duration}
                  aria-valuenow={kind === "start" ? start : end}
                  tabIndex={0}
                  onPointerDown={(e) => onDown(e, kind)}
                  style={{ left: `${kind === "start" ? startPct : endPct}%` }}
                  className={`absolute -translate-x-1/2 rounded-full bg-[var(--md-sys-color-primary)] border-2 border-[var(--md-sys-color-surface)] shadow-sm transition-transform ${activeThumb === kind ? "w-6 h-6 scale-105 ring-4 ring-[var(--md-sys-color-primary)]/25 z-20" : "w-5 h-5 hover:scale-110 z-10"}`}
                />
              ))}
            </div>
            <div className="flex items-center justify-between text-[10px] text-[var(--md-sys-color-on-surface-variant)]/80 tabular-nums -mt-1">
              <span>00:00</span>
              <span>{hasPreview ? "拖动滑块可实时预览画面" : `已选时长 ${formatTimeCode(Math.max(0, end - start))}`}</span>
              <span>{formatTimeCode(duration)}</span>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2.5">
            {([
              { label: "起始时间", val: start, apply: (p: number | null) => p !== null && p >= 0 && p < end && commit(p, end) },
              { label: "结束时间", val: end, apply: (p: number | null) => p !== null && p > start && p <= duration && commit(start, p) },
            ]).map((f) => (
              <div key={f.label} className="space-y-1">
                <label className="text-[11px] text-[var(--md-sys-color-on-surface-variant)] flex justify-between">
                  <span>{f.label}</span>
                  <span className="tabular-nums">{formatTimeCode(f.val)}</span>
                </label>
                <input
                  key={`${f.label}-${f.val}`}
                  type="text"
                  defaultValue={formatTimeCode(f.val)}
                  onBlur={(e) => { if (!f.apply(parseTimeCode(e.target.value))) e.target.value = formatTimeCode(f.val); }}
                  onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }}
                  className="w-full h-8 px-2.5 rounded-[8px] border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface)] text-xs tabular-nums focus:outline-none focus:border-[var(--md-sys-color-primary)]"
                />
              </div>
            ))}
          </div>

          {hasPreview && <ScrubPreviewPopover state={popover} preview={preview} loadedImg={loadedImg} loading={status.loading} error={status.error} onRetry={() => setRetryKey((k) => k + 1)} />}
        </div>
      )}
    </div>
  );
}

export function MediaDraftExtra({ packFields, url, send }: { packFields: Record<string, unknown>; url: string; send: (action: string, ...args: unknown[]) => Promise<void> }) {
  const canProbePlaylist = Boolean(packFields.canProbePlaylist);
  const duration = Number(packFields.duration || 0);
  const [probingPlaylist, setProbingPlaylist] = useState(false);
  if (!canProbePlaylist && duration <= 0) return null;

  return (
    <div className="space-y-2 pt-1.5">
      {canProbePlaylist && (
        <Button
          size="sm"
          variant="tonal"
          disabled={probingPlaylist}
          icon={<Icon name="checklist" size={15} />}
          onClick={async () => {
            setProbingPlaylist(true);
            try { await send("probe", "playlist"); } finally { setProbingPlaylist(false); }
          }}
        >
          {probingPlaylist ? "正在加载播放列表..." : "展开播放列表"}
        </Button>
      )}
      {duration > 0 && (
        <DraftTrimEditor
          url={url}
          duration={duration}
          startTime={Number(packFields.startTime || 0)}
          endTime={Number(packFields.endTime || 0)}
          hasPreview={Boolean(packFields.hasPreview)}
          onChange={(s, e) => send("setTrim", s, e)}
        />
      )}
    </div>
  );
}
