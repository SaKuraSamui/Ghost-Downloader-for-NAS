import type { ReactNode } from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { IconButton } from "./Button";
import { Icon } from "./Icon";

export interface SheetProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  headerExtra?: ReactNode;
  children: ReactNode;
}

export function Sheet({ open, onOpenChange, title, headerExtra, children }: SheetProps) {
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-[var(--md-sys-color-scrim)]" style={{ animation: "md3-fade-in 180ms ease-out" }} />
        <DialogPrimitive.Content className="fixed z-50 flex flex-col bg-[var(--md-sys-color-surface-container-low)] text-[var(--md-sys-color-on-surface)] shadow-[var(--md-sys-elevation-3)] focus:outline-none overflow-hidden inset-x-0 bottom-0 max-h-[90dvh] rounded-t-[28px] md:inset-y-0 md:left-auto md:right-0 md:w-[420px] md:max-w-[92vw] md:max-h-none md:rounded-t-none md:rounded-l-[24px]">
          <div className="flex justify-center pt-2.5 pb-1 md:hidden shrink-0">
            <div className="w-9 h-1 rounded-full bg-[var(--md-sys-color-outline)]/40" />
          </div>
          <div className="flex items-center justify-between gap-2 px-5 pt-2.5 pb-3 md:pt-5 shrink-0 border-b border-[var(--md-sys-color-outline-variant)]/50">
            <DialogPrimitive.Title className="text-lg font-medium truncate">{title}</DialogPrimitive.Title>
            <div className="flex items-center gap-1 shrink-0">
              {headerExtra}
              <DialogPrimitive.Close asChild>
                <IconButton label="Close" size="sm"><Icon name="close" size={20} /></IconButton>
              </DialogPrimitive.Close>
            </div>
          </div>
          <div className="flex-1 overflow-y-auto px-5 py-4" style={{ paddingBottom: "max(1rem, env(safe-area-inset-bottom))" }}>
            {children}
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
