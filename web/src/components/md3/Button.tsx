import type { ButtonHTMLAttributes, ReactNode } from "react";

export type ButtonVariant = "filled" | "tonal" | "outlined" | "text" | "danger";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: "sm" | "md";
  icon?: ReactNode;
}

const BTN_VARIANTS: Record<ButtonVariant, string> = {
  filled: "bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)] hover:brightness-105 active:brightness-95",
  tonal: "bg-[var(--md-sys-color-secondary-container)] text-[var(--md-sys-color-on-secondary-container)] hover:brightness-95 active:brightness-90",
  outlined: "border border-[var(--md-sys-color-outline)] text-[var(--md-sys-color-primary)] bg-transparent hover:bg-[color-mix(in_srgb,var(--md-sys-color-primary)_8%,transparent)]",
  text: "bg-transparent text-[var(--md-sys-color-primary)] hover:bg-[color-mix(in_srgb,var(--md-sys-color-primary)_8%,transparent)]",
  danger: "bg-[var(--md-sys-color-error)] text-[var(--md-sys-color-on-error)] hover:brightness-105",
};

export function Button({ variant = "filled", size = "md", icon, children, className = "", ...rest }: ButtonProps) {
  return (
    <button
      type="button"
      className={`inline-flex items-center justify-center rounded-full font-medium transition-all duration-150 select-none cursor-pointer disabled:opacity-45 disabled:cursor-not-allowed ${size === "sm" ? "h-8 px-3 text-xs gap-1.5" : "h-10 px-4 text-sm gap-2"} ${BTN_VARIANTS[variant]} ${className}`}
      {...rest}
    >
      {icon}{children}
    </button>
  );
}

export interface IconButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "standard" | "filled" | "tonal" | "outlined";
  size?: "sm" | "md";
  label?: string;
}

const ICON_VARIANTS = {
  standard: "text-[var(--md-sys-color-on-surface-variant)] hover:bg-[color-mix(in_srgb,var(--md-sys-color-on-surface)_8%,transparent)]",
  filled: "bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)] hover:brightness-105",
  tonal: "bg-[var(--md-sys-color-secondary-container)] text-[var(--md-sys-color-on-secondary-container)] hover:brightness-95",
  outlined: "border border-[var(--md-sys-color-outline)] text-[var(--md-sys-color-on-surface-variant)] hover:bg-[color-mix(in_srgb,var(--md-sys-color-on-surface)_8%,transparent)]",
};

export function IconButton({ variant = "standard", size = "md", label, className = "", children, ...rest }: IconButtonProps) {
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      className={`inline-flex items-center justify-center rounded-full transition-all duration-150 cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed ${size === "sm" ? "w-8 h-8" : "w-10 h-10"} ${ICON_VARIANTS[variant]} ${className}`}
      {...rest}
    >
      {children}
    </button>
  );
}

export interface FabProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  extended?: boolean;
  icon: ReactNode;
  label?: string;
}

export function Fab({ extended = false, icon, label, className = "", ...rest }: FabProps) {
  return (
    <button
      type="button"
      title={label}
      aria-label={label}
      className={`inline-flex items-center justify-center gap-2 rounded-[16px] bg-[var(--md-sys-color-primary-container)] text-[var(--md-sys-color-on-primary-container)] shadow-[var(--md-sys-elevation-2)] hover:shadow-[var(--md-sys-elevation-3)] hover:brightness-95 active:scale-[0.98] transition-all duration-150 cursor-pointer font-medium text-sm ${extended ? "h-14 px-4" : "w-14 h-14"} ${className}`}
      {...rest}
    >
      {icon}{extended && label && <span>{label}</span>}
    </button>
  );
}
