import * as SliderPrimitive from "@radix-ui/react-slider";

export interface SliderProps {
  value: number; min: number; max: number; step?: number;
  onChange: (value: number) => void;
  onCommit?: (value: number) => void;
  disabled?: boolean; ariaLabel?: string;
}

export function Slider({ value, min, max, step = 1, onChange, onCommit, disabled, ariaLabel }: SliderProps) {
  return (
    <SliderPrimitive.Root
      className="relative flex w-full touch-none select-none items-center h-6"
      value={[value]} min={min} max={max} step={step} disabled={disabled} aria-label={ariaLabel}
      onValueChange={(v) => v[0] !== undefined && onChange(v[0])}
      onValueCommit={(v) => v[0] !== undefined && onCommit?.(v[0])}
    >
      <SliderPrimitive.Track className="relative h-1.5 w-full grow overflow-hidden rounded-full bg-[var(--md-sys-color-surface-container-highest)]">
        <SliderPrimitive.Range className="absolute h-full rounded-full bg-[var(--md-sys-color-primary)]" />
      </SliderPrimitive.Track>
      <SliderPrimitive.Thumb className="block h-5 w-5 rounded-full bg-[var(--md-sys-color-primary)] shadow-[var(--md-sys-elevation-1)] ring-offset-2 transition-transform hover:scale-110 focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--md-sys-color-primary)] cursor-pointer" />
    </SliderPrimitive.Root>
  );
}
