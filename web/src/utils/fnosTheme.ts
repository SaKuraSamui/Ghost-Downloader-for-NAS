import type { ThemeMode } from "../types/bridge";

export type ResolvedTheme = "light" | "dark";

function parseTheme(raw: unknown): ResolvedTheme | null {
  if (typeof raw === "boolean") return raw ? "dark" : "light";
  if (typeof raw !== "string") return null;
  const v = raw.trim().toLowerCase();
  if (v === "dark" || v === "night" || v === "black" || v === "1") return "dark";
  if (v === "light" || v === "day" || v === "white" || v === "0") return "light";
  return null;
}

function detectFromUrl(): ResolvedTheme | null {
  const p = new URLSearchParams(window.location.search);
  for (const k of ["theme", "mode", "colorScheme", "color_scheme", "dark"]) {
    const r = parseTheme(p.get(k));
    if (r) return r;
  }
  return null;
}

function detectFromEl(el: HTMLElement | null): ResolvedTheme | null {
  if (!el) return null;
  for (const a of ["data-theme", "theme", "data-color-scheme", "data-mode"]) {
    const r = parseTheme(el.getAttribute(a));
    if (r) return r;
  }
  if (typeof el.className === "string") {
    if (/\b(dark|theme-dark|fn-dark|is-dark|semi-always-dark)\b/i.test(el.className)) return "dark";
    if (/\b(light|theme-light|fn-light|is-light|semi-always-light)\b/i.test(el.className)) return "light";
  }
  const inline = parseTheme(el.style?.colorScheme);
  if (inline) return inline;
  try {
    const cs = el.ownerDocument?.defaultView?.getComputedStyle(el)?.colorScheme?.trim().toLowerCase();
    if (cs === "dark" || cs === "light") return cs;
  } catch { /* ignore */ }
  return null;
}

function detectFromParent(): ResolvedTheme | null {
  try {
    if (!window.parent || window.parent === window) return null;
    const doc = window.parent.document;
    const fromDom = detectFromEl(doc.documentElement) ?? detectFromEl(doc.body);
    if (fromDom) return fromDom;
    const ls = window.parent.localStorage;
    for (const k of ["theme", "themeMode", "fnos-theme", "trim-theme", "color-scheme", "appearance"]) {
      const raw = ls.getItem(k);
      if (!raw) continue;
      const direct = parseTheme(raw);
      if (direct) return direct;
      try {
        const o = JSON.parse(raw) as Record<string, unknown>;
        const nested = parseTheme(o?.theme) ?? parseTheme(o?.mode) ?? parseTheme(o?.dark);
        if (nested) return nested;
      } catch { /* ignore */ }
    }
  } catch { /* cross-origin iframe */ }
  return null;
}

export function subscribeResolvedTheme(mode: ThemeMode, onChange: (r: ResolvedTheme) => void): () => void {
  if (mode === "light" || mode === "dark") { onChange(mode); return () => {}; }
  const isEmbedded = Boolean(window.parent && window.parent !== window);
  let msgTheme: ResolvedTheme | null = null;
  const mq = window.matchMedia("(prefers-color-scheme: dark)");
  const emit = () => onChange(detectFromUrl() ?? msgTheme ?? (isEmbedded ? detectFromParent() : null) ?? (mq.matches ? "dark" : "light"));
  emit();

  mq.addEventListener("change", emit);
  if (!isEmbedded) return () => mq.removeEventListener("change", emit);

  const onMessage = (ev: MessageEvent) => {
    if (ev.origin && window.location.origin && ev.origin !== "null" && ev.origin !== window.location.origin) return;
    let obj = ev.data as Record<string, unknown> | null;
    if (typeof ev.data === "string") { try { obj = JSON.parse(ev.data); } catch { return; } }
    if (!obj || typeof obj !== "object") return;
    const typeStr = String(obj.type ?? obj.event ?? obj.action ?? "").toLowerCase();
    const p = (obj.payload ?? obj.data ?? obj) as Record<string, unknown>;
    const t = parseTheme(p?.theme) ?? parseTheme(p?.mode) ?? parseTheme(p?.colorScheme) ?? parseTheme(p?.dark) ?? parseTheme(obj.theme) ?? parseTheme(obj.mode);
    if (t && (!typeStr || /theme|color|appearance|dark/.test(typeStr))) { msgTheme = t; emit(); }
  };

  window.addEventListener("message", onMessage);

  let observer: MutationObserver | null = null;
  let parentWin: Window | null = null;
  try {
    const doc = window.parent.document;
    parentWin = window.parent;
    observer = new MutationObserver(emit);
    const opts = { attributes: true, attributeFilter: ["class", "data-theme", "theme", "data-color-scheme", "data-mode", "style"] };
    observer.observe(doc.documentElement, opts);
    if (doc.body) observer.observe(doc.body, opts);
    parentWin.addEventListener("storage", emit);
  } catch { /* cross-origin */ }

  return () => {
    mq.removeEventListener("change", emit);
    window.removeEventListener("message", onMessage);
    observer?.disconnect();
    try { parentWin?.removeEventListener("storage", emit); } catch { /* ignore */ }
  };
}
