import { useAppStore } from "../../bridge/store";
import { Icon } from "./Icon";

export function SnackbarHost() {
  const snackbars = useAppStore((s) => s.snackbars);
  const dismiss = useAppStore((s) => s.dismissSnackbar);
  if (!snackbars.length) return null;

  return (
    <div className="fixed left-1/2 -translate-x-1/2 z-[60] flex flex-col gap-2 w-[calc(100vw-32px)] max-w-[440px] pointer-events-none bottom-[calc(5.25rem+env(safe-area-inset-bottom))] md:bottom-6">
      {snackbars.map((item) => (
        <div key={item.id} role="status" className="pointer-events-auto flex items-center gap-3 px-4 py-3 rounded-[12px] bg-[var(--md-sys-color-inverse-surface)] text-[var(--md-sys-color-inverse-on-surface)] shadow-[var(--md-sys-elevation-3)] text-sm">
          <span className="flex-1 min-w-0 break-words">{item.message}</span>
          {item.actionLabel && item.onAction && (
            <button type="button" onClick={() => { item.onAction?.(); dismiss(item.id); }} className="text-[var(--md-sys-color-inverse-primary)] font-medium text-sm cursor-pointer hover:underline shrink-0">
              {item.actionLabel}
            </button>
          )}
          <button type="button" onClick={() => dismiss(item.id)} className="opacity-75 hover:opacity-100 cursor-pointer shrink-0" aria-label="Dismiss">
            <Icon name="close" size={18} />
          </button>
        </div>
      ))}
    </div>
  );
}
