import type { ReactNode } from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { IconButton } from "./Button";
import { Icon } from "./Icon";

export interface DialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description?: string;
  children: ReactNode;
  footer?: ReactNode;
  maxWidthClass?: string;
  showCloseButton?: boolean;
  mobileBottomSheet?: boolean;
}

export function Dialog({
  open, onOpenChange, title, description, children, footer,
  maxWidthClass = "max-w-[520px]", showCloseButton = true, mobileBottomSheet = false,
}: DialogProps) {
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-[var(--md-sys-color-scrim)] backdrop-blur-[1px]" style={{ animation: "md3-fade-in 180ms ease-out" }} />
        <div className={`fixed inset-0 z-50 flex justify-center pointer-events-none ${mobileBottomSheet ? "items-end md:items-center md:p-4" : "items-center p-4"}`}>
          <DialogPrimitive.Content
            className={`pointer-events-auto relative flex flex-col bg-[var(--md-sys-color-surface-container-high)] text-[var(--md-sys-color-on-surface)] shadow-[var(--md-sys-elevation-3)] focus:outline-none overflow-hidden w-full ${maxWidthClass} ${mobileBottomSheet ? "max-h-[90dvh] rounded-t-[28px] md:max-h-[88dvh] md:rounded-[28px]" : "max-h-[88dvh] rounded-[28px]"}`}
            style={{ animation: "md3-scale-in 200ms var(--md-sys-motion-easing-emphasized-decelerate)" }}
          >
            {mobileBottomSheet && (
              <div className="flex justify-center pt-2.5 pb-0.5 md:hidden shrink-0">
                <div className="w-9 h-1 rounded-full bg-[var(--md-sys-color-outline)]/40" />
              </div>
            )}
            <div className="flex items-center justify-between gap-3 px-5 md:px-6 pt-4 md:pt-6 pb-3 shrink-0">
              <div className="min-w-0">
                <DialogPrimitive.Title className="text-lg md:text-xl font-medium tracking-tight truncate">{title}</DialogPrimitive.Title>
                {description && <DialogPrimitive.Description className="text-xs md:text-sm text-[var(--md-sys-color-on-surface-variant)] mt-1">{description}</DialogPrimitive.Description>}
              </div>
              {showCloseButton && (
                <DialogPrimitive.Close asChild>
                  <IconButton label="Close" size="sm"><Icon name="close" size={20} /></IconButton>
                </DialogPrimitive.Close>
              )}
            </div>
            <div className="flex-1 overflow-y-auto px-5 md:px-6 py-2">{children}</div>
            {footer && (
              <div className="flex items-center justify-end gap-2 px-5 md:px-6 py-3.5 md:py-4 shrink-0 border-t border-[var(--md-sys-color-outline-variant)]/50" style={mobileBottomSheet ? { paddingBottom: "max(0.875rem, env(safe-area-inset-bottom))" } : undefined}>
                {footer}
              </div>
            )}
          </DialogPrimitive.Content>
        </div>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
