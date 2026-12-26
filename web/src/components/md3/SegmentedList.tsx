import { useEffect, useRef, useState, type ReactNode } from "react";
import { Switch } from "./Switch";
import { Slider } from "./Slider";
import { Icon } from "./Icon";

export interface SettingSectionProps { title?: string; description?: string; children: ReactNode }
interface RowMeta { title: string; subtitle?: string; leading?: ReactNode; activeAnchor?: string | null }

const INPUT_CLS = "h-9 px-3 rounded-[10px] border border-[var(--md-sys-color-outline)] bg-[var(--md-sys-color-surface)] text-sm focus:outline-none focus:border-[var(--md-sys-color-primary)]";

export function SettingSection({ title, description, children }: SettingSectionProps) {
  return (
    <section className="mb-5">
      {title && <h3 className="text-[13px] font-semibold tracking-wide text-[var(--md-sys-color-primary)] px-3 mb-2">{title}</h3>}
      {description && <p className="text-xs text-[var(--md-sys-color-on-surface-variant)] px-3 mb-2.5 leading-relaxed">{description}</p>}
      <div className="md3-segmented-group flex flex-col gap-[2px]">{children}</div>
    </section>
  );
}

function useAnchorHighlight(anchorKey?: string, activeAnchor?: string | null) {
  const ref = useRef<HTMLDivElement>(null);
  const matched = Boolean(anchorKey && activeAnchor && anchorKey === activeAnchor);
  useEffect(() => { if (matched) ref.current?.scrollIntoView({ behavior: "smooth", block: "center" }); }, [matched]);
  return { ref, matched };
}

function useSyncedDraft<T>(value: T) {
  const [draft, setDraft] = useState(value);
  useEffect(() => setDraft(value), [value]);
  return [draft, setDraft] as const;
}

export function SettingRowBase({ title, subtitle, leading, trailing, onClick, anchorKey, activeAnchor }: RowMeta & { trailing?: ReactNode; onClick?: () => void; anchorKey?: string }) {
  const { ref, matched } = useAnchorHighlight(anchorKey ?? title, activeAnchor);
  const Tag = onClick ? "button" : "div";
  return (
    <div ref={ref} className={matched ? "md3-anchor-highlight" : ""}>
      <Tag
        type={onClick ? "button" : undefined}
        onClick={onClick}
        className={`w-full flex items-center justify-between gap-3.5 px-4 py-3.5 min-h-[60px] text-left bg-[var(--md-sys-color-surface-container-low)] transition-colors ${
          onClick ? "cursor-pointer hover:bg-[var(--md-sys-color-surface-container)] active:bg-[var(--md-sys-color-surface-container-high)]" : ""
        }`}
      >
        <div className="flex items-center gap-3.5 min-w-0 flex-1">
          {leading && (
            <div className="w-10 h-10 rounded-[12px] bg-[var(--md-sys-color-surface-container)] text-[var(--md-sys-color-on-surface-variant)] flex items-center justify-center shrink-0">{leading}</div>
          )}
          <div className="min-w-0 flex-1">
            <div className="text-[15px] font-medium text-[var(--md-sys-color-on-surface)] leading-snug">{title}</div>
            {subtitle && <div className="text-xs text-[var(--md-sys-color-on-surface-variant)] mt-0.5 break-words leading-relaxed">{subtitle}</div>}
          </div>
        </div>
        {trailing && <div className="shrink-0">{trailing}</div>}
      </Tag>
    </div>
  );
}

export function SwitchSettingRow({ checked, onCheckedChange, disabled, ...meta }: RowMeta & { checked: boolean; onCheckedChange: (val: boolean) => void; disabled?: boolean }) {
  return (
    <SettingRowBase
      {...meta}
      onClick={disabled ? undefined : () => onCheckedChange(!checked)}
      trailing={<div onClick={(e) => e.stopPropagation()}><Switch checked={checked} onCheckedChange={onCheckedChange} disabled={disabled} ariaLabel={meta.title} /></div>}
    />
  );
}

