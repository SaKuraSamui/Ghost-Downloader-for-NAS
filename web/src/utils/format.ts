export function formatSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "--";
  if (bytes === 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let val = bytes;
  let idx = 0;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx++;
  }
  return `${val >= 100 || idx === 0 ? val.toFixed(0) : val >= 10 ? val.toFixed(1) : val.toFixed(2)} ${units[idx]}`;
}

export function formatSpeed(bytesPerSec: number): string {
  if (!Number.isFinite(bytesPerSec) || bytesPerSec <= 0) return "0 B/s";
  return `${formatSize(bytesPerSec)}/s`;
}

export function formatSizeProgress(received: number, total: number): string {
  if (total > 0) {
    return `${formatSize(received)} / ${formatSize(total)}`;
  }
  return received > 0 ? formatSize(received) : "--";
}

export function formatDuration(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "--";
  const s = Math.floor(seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  if (h > 0) return `${h}h ${m}m ${sec}s`;
  if (m > 0) return `${m}m ${sec}s`;
  return `${sec}s`;
}

export function formatTimestamp(ts: number): string {
  if (!ts) return "--";
  const ms = ts > 1e12 ? ts : ts * 1000;
  const d = new Date(ms);
  if (Number.isNaN(d.getTime())) return "--";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function estimateRemaining(received: number, total: number, speed: number): string | null {
  if (total <= 0 || speed <= 0 || received >= total) return null;
  const sec = (total - received) / speed;
  if (!Number.isFinite(sec) || sec > 86400 * 30) return null;
  return formatDuration(sec);
}

export function isValidPath(path: string): boolean {
  const trimmed = path.trim();
  return trimmed.length > 0 && !trimmed.includes("\0");
}

export function formatTaskError(
  err?: { message?: string; params?: Record<string, unknown> } | string | null
): string {
  if (!err) return "";
  if (typeof err === "string") {
    return err.replace(/[:：]\s*\{detail\}\s*$/i, "").replace(/\{detail\}/gi, "").trim();
  }
  let msg = String(err.message ?? "");
  const params = err.params;
  if (params && typeof params === "object") {
    for (const [k, v] of Object.entries(params)) {
      if (v !== undefined && v !== null) {
        msg = msg.split(`{${k}}`).join(String(v));
      }
    }
  }
  return msg.replace(/[:：]\s*\{detail\}\s*$/i, "").replace(/\{detail\}/gi, "").trim();
}
