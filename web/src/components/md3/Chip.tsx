import type { ReactNode } from "react";
import { Icon } from "./Icon";

export interface ChipProps {
  label: string;
  selected?: boolean;
  icon?: ReactNode;
  onClick?: () => void;
  className?: string;
}

export function Chip({ label, selected, icon, onClick, className = "" }: ChipProps) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`inline-flex items-center gap-1.5 h-8 px-3 rounded-[8px] text-xs font-medium transition-colors cursor-pointer select-none ${
        selected
          ? "bg-[var(--md-sys-color-secondary-container)] text-[var(--md-sys-color-on-secondary-container)]"
          : "border border-[var(--md-sys-color-outline-variant)] text-[var(--md-sys-color-on-surface-variant)] hover:bg-[color-mix(in_srgb,var(--md-sys-color-on-surface)_6%,transparent)]"
      } ${className}`}
    >
      {selected ? <Icon name="check" size={14} /> : icon}
      <span>{label}</span>
    </button>
  );
}

export interface SegmentedOption<T extends string> { value: T; label: string; }
export interface SegmentedButtonGroupProps<T extends string> {
  value: T;
  options: Array<SegmentedOption<T>>;
  onChange: (value: T) => void;
}

export function SegmentedButtonGroup<T extends string>({ value, options, onChange }: SegmentedButtonGroupProps<T>) {
  return (
    <div className="inline-flex rounded-full border border-[var(--md-sys-color-outline)] overflow-hidden shrink-0" role="radiogroup">
      {options.map((opt, idx) => {
        const active = opt.value === value;
        return (
          <button
            key={opt.value}
            type="button"
            role="radio"
            aria-checked={active}
            onClick={() => onChange(opt.value)}
            className={`inline-flex items-center gap-1.5 h-9 px-3.5 text-sm font-medium transition-colors cursor-pointer select-none ${idx > 0 ? "border-l border-[var(--md-sys-color-outline)]" : ""} ${active ? "bg-[var(--md-sys-color-secondary-container)] text-[var(--md-sys-color-on-secondary-container)]" : "text-[var(--md-sys-color-on-surface)] hover:bg-[color-mix(in_srgb,var(--md-sys-color-on-surface)_6%,transparent)]"}`}
          >
            {active && <Icon name="check" size={16} />}
            <span>{opt.label}</span>
          </button>
        );
      })}
    </div>
  );
}
