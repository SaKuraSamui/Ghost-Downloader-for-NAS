import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Icon } from "./Icon";

export interface SelectOption {
  value: string;
  label: string;
}

export interface SelectProps {
  value: string;
  options: SelectOption[];
  onChange: (value: string) => void;
  disabled?: boolean;
  size?: "sm" | "md";
  placeholder?: string;
  className?: string;
}

export function Select({
  value,
  options,
  onChange,
  disabled,
  size = "sm",
  placeholder = "请选择",
  className = "",
}: SelectProps) {
  const [open, setOpen] = useState(false);
  const [activeIdx, setActiveIdx] = useState(-1);
  const [pos, setPos] = useState<{ top: number; left: number; minWidth: number; flipUp: boolean } | null>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  const selected = options.find((o) => o.value === value);

  const updatePos = () => {
    const el = triggerRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const estHeight = Math.min(288, options.length * 40 + 16);
    const spaceBelow = window.innerHeight - rect.bottom - 8;
    const spaceAbove = rect.top - 8;
    const flipUp = spaceBelow < estHeight && spaceAbove > spaceBelow;
    const minWidth = Math.max(rect.width, 168);
    const left = Math.max(8, Math.min(rect.left, window.innerWidth - minWidth - 8));
    const top = flipUp ? Math.max(8, rect.top - 6) : Math.min(window.innerHeight - 8, rect.bottom + 6);
    setPos({ top, left, minWidth, flipUp });
  };

  useLayoutEffect(() => {
    if (!open) return;
    updatePos();
    const idx = options.findIndex((o) => o.value === value);
    setActiveIdx(idx >= 0 ? idx : 0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, options.length]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: PointerEvent) => {
      const target = e.target as Node;
      if (triggerRef.current?.contains(target) || menuRef.current?.contains(target)) return;
      setOpen(false);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setOpen(false);
        triggerRef.current?.focus();
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        setActiveIdx((i) => (i + 1) % Math.max(1, options.length));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setActiveIdx((i) => (i - 1 + options.length) % Math.max(1, options.length));
      } else if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        const opt = options[activeIdx];
        if (opt) {
          onChange(opt.value);
          setOpen(false);
          triggerRef.current?.focus();
        }
      }
    };
    const onReposition = () => updatePos();
    document.addEventListener("pointerdown", onPointerDown, true);
    document.addEventListener("keydown", onKeyDown);
    window.addEventListener("resize", onReposition);
    window.addEventListener("scroll", onReposition, true);
    return () => {
      document.removeEventListener("pointerdown", onPointerDown, true);
      document.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("resize", onReposition);
      window.removeEventListener("scroll", onReposition, true);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, activeIdx, options]);

  const heightCls = size === "md" ? "h-11 px-3.5 w-full" : "h-9 px-3 min-w-[136px]";

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        role="combobox"
        aria-expanded={open}
        aria-haspopup="listbox"
        disabled={disabled}
        onClick={() => !disabled && setOpen((v) => !v)}
        className={`inline-flex items-center justify-between gap-2 rounded-xl border text-sm text-left transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed bg-[var(--md-sys-color-surface)] text-[var(--md-sys-color-on-surface)] ${heightCls} ${
          open
            ? "border-[var(--md-sys-color-primary)] ring-1 ring-[var(--md-sys-color-primary)]"
            : "border-[var(--md-sys-color-outline)]/75 hover:bg-[var(--md-sys-color-surface-container)] hover:border-[var(--md-sys-color-outline)]"
        } ${className}`}
      >
        <span className="truncate">{selected?.label ?? placeholder}</span>
        <Icon
          name="chevron_down"
          size={18}
          className={`text-[var(--md-sys-color-on-surface-variant)] transition-transform duration-150 ${open ? "rotate-180 text-[var(--md-sys-color-primary)]" : ""}`}
        />
      </button>

      {open && pos && createPortal(
        <div
          ref={menuRef}
          role="listbox"
          onPointerDown={(e) => e.stopPropagation()}
          style={{
            top: pos.top,
            left: pos.left,
            minWidth: pos.minWidth,
            maxWidth: "min(360px, calc(100vw - 16px))",
            transform: pos.flipUp ? "translateY(-100%)" : undefined,
          }}
          className="fixed z-[100] rounded-2xl bg-[var(--md-sys-color-surface-container-high)] border border-[var(--md-sys-color-outline-variant)]/50 shadow-xl p-1.5 max-h-72 overflow-y-auto"
        >
          {options.map((opt, idx) => {
            const isSelected = opt.value === value;
            const isActive = idx === activeIdx;
            return (
              <button
                key={opt.value}
                type="button"
                role="option"
                aria-selected={isSelected}
                onMouseEnter={() => setActiveIdx(idx)}
                onClick={() => {
                  onChange(opt.value);
                  setOpen(false);
                  triggerRef.current?.focus();
                }}
                className={`w-full flex items-center justify-between gap-3 px-3 py-2 rounded-xl text-sm text-left transition-colors cursor-pointer ${
                  isSelected
                    ? "bg-[var(--md-sys-color-secondary-container)] text-[var(--md-sys-color-on-secondary-container)] font-medium"
                    : isActive
                      ? "bg-[var(--md-sys-color-surface-container-highest)] text-[var(--md-sys-color-on-surface)]"
                      : "text-[var(--md-sys-color-on-surface)] hover:bg-[var(--md-sys-color-surface-container-highest)]"
                }`}
              >
                <span className="truncate">{opt.label}</span>
                {isSelected && <Icon name="check" size={16} className="shrink-0" />}
              </button>
            );
          })}
        </div>,
        document.body
      )}
    </>
  );
}
