import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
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
  const selected = options.find((o) => o.value === value);
  const heightCls = size === "md" ? "h-11 px-3.5 w-full" : "h-9 px-3 min-w-[136px]";

  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <button
          type="button"
          role="combobox"
          disabled={disabled}
          className={`group inline-flex items-center justify-between gap-2 rounded-xl border text-sm text-left transition-colors cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed bg-[var(--md-sys-color-surface)] text-[var(--md-sys-color-on-surface)] border-[var(--md-sys-color-outline)]/75 hover:bg-[var(--md-sys-color-surface-container)] hover:border-[var(--md-sys-color-outline)] data-[state=open]:border-[var(--md-sys-color-primary)] data-[state=open]:ring-1 data-[state=open]:ring-[var(--md-sys-color-primary)] ${heightCls} ${className}`}
        >
          <span className="truncate">{selected?.label ?? placeholder}</span>
          <Icon
            name="chevron_down"
            size={18}
            className="text-[var(--md-sys-color-on-surface-variant)] transition-transform duration-150 group-data-[state=open]:rotate-180 group-data-[state=open]:text-[var(--md-sys-color-primary)]"
          />
        </button>
      </DropdownMenu.Trigger>

      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align="start"
          sideOffset={6}
          collisionPadding={8}
          style={{
            minWidth: "max(var(--radix-dropdown-menu-trigger-width), 168px)",
            maxWidth: "min(360px, calc(100vw - 16px))",
          }}
          className="z-[100] rounded-2xl bg-[var(--md-sys-color-surface-container-high)] border border-[var(--md-sys-color-outline-variant)]/50 shadow-xl p-1.5 max-h-72 overflow-y-auto"
        >
          <DropdownMenu.RadioGroup value={value} onValueChange={onChange}>
            {options.map((opt) => {
              const isSelected = opt.value === value;
              return (
                <DropdownMenu.RadioItem
                  key={opt.value}
                  value={opt.value}
                  className={`w-full flex items-center justify-between gap-3 px-3 py-2 rounded-xl text-sm text-left transition-colors outline-none cursor-pointer ${
                    isSelected
                      ? "bg-[var(--md-sys-color-secondary-container)] text-[var(--md-sys-color-on-secondary-container)] font-medium"
                      : "text-[var(--md-sys-color-on-surface)] data-[highlighted]:bg-[var(--md-sys-color-surface-container-highest)]"
                  }`}
                >
                  <span className="truncate">{opt.label}</span>
                  {isSelected && <Icon name="check" size={16} className="shrink-0" />}
                </DropdownMenu.RadioItem>
              );
            })}
          </DropdownMenu.RadioGroup>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}
