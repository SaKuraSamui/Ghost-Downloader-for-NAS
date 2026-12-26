import { useId } from "react";

export interface WavyProgressProps {
  progress: number; status: string; indeterminate?: boolean; className?: string;
}

const STATUS_COLOR: Record<string, string> = {
  RUNNING: "var(--md-sys-color-primary)",
  PAUSED: "var(--md-sys-color-tertiary)",
  FAILED: "var(--md-sys-color-error)",
  COMPLETED: "var(--md-sys-color-secondary)",
};

export function WavyProgress({ progress, status, indeterminate = false, className = "" }: WavyProgressProps) {
  const patternId = useId();
  const color = STATUS_COLOR[status] ?? "var(--md-sys-color-outline)";
  const trackBg = `color-mix(in srgb, ${color} 20%, transparent)`;
  const clamped = Math.max(0, Math.min(100, Number.isFinite(progress) ? progress : 0));

  if (indeterminate) {
    return (
      <div className={`relative h-1.5 w-full overflow-hidden rounded-full ${className}`} style={{ backgroundColor: trackBg }} role="progressbar" aria-busy="true">
        <div className="h-full w-2/5 rounded-full" style={{ backgroundColor: color, animation: "md3-indeterminate-bar 1.5s var(--md-sys-motion-easing-standard) infinite" }} />
      </div>
    );
  }

  if (status === "RUNNING") {
    return (
      <div className={`relative h-2.5 w-full flex items-center ${className}`} role="progressbar" aria-valuenow={Math.round(clamped)} aria-valuemin={0} aria-valuemax={100}>
        <div className="absolute inset-x-0 h-1 rounded-full" style={{ backgroundColor: trackBg }} />
        <div className="relative h-full overflow-hidden transition-[width] duration-300 ease-out" style={{ width: `${clamped}%` }}>
          <svg className="h-full w-[calc(100%+24px)]" preserveAspectRatio="none" style={{ color, animation: "md3-wave-slide 0.9s linear infinite" }}>
            <defs>
              <pattern id={patternId} width="24" height="10" patternUnits="userSpaceOnUse">
                <path d="M0 5 Q6 1 12 5 T24 5" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
              </pattern>
            </defs>
            <rect width="100%" height="10" fill={`url(#${patternId})`} />
          </svg>
        </div>
      </div>
    );
  }

  return (
    <div className={`relative h-1.5 w-full overflow-hidden rounded-full ${className}`} style={{ backgroundColor: trackBg }} role="progressbar" aria-valuenow={Math.round(clamped)} aria-valuemin={0} aria-valuemax={100}>
      <div className="h-full rounded-full transition-[width] duration-300 ease-out" style={{ width: `${clamped}%`, backgroundColor: color }} />
    </div>
  );
}
