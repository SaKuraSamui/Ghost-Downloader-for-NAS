import { useEffect, useState } from "react";
import { useAppStore } from "./bridge/store";
import { translate } from "./i18n";
import { subscribeResolvedTheme } from "./utils/fnosTheme";
import { Icon } from "./components/md3/Icon";
import { Fab } from "./components/md3/Button";
import { SnackbarHost } from "./components/md3/Snackbar";
import { GlobalDialogs, ReconnectBanner } from "./components/common/GlobalDialogs";
import { DraftModal } from "./components/tasks/DraftModal";
import { TasksView } from "./pages/TasksView";
import { SettingsView } from "./pages/SettingsView";

export function App() {
  const { initBridge, activeTab, setActiveTab, themeMode, language, connection, draftModalOpen, setDraftModalOpen } = useAppStore();
  const draftCount = useAppStore((s) => s.draft.items.length);
  const [initialDraftUrls, setInitialDraftUrls] = useState<string | undefined>();
  const [isSelectingTasks, setIsSelectingTasks] = useState(false);
  const [inSettingsSubPage, setInSettingsSubPage] = useState(false);

  useEffect(() => initBridge(), [initBridge]);
  useEffect(() => subscribeResolvedTheme(themeMode, (resolved) => {
    document.documentElement.setAttribute("data-theme", resolved);
    document.documentElement.classList.toggle("dark", resolved === "dark");
    document.documentElement.style.colorScheme = resolved;
  }), [themeMode]);

  const openDraft = (urls?: string) => { setInitialDraftUrls(urls); setDraftModalOpen(true); };
  const connDot = connection === "connected" ? "bg-emerald-500" : connection === "reconnecting" ? "bg-amber-500 animate-pulse" : "bg-[var(--md-sys-color-error)]";

  return (
    <div className="flex flex-col h-full w-full bg-[var(--md-sys-color-surface)] text-[var(--md-sys-color-on-surface)]">
      <ReconnectBanner />
      <div className="flex flex-1 min-h-0 overflow-hidden">
        <aside className="hidden md:flex flex-col items-center w-[80px] py-4 px-2 shrink-0 select-none bg-[var(--md-sys-color-surface)]">
          <Fab icon={<Icon name="add" size={24} />} label={translate(language, "newTask")} onClick={() => openDraft()} className="mb-5" />
          <NavItem icon="download" label={translate(language, "navTasks")} active={activeTab === "tasks"} badge={draftCount || undefined} onClick={() => setActiveTab("tasks")} />
          <div className="flex-1" />
          <div className="flex flex-col items-center gap-3 w-full">
            <div title={translate(language, connection === "connected" ? "connected" : "offline")} className={`w-2.5 h-2.5 rounded-full ${connDot}`} />
            <NavItem icon="settings" label={translate(language, "navSettings")} active={activeTab === "settings"} onClick={() => setActiveTab("settings")} />
          </div>
        </aside>

        <main className="flex-1 min-w-0 h-full bg-[var(--md-sys-color-surface)] overflow-hidden">
          {activeTab === "tasks"
            ? <TasksView onOpenDraftWithUrls={openDraft} onSelectingChange={setIsSelectingTasks} />
            : <SettingsView onMobileSubPageChange={setInSettingsSubPage} />}
        </main>
      </div>

      {!inSettingsSubPage && (
        <div className="md:hidden shrink-0">
          {activeTab === "tasks" && !isSelectingTasks && (
            <div className="fixed right-4 z-30 bottom-[calc(84px+env(safe-area-inset-bottom))]">
              <Fab icon={<Icon name="add" size={24} />} label={translate(language, "newTask")} onClick={() => openDraft()} />
            </div>
          )}
          <nav className="flex items-center justify-around min-h-[68px] bg-[var(--md-sys-color-surface-container-low)] border-t border-[var(--md-sys-color-outline-variant)]/35 px-4 pt-2" style={{ paddingBottom: "max(0.625rem, env(safe-area-inset-bottom))" }}>
            <NavItem mobile icon="download" label={translate(language, "navTasks")} active={activeTab === "tasks"} badge={draftCount || undefined} onClick={() => setActiveTab("tasks")} />
            <NavItem mobile icon="settings" label={translate(language, "navSettings")} active={activeTab === "settings"} onClick={() => setActiveTab("settings")} />
          </nav>
        </div>
      )}

      <DraftModal open={draftModalOpen} onOpenChange={(o) => { setDraftModalOpen(o); if (!o) setInitialDraftUrls(undefined); }} initialUrls={initialDraftUrls} />
      <GlobalDialogs />
      <SnackbarHost />
    </div>
  );
}

function NavItem({ icon, label, active, badge, mobile, onClick }: {
  icon: "download" | "settings"; label: string; active: boolean; badge?: number; mobile?: boolean; onClick: () => void;
}) {
  return (
    <button type="button" onClick={onClick} className={`group flex flex-col items-center justify-center gap-1 cursor-pointer ${mobile ? "flex-1 min-h-[48px]" : "w-full"}`}>
      <div className={`relative flex items-center justify-center h-8 rounded-full transition-colors ${mobile ? "w-16" : "w-14"} ${active ? "bg-[var(--md-sys-color-secondary-container)] text-[var(--md-sys-color-on-secondary-container)]" : "text-[var(--md-sys-color-on-surface-variant)] group-hover:bg-[color-mix(in_srgb,var(--md-sys-color-on-surface)_8%,transparent)]"}`}>
        <Icon name={icon} size={20} />
        {badge !== undefined && <span className="absolute -top-1 -right-0.5 min-w-[16px] h-4 px-1 rounded-full bg-[var(--md-sys-color-error)] text-[var(--md-sys-color-on-error)] text-[10px] font-semibold flex items-center justify-center">{badge}</span>}
      </div>
      <span className={`${mobile ? "text-xs" : "text-[11px] leading-tight text-center"} ${active ? "font-semibold text-[var(--md-sys-color-on-surface)]" : "text-[var(--md-sys-color-on-surface-variant)]"}`}>{label}</span>
    </button>
  );
}
