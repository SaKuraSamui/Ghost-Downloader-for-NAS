/// <reference types="vite/client" />
import { useMemo, useState, type ReactNode } from "react";

type PreviewMode = "desktop" | "mobile";
type DevicePreset = "390x844" | "430x932";
type PreviewTheme = "auto" | "light" | "dark";

const DEVICES: Record<DevicePreset, { w: number; h: number; label: string }> = {
  "390x844": { w: 390, h: 844, label: "390×844" },
  "430x932": { w: 430, h: 932, label: "430×932" },
};

function isPreviewEnabled(): boolean {
  try {
    const p = new URLSearchParams(window.location.search);
    if (p.get("embed") === "1") return false;
    return import.meta.env.DEV || p.get("preview") === "1";
  } catch { return false; }
}

function PillGroup<T extends string>({ value, options, onChange }: { value: T; options: Array<[T, string]>; onChange: (v: T) => void }) {
  return (
    <div className="inline-flex items-center gap-0.5 rounded-full bg-[var(--md-sys-color-surface-container-high)] p-0.5 text-xs">
      {options.map(([v, label]) => (
        <button key={v} type="button" onClick={() => onChange(v)} className={`px-2.5 py-1 rounded-full cursor-pointer transition-colors ${value === v ? "bg-[var(--md-sys-color-secondary-container)] text-[var(--md-sys-color-on-secondary-container)] font-medium" : "text-[var(--md-sys-color-on-surface-variant)] hover:text-[var(--md-sys-color-on-surface)]"}`}>
          {label}
        </button>
      ))}
    </div>
  );
}

export function ViewportPreviewShell({ children }: { children: ReactNode }) {
  const enabled = useMemo(isPreviewEnabled, []);
  const [mode, setMode] = useState<PreviewMode>("desktop");
  const [preset, setPreset] = useState<DevicePreset>("390x844");
  const [theme, setTheme] = useState<PreviewTheme>("auto");

  const iframeSrc = useMemo(() => {
    if (!enabled) return "";
    const u = new URL(window.location.href);
    u.searchParams.set("embed", "1");
    if (theme === "auto") u.searchParams.delete("theme");
    else u.searchParams.set("theme", theme);
    return u.toString();
  }, [enabled, theme]);

  if (!enabled) return <>{children}</>;
  const { w, h } = DEVICES[preset];

  return (
    <div className="flex flex-col h-dvh w-full overflow-hidden bg-[var(--md-sys-color-surface)] text-[var(--md-sys-color-on-surface)]">
      <div className="flex flex-wrap items-center justify-center gap-3 px-4 min-h-[42px] py-1.5 border-b border-[var(--md-sys-color-outline-variant)]/40 bg-[var(--md-sys-color-surface-container-low)] shrink-0">
        <PillGroup value={mode} options={[["desktop", "网页"], ["mobile", "移动"]]} onChange={setMode} />
        {mode === "mobile" && (
          <>
            <PillGroup value={preset} options={[["390x844", "390×844"], ["430x932", "430×932"]]} onChange={setPreset} />
            <PillGroup value={theme} options={[["auto", "跟随"], ["light", "浅色"], ["dark", "深色"]]} onChange={setTheme} />
          </>
        )}
      </div>

      {mode === "mobile" ? (
        <div className="flex-1 min-h-0 flex items-center justify-center p-4 bg-[var(--md-sys-color-surface-container)] overflow-auto">
          <div className="relative flex flex-col rounded-[42px] border-[10px] border-[#1f2229] bg-[#1f2229] shadow-[var(--md-sys-elevation-3)] overflow-hidden shrink-0" style={{ width: w + 20, height: `min(${h + 20}px, calc(100dvh - 82px))` }}>
            <div className="absolute top-1.5 left-1/2 -translate-x-1/2 z-10 w-24 h-1 rounded-full bg-white/25 pointer-events-none" />
            <iframe key={iframeSrc} src={iframeSrc} title="Mobile Preview" className="w-full h-full border-0 rounded-[32px] bg-[var(--md-sys-color-surface)]" />
          </div>
        </div>
      ) : (
        <div className="flex-1 min-h-0 overflow-hidden">{children}</div>
      )}
    </div>
  );
}
