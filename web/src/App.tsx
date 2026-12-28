import { useCallback, useEffect, useState } from "react";
import { useShallow } from "zustand/react/shallow";
import logoUrl from "./assets/logo.png";
import backdropLight from "./assets/backdrop-light.jpg";
import backdropDark from "./assets/backdrop-dark.jpg";
import { useAppStore, type AppStore } from "./bridge/store";
import { translate } from "./i18n";
import type { ThemeMode } from "./types/bridge";
import { formatSpeed } from "./utils/format";
import { subscribeResolvedTheme, type ResolvedTheme } from "./utils/fnosTheme";
import { Icon, type IconName } from "./components/md3/Icon";
import { Fab, IconButton } from "./components/md3/Button";
import { SnackbarHost } from "./components/md3/Snackbar";
import { GlobalDialogs, ReconnectBanner } from "./components/common/GlobalDialogs";
import { DraftModal } from "./components/tasks/DraftModal";
import { TasksView } from "./pages/TasksView";
import { SettingsView } from "./pages/SettingsView";
import { LoginView } from "./pages/LoginView";

const NEXT_THEME: Record<ThemeMode, ThemeMode> = { system: "light", light: "dark", dark: "system" };
const THEME_ICON: Record<ThemeMode, IconName> = { system: "contrast", light: "light_mode", dark: "dark_mode" };
const THEME_LABEL: Record<ThemeMode, "themeSystem" | "themeLight" | "themeDark"> = {
  system: "themeSystem",
  light: "themeLight",
  dark: "themeDark",
};

const selectActiveSpeed = (s: AppStore) =>
  s.tasks.reduce((sum, t) => sum + (t.status === "RUNNING" ? t.speed || 0 : 0), 0);

const selectTaskBadge = (s: AppStore): number | undefined => {
  let active = 0;
  for (const t of s.tasks) {
    if (t.status === "RUNNING" || t.status === "WAITING") active++;
  }
  return active || s.draft.items.length || undefined;
};

