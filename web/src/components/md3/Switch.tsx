import * as SwitchPrimitive from "@radix-ui/react-switch";

export interface SwitchProps {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  disabled?: boolean;
  ariaLabel?: string;
}

export function Switch({ checked, onCheckedChange, disabled, ariaLabel }: SwitchProps) {
  return (
    <SwitchPrimitive.Root
      checked={checked}
      onCheckedChange={onCheckedChange}
      disabled={disabled}
      aria-label={ariaLabel}
      className="relative inline-flex h-8 w-[52px] shrink-0 cursor-pointer items-center rounded-full border-2 transition-colors duration-200 disabled:opacity-45 disabled:cursor-not-allowed data-[state=checked]:border-[var(--md-sys-color-primary)] data-[state=checked]:bg-[var(--md-sys-color-primary)] data-[state=unchecked]:border-[var(--md-sys-color-outline)] data-[state=unchecked]:bg-[var(--md-sys-color-surface-container-highest)]"
    >
      <SwitchPrimitive.Thumb className="pointer-events-none block rounded-full transition-all duration-200 data-[state=checked]:h-6 data-[state=checked]:w-6 data-[state=checked]:translate-x-[22px] data-[state=checked]:bg-[var(--md-sys-color-on-primary)] data-[state=unchecked]:h-4 data-[state=unchecked]:w-4 data-[state=unchecked]:translate-x-1.5 data-[state=unchecked]:bg-[var(--md-sys-color-outline)]" />
    </SwitchPrimitive.Root>
  );
}