export function NumberSettingRow({ value, min, max, unit, onCommit, ...meta }: RowMeta & { value: number; min?: number; max?: number; unit?: string; onCommit: (val: number) => void }) {
  const [draft, setDraft] = useSyncedDraft(String(value));
  const commit = () => {
    const parsed = Number(draft);
    if (!Number.isFinite(parsed)) return setDraft(String(value));
    const clamped = Math.round(Math.max(min ?? -Infinity, Math.min(max ?? Infinity, parsed)));
    setDraft(String(clamped));
    if (clamped !== value) onCommit(clamped);
  };
  return (
    <SettingRowBase
      {...meta}
      trailing={
        <div className="flex items-center gap-1.5">
          <input type="number" value={draft} min={min} max={max} onChange={(e) => setDraft(e.target.value)} onBlur={commit} onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()} className={`w-24 text-right ${INPUT_CLS}`} />
          {unit && <span className="text-xs text-[var(--md-sys-color-on-surface-variant)] min-w-[28px]">{unit}</span>}
        </div>
      }
    />
  );
}

export function TextSettingRow({ value, placeholder, isSecret, onCommit, trailingExtra, ...meta }: RowMeta & { value: string; placeholder?: string; isSecret?: boolean; onCommit: (val: string) => void; trailingExtra?: ReactNode }) {
  const [draft, setDraft] = useSyncedDraft(value);
  const commit = () => {
    const next = draft.trim();
    if (next !== value) onCommit(next);
  };
  return (
    <SettingRowBase
      {...meta}
      trailing={
        <div className="flex items-center gap-2">
          <input type={isSecret ? "password" : "text"} value={draft} placeholder={placeholder} onChange={(e) => setDraft(e.target.value)} onBlur={commit} onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()} className={`w-44 sm:w-56 ${INPUT_CLS}`} />
          {trailingExtra}
        </div>
      }
    />
  );
}

export function SelectSettingRow({ value, options, onChange, ...meta }: RowMeta & { value: string; options: Array<{ value: string; label: string }>; onChange: (val: string) => void }) {
  return (
    <SettingRowBase
      {...meta}
      trailing={
        <select value={value} onChange={(e) => onChange(e.target.value)} className={INPUT_CLS}>
          {options.map((opt) => <option key={opt.value} value={opt.value}>{opt.label}</option>)}
        </select>
      }
    />
  );
}

export function SliderSettingRow({ title, subtitle, value, min, max, valueText, onCommit, activeAnchor }: {
  title: string; subtitle?: string; value: number; min: number; max: number; valueText?: (v: number) => string; onCommit: (v: number) => void; activeAnchor?: string | null;
}) {
  const [dragging, setDragging] = useSyncedDraft(value);
  const { ref, matched } = useAnchorHighlight(title, activeAnchor);
  return (
    <div ref={ref} className={`px-4 py-3.5 bg-[var(--md-sys-color-surface-container-low)] ${matched ? "md3-anchor-highlight" : ""}`}>
      <div className="flex items-center justify-between gap-2 mb-1.5">
        <div>
          <div className="text-sm font-medium text-[var(--md-sys-color-on-surface)]">{title}</div>
          {subtitle && <div className="text-xs text-[var(--md-sys-color-on-surface-variant)]">{subtitle}</div>}
        </div>
        <span className="text-sm font-medium text-[var(--md-sys-color-primary)]">{valueText ? valueText(dragging) : dragging}</span>
      </div>
      <Slider value={dragging} min={min} max={max} onChange={setDragging} onCommit={onCommit} ariaLabel={title} />
    </div>
  );
}

export function RadioSettingRow({ title, subtitle, selected, onClick }: { title: string; subtitle?: string; selected: boolean; onClick: () => void }) {
  return (
    <SettingRowBase
      title={title}
      subtitle={subtitle}
      onClick={onClick}
      trailing={
        <div className={`w-5 h-5 rounded-full border-2 flex items-center justify-center transition-colors ${selected ? "border-[var(--md-sys-color-primary)]" : "border-[var(--md-sys-color-outline)]"}`}>
          {selected && <div className="w-2.5 h-2.5 rounded-full bg-[var(--md-sys-color-primary)]" />}
        </div>
      }
    />
  );
}

export function ActionSettingRow({ onClick, ...meta }: RowMeta & { onClick: () => void }) {
  return <SettingRowBase {...meta} onClick={onClick} trailing={<Icon name="chevron_right" size={20} className="text-[var(--md-sys-color-on-surface-variant)]" />} />;
}