export function App() {
  const {
    initBridge, platform, uiMode, authRequired, authenticated, healthReady, logout,
    activeTab, setActiveTab, themeMode, setThemeMode, language,
    draftModalOpen, setDraftModalOpen,
  } = useAppStore(useShallow((s) => ({
    initBridge: s.initBridge,
    platform: s.platform,
    uiMode: s.uiMode,
    authRequired: s.authRequired,
    authenticated: s.authenticated,
    healthReady: s.healthReady,
    logout: s.logout,
    activeTab: s.activeTab,
    setActiveTab: s.setActiveTab,
    themeMode: s.themeMode,
    setThemeMode: s.setThemeMode,
    language: s.language,
    draftModalOpen: s.draftModalOpen,
    setDraftModalOpen: s.setDraftModalOpen,
  })));
  const [initialDraftUrls, setInitialDraftUrls] = useState<string | undefined>();
  const [isSelectingTasks, setIsSelectingTasks] = useState(false);
  const [inSettingsSubPage, setInSettingsSubPage] = useState(false);
  const [drawerCollapsed, setDrawerCollapsed] = useState<boolean>(() => {
    try {
      const saved = localStorage.getItem("gd.pref.drawerCollapsed");
      if (saved === "1" || saved === "0") return saved === "1";
    } catch { /* ignore */ }
    return window.innerWidth < 1024;
  });
  const [dockerLayoutMode, setDockerLayoutMode] = useState<"windowed" | "fullscreen">(() => {
    try {
      const saved = localStorage.getItem("gd_docker_layout_mode");
      if (saved === "windowed" || saved === "fullscreen") return saved;
    } catch { /* ignore */ }
    return "windowed";
  });
  const [resolvedTheme, setResolvedTheme] = useState<ResolvedTheme>("dark");

  useEffect(() => initBridge(), [initBridge]);
  useEffect(() => subscribeResolvedTheme(themeMode, (resolved) => {
    setResolvedTheme(resolved);
    document.documentElement.setAttribute("data-theme", resolved);
    document.documentElement.classList.toggle("dark", resolved === "dark");
    document.documentElement.style.colorScheme = resolved;
  }), [themeMode]);

  const isDocker = platform === "docker" || uiMode === "standalone";

  const openDraft = useCallback((urls?: string) => {
    setInitialDraftUrls(urls);
    setDraftModalOpen(true);
  }, [setDraftModalOpen]);

  const toggleDrawer = () => {
    setDrawerCollapsed((prev) => {
      const next = !prev;
      try { localStorage.setItem("gd.pref.drawerCollapsed", next ? "1" : "0"); } catch { /* ignore */ }
      return next;
    });
  };

  const toggleLayoutMode = () => {
    setDockerLayoutMode((prev) => {
      const next = prev === "windowed" ? "fullscreen" : "windowed";
      try { localStorage.setItem("gd_docker_layout_mode", next); } catch { /* ignore */ }
      return next;
    });
  };

  if (healthReady && authRequired && !authenticated) {
    return (
      <>
        <LoginView resolvedTheme={resolvedTheme} />
        <SnackbarHost />
      </>
    );
  }

  const themeLabel = translate(language, THEME_LABEL[themeMode]);
  const isWindowed = dockerLayoutMode === "windowed";
  const shellClass = isDocker
    ? `absolute inset-0 z-10 overflow-hidden transition-[top,right,bottom,left,border-radius,box-shadow] duration-300 ease-[cubic-bezier(0.2,0,0,1)] ${
        isWindowed
          ? `lg:inset-x-[max(24px,calc((100vw_-_min(92vw,1380px))/2))] lg:inset-y-[max(20px,calc((100dvh_-_min(88dvh,860px))/2))] lg:rounded-[20px] ${
              resolvedTheme === "dark"
                ? "lg:ring-1 lg:ring-white/12 lg:shadow-[0_24px_64px_rgba(0,0,0,0.58),0_6px_20px_rgba(0,0,0,0.38)]"
                : "lg:ring-1 lg:ring-black/8 lg:shadow-[0_24px_64px_rgba(15,23,42,0.18),0_6px_20px_rgba(15,23,42,0.10)]"
            }`
          : "lg:rounded-none shadow-none"
      }`
    : "h-full w-full";

  return (
    <div className="relative h-dvh w-screen overflow-hidden">
      <DocumentTitleSync isDocker={isDocker} />
      {isDocker && (
        <div
          aria-hidden="true"
          style={{ backgroundImage: `url(${resolvedTheme === "light" ? backdropLight : backdropDark})` }}
          className="hidden lg:block pointer-events-none absolute inset-0 bg-cover bg-center bg-no-repeat"
        />
      )}
      <div
        className={`flex flex-col bg-[var(--md-sys-color-surface)] text-[var(--md-sys-color-on-surface)] ${shellClass}`}
      >
        <ReconnectBanner />
        <div className="flex flex-1 min-h-0 overflow-hidden">
          <aside className={`hidden md:flex flex-col py-4 shrink-0 select-none bg-[var(--md-sys-color-surface-container-low)] border-r border-[var(--md-sys-color-outline-variant)]/35 transition-[width] duration-200 ${drawerCollapsed ? "w-[80px] items-center px-2" : "w-[260px] items-stretch px-3"}`}>
            {/* Top brand + New Task CTA + collapse toggle */}
            {isDocker ? (
              <>
                <div className={`flex items-center mb-4 ${drawerCollapsed ? "flex-col gap-2" : "justify-between gap-2 px-1"}`}>
                  {drawerCollapsed ? (
                    <>
                      <img src={logoUrl} alt="Ghost Downloader" className="w-9 h-9 rounded-[10px] object-contain shrink-0" />
                      <IconButton size="sm" label="展开侧栏" onClick={toggleDrawer}>
                        <Icon name="menu" size={20} />
                      </IconButton>
                    </>
                  ) : (
                    <>
                      <div className="flex items-center gap-2.5 min-w-0">
                        <img src={logoUrl} alt="Ghost Downloader" className="w-8 h-8 rounded-[9px] object-contain shrink-0" />
                        <span className="text-[15px] font-semibold whitespace-nowrap leading-none">Ghost Downloader</span>
                      </div>
                      <IconButton size="sm" label="收起侧栏" onClick={toggleDrawer} className="shrink-0">
                        <Icon name="menu_open" size={20} />
                      </IconButton>
                    </>
                  )}
                </div>
                {drawerCollapsed ? (
                  <Fab icon={<Icon name="add" size={24} />} label={translate(language, "newTask")} onClick={() => openDraft()} className="mb-5" />
                ) : (
                  <button
                    type="button"
                    onClick={() => openDraft()}
                    className="flex items-center justify-center gap-2.5 h-12 px-4 mb-5 rounded-[16px] bg-[var(--md-sys-color-primary-container)] text-[var(--md-sys-color-on-primary-container)] shadow-[var(--md-sys-elevation-2)] hover:shadow-[var(--md-sys-elevation-3)] transition-all cursor-pointer font-medium text-sm"
                  >
                    <Icon name="add" size={20} />
                    <span>{translate(language, "newTask")}</span>
                  </button>
                )}
              </>
            ) : drawerCollapsed ? (
              <>
                <div className="flex items-center justify-center mb-3">
                  <IconButton size="sm" label="展开侧栏" onClick={toggleDrawer}>
                    <Icon name="menu" size={20} />
                  </IconButton>
                </div>
                <Fab icon={<Icon name="add" size={24} />} label={translate(language, "newTask")} onClick={() => openDraft()} className="mb-5" />
              </>
            ) : (
              <div className="flex items-center gap-2 mb-5">
                <button
                  type="button"
                  onClick={() => openDraft()}
                  className="flex-1 flex items-center justify-center gap-2.5 h-12 px-4 rounded-[16px] bg-[var(--md-sys-color-primary-container)] text-[var(--md-sys-color-on-primary-container)] shadow-[var(--md-sys-elevation-2)] hover:shadow-[var(--md-sys-elevation-3)] transition-all cursor-pointer font-medium text-sm"
                >
                  <Icon name="add" size={20} />
                  <span>{translate(language, "newTask")}</span>
                </button>
                <IconButton size="sm" label="收起侧栏" onClick={toggleDrawer} className="shrink-0">
                  <Icon name="menu_open" size={20} />
                </IconButton>
              </div>
            )}

            {/* Primary Nav */}
            <div className="flex flex-col gap-1.5 w-full">
              <TasksDrawerNavItem label={translate(language, "navTasks")} active={activeTab === "tasks"} collapsed={drawerCollapsed} onClick={() => setActiveTab("tasks")} />
              <DrawerNavItem icon="settings" label={translate(language, "navSettings")} active={activeTab === "settings"} collapsed={drawerCollapsed} onClick={() => setActiveTab("settings")} />
            </div>

            <div className="flex-1" />

            {/* Bottom status + Docker-only layout/theme/logout controls */}
            <div className={`flex flex-col gap-2 w-full pt-3 border-t border-[var(--md-sys-color-outline-variant)]/30 ${drawerCollapsed ? "items-center" : "items-stretch"}`}>
              <SidebarStatusPill collapsed={drawerCollapsed} />

              {isDocker && (
                <>
                  <button
                    type="button"
                    title={isWindowed ? "切换为铺满全屏" : "切换为悬浮小窗"}
                    onClick={toggleLayoutMode}
                    className={`hidden lg:flex items-center gap-2.5 h-10 rounded-full text-xs font-medium text-[var(--md-sys-color-on-surface-variant)] hover:bg-[color-mix(in_srgb,var(--md-sys-color-on-surface)_8%,transparent)] transition-colors cursor-pointer ${drawerCollapsed ? "w-10 justify-center" : "w-full justify-start px-3.5"}`}
                  >
                    <Icon name={isWindowed ? "fullscreen" : "windowed"} size={18} />
                    {!drawerCollapsed && <span>{isWindowed ? "铺满全屏" : "悬浮小窗"}</span>}
                  </button>

                  <button
                    type="button"
                    title={`主题：${themeLabel}`}
                    onClick={() => setThemeMode(NEXT_THEME[themeMode])}
                    className={`flex items-center gap-2.5 h-10 rounded-full text-xs font-medium text-[var(--md-sys-color-on-surface-variant)] hover:bg-[color-mix(in_srgb,var(--md-sys-color-on-surface)_8%,transparent)] transition-colors cursor-pointer ${drawerCollapsed ? "w-10 justify-center" : "w-full justify-start px-3.5"}`}
                  >
                    <Icon name={THEME_ICON[themeMode]} size={18} />
                    {!drawerCollapsed && <span>{themeLabel}</span>}
                  </button>

                  {authRequired && (
                    <button
                      type="button"
                      title="退出登录"
                      onClick={() => void logout()}
                      className={`flex items-center gap-2.5 h-10 rounded-full text-xs font-medium text-[var(--md-sys-color-error)] hover:bg-[var(--md-sys-color-error-container)]/40 transition-colors cursor-pointer ${drawerCollapsed ? "w-10 justify-center" : "w-full justify-start px-3.5"}`}
                    >
                      <Icon name="logout" size={18} />
                      {!drawerCollapsed && <span>退出登录</span>}
                    </button>
                  )}
                </>
              )}
            </div>
          </aside>

          <main className="flex-1 min-w-0 h-full bg-[var(--md-sys-color-surface)] overflow-hidden">
            <div className="h-full w-full max-w-[1180px] mx-auto">
              {activeTab === "tasks"
                ? <TasksView onOpenDraftWithUrls={openDraft} onSelectingChange={setIsSelectingTasks} />
                : <SettingsView onMobileSubPageChange={setInSettingsSubPage} />}
            </div>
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
              <TasksMobileNavItem label={translate(language, "navTasks")} active={activeTab === "tasks"} onClick={() => setActiveTab("tasks")} />
              <NavItem mobile icon="settings" label={translate(language, "navSettings")} active={activeTab === "settings"} onClick={() => setActiveTab("settings")} />
            </nav>
          </div>
        )}

        <DraftModal open={draftModalOpen} onOpenChange={(o) => { setDraftModalOpen(o); if (!o) setInitialDraftUrls(undefined); }} initialUrls={initialDraftUrls} />
        <GlobalDialogs />
        <SnackbarHost />
      </div>
    </div>
  );
}

