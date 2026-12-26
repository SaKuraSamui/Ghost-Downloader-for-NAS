import { bridge, resolveApiUrl } from "../bridge/client";
import type { DraftOption } from "../types/bridge";

export interface DraftControl {
  id: string;
  title: string;
  value?: string;
  values?: string[];
  options?: DraftOption[];
  isMultiple?: boolean;
  isOptional?: boolean;
  isToggle?: boolean;
}

export interface PreviewSheet {
  url: string;
  columns: number;
  rows: number;
  times: number[];
}

export interface DraftPreview {
  sheets: PreviewSheet[];
  headers?: Record<string, string>;
}

export const sendDraftAction = (url: string, action: string, ...args: unknown[]): Promise<void> =>
  action === "probe" ? bridge.invoke("probeDraft", url, ...args) : bridge.invoke("setDraft", url, action, ...args);

export const resolveMediaUrl = (rawUrl: string): string => {
  const s = rawUrl.trim();
  return !s ? "" : /^(https?:\/\/|data:|blob:)/i.test(s) ? s : resolveApiUrl(s);
};

export const formatOptionLabel = (option: DraftOption): string =>
  Object.entries(option.params ?? {}).reduce((t, [k, v]) => t.replaceAll(`{${k}}`, String(v)), option.label || option.key);

export const splitCsv = (v: string): string[] => v.split(",").map((s) => s.trim()).filter(Boolean);

export function formatTimeCode(seconds: number): string {
  const n = Math.max(0, Math.floor(Number.isFinite(seconds) ? seconds : 0));
  const h = Math.floor(n / 3600), m = Math.floor((n % 3600) / 60), s = n % 60;
  const pad = (x: number) => String(x).padStart(2, "0");
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}

export function parseTimeCode(input: string): number | null {
  const t = input.trim();
  if (!t) return null;
  if (/^\d+$/.test(t)) return Number.parseInt(t, 10);
  const parts = t.split(":");
  if (parts.length < 2 || parts.length > 3 || parts.some((p) => !/^\d+$/.test(p))) return null;
  const [a, b, c] = parts.map((p) => Number.parseInt(p, 10));
  return parts.length === 2 ? (b < 60 ? a * 60 + b : null) : b < 60 && c < 60 ? a * 3600 + b * 60 + c : null;
}

export function findPreviewFrame(preview: DraftPreview | null, seconds: number): { sheetIdx: number; frameIdx: number } | null {
  if (!preview?.sheets.length) return null;
  let found: { sheetIdx: number; frameIdx: number } | null = null;
  preview.sheets.forEach((sheet, sheetIdx) => {
    const limit = sheet.columns * sheet.rows;
    sheet.times.forEach((t, frameIdx) => { if (t <= seconds && frameIdx < limit) found = { sheetIdx, frameIdx }; });
  });
  return found ?? (preview.sheets[0].columns > 0 && preview.sheets[0].rows > 0 ? { sheetIdx: 0, frameIdx: 0 } : null);
}