function DocumentTitleSync({ isDocker }: { isDocker: boolean }) {
  const activeSpeed = useAppStore(selectActiveSpeed);
  useEffect(() => {
    if (!isDocker) return;
    document.title = activeSpeed > 0 ? `↓ ${formatSpeed(activeSpeed)} - Ghost Downloader` : "Ghost Downloader";
  }, [isDocker, activeSpeed]);
  return null;
}

function SidebarStatusPill({ collapsed }: { collapsed: boolean }) {
  const activeSpeed = useAppStore(selectActiveSpeed);
  const connection = useAppStore((s) => s.connection);
  const language = useAppStore((s) => s.language);
  const connDot = connection === "connected" ? "bg-emerald-500" : connection === "reconnecting" ? "bg-amber-500 animate-pulse" : "bg-[var(--md-sys-color-error)]";
  return (
    <div
      title={translate(language, connection === "connected" ? "connected" : "offline")}
      className={`flex items-center gap-2 rounded-[12px] px-2.5 py-2 bg-[var(--md-sys-color-surface)]/70 text-xs ${collapsed ? "justify-center" : "justify-between"}`}
    >
      <div className="flex items-center gap-2 min-w-0">
        <span className={`w-2.5 h-2.5 rounded-full shrink-0 ${connDot}`} />
        {!collapsed && (
          <span className="truncate text-[var(--md-sys-color-on-surface-variant)]">
            {activeSpeed > 0 ? formatSpeed(activeSpeed) : translate(language, connection === "connected" ? "connected" : "offline")}
          </span>
        )}
      </div>
    </div>
  );
}

function TasksDrawerNavItem({ label, active, collapsed, onClick }: {
  label: string; active: boolean; collapsed: boolean; onClick: () => void;
}) {
  const badge = useAppStore(selectTaskBadge);
  return <DrawerNavItem icon="download" label={label} active={active} badge={badge} collapsed={collapsed} onClick={onClick} />;
}

function TasksMobileNavItem({ label, active, onClick }: {
  label: string; active: boolean; onClick: () => void;
}) {
  const badge = useAppStore(selectTaskBadge);
  return <NavItem mobile icon="download" label={label} active={active} badge={badge} onClick={onClick} />;
}

function DrawerNavItem({ icon, label, active, badge, collapsed, onClick }: {
  icon: "download" | "settings"; label: string; active: boolean; badge?: number; collapsed: boolean; onClick: () => void;
}) {
  if (collapsed) {
    return <NavItem icon={icon} label={label} active={active} badge={badge} onClick={onClick} />;
  }
  return (
    <button
      type="button"
      onClick={onClick}
      className={`flex items-center justify-between gap-3 h-12 px-4 rounded-full text-sm transition-colors cursor-pointer ${
        active
          ? "bg-[var(--md-sys-color-secondary-container)] text-[var(--md-sys-color-on-secondary-container)] font-semibold"
          : "text-[var(--md-sys-color-on-surface-variant)] hover:bg-[color-mix(in_srgb,var(--md-sys-color-on-surface)_8%,transparent)] font-medium"
      }`}
    >
      <span className="flex items-center gap-3 min-w-0">
        <Icon name={icon} size={20} />
        <span className="truncate">{label}</span>
      </span>
      {badge !== undefined && (
        <span className="min-w-[20px] h-5 px-1.5 rounded-full bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)] text-[11px] font-semibold flex items-center justify-center tabular-nums">
          {badge}
        </span>
      )}
    </button>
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
