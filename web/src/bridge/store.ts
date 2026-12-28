import { create } from "zustand";
import { bridge } from "./client";
import type {
  Aria2RpcState, CategoryState, ConnectionStatus, DraftProjection, LanguageCode, NameConflict,
  NoticeEvent, PackDiscoveryEntry, PeerLinkState, PeerPairRequest, PlatformKind, SettingRange, Settings, SortField, TaskUiState, ThemeMode, UiMode, UpdateStatus,
} from "../types/bridge";
import { formatSize, formatTaskError } from "../utils/format";

const readLS = <T>(k: string, fb: T): T => {
  try { const r = localStorage.getItem(`gd.pref.${k}`); return r === null ? fb : (JSON.parse(r) as T); }
  catch { return fb; }
};
const writeLS = (k: string, v: unknown) => {
  try { localStorage.setItem(`gd.pref.${k}`, JSON.stringify(v)); } catch { /* ignore */ }
};

export interface SnackbarItem { id: number; message: string; actionLabel?: string; onAction?: () => void; }

export interface AppStore {
  platform: PlatformKind;
  uiMode: UiMode;
  authRequired: boolean;
  authenticated: boolean;
  healthReady: boolean;
  version: string;
  connection: ConnectionStatus;
  hasLoadedTasks: boolean;
  rawTasks: TaskUiState[];
  progressMap: Record<string, TaskUiState>;
  tasks: TaskUiState[];
  settings: Settings | null;
  settingRanges: Record<string, SettingRange>;
  categories: CategoryState;
  draft: DraftProjection;
  packs: Record<string, PackDiscoveryEntry>;
  nameConflict: NameConflict | null;
  aria2Rpc: Aria2RpcState | null;
  peerLink: PeerLinkState | null;
  peerPairRequest: PeerPairRequest | null;
  update: UpdateStatus | null;
  activeTab: "tasks" | "settings";
  selectedTaskId: string | null;
  draftModalOpen: boolean;
  snackbars: SnackbarItem[];
  themeMode: ThemeMode;
  language: LanguageCode;
  sortField: SortField;
  sortDesc: boolean;
  activeSectionOpen: boolean;
  completedSectionOpen: boolean;
  recentFolders: string[];

  initBridge: () => () => void;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  setActiveTab: (tab: "tasks" | "settings") => void;
  setSelectedTaskId: (id: string | null) => void;
  setDraftModalOpen: (open: boolean) => void;
  setThemeMode: (mode: ThemeMode) => void;
  setLanguage: (lang: LanguageCode) => void;
  setSort: (field: SortField, desc: boolean) => void;
  toggleActiveSection: () => void;
  toggleCompletedSection: () => void;
  addRecentFolder: (folder: string) => void;
  showSnackbar: (message: string, actionLabel?: string, onAction?: () => void) => void;
  dismissSnackbar: (id: number) => void;
  safeInvoke: (method: string, ...args: unknown[]) => Promise<void>;
  updateSetting: (key: string, value: unknown) => Promise<void>;
  resolvePeerPair: (requestId: string, approved: boolean) => Promise<void>;
  resolveNameConflict: (taskId: string, choice: string, applyToRest: boolean) => Promise<void>;
}

let snackbarSeq = 1;

function shallowEqualValue(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) return true;
  if (!a || !b || typeof a !== "object" || typeof b !== "object") return false;
  const objA = a as Record<string, unknown>;
  const objB = b as Record<string, unknown>;
  const keysA = Object.keys(objA);
  if (keysA.length !== Object.keys(objB).length) return false;
  for (const k of keysA) {
    if (!Object.is(objA[k], objB[k])) return false;
  }
  return true;
}

function taskEqual(a: TaskUiState, b: TaskUiState): boolean {
  if (a === b) return true;
  const keysA = Object.keys(a) as Array<keyof TaskUiState>;
  if (keysA.length !== Object.keys(b).length) return false;
  for (const k of keysA) {
    if (!shallowEqualValue(a[k], b[k])) return false;
  }
  return true;
}

const mergeTasks = (raw: TaskUiState[], map: Record<string, TaskUiState>, prev: TaskUiState[]): TaskUiState[] => {
  const prevById = prev.length ? new Map(prev.map((t) => [t.id, t])) : null;
  const hasMap = Object.keys(map).length > 0;
  let changed = raw.length !== prev.length;
  const next = raw.map((t, idx) => {
    const candidate = hasMap && map[t.id] ? { ...t, ...map[t.id] } : t;
    const old = prevById?.get(t.id);
    const result = old && taskEqual(old, candidate) ? old : candidate;
    if (!changed && prev[idx] !== result) changed = true;
    return result;
  });
  return changed ? next : prev;
};

export const useAppStore = create<AppStore>((set, get) => {
  const safeInvoke = async (method: string, ...args: unknown[]) => {
    try { await bridge.invoke(method, ...args); }
    catch (err) { get().showSnackbar(err instanceof Error ? err.message : String(err)); }
  };

  return {
    platform: "fnos",
    uiMode: "iframe",
    authRequired: false,
    authenticated: true,
    healthReady: false,
    version: "",
    connection: "connecting",
    hasLoadedTasks: false,
    rawTasks: [],
    progressMap: {},
    tasks: [],
    settings: null,
    settingRanges: {},
    categories: { isEnabled: false, categories: [] },
    draft: { items: [], outputFolder: "", subworkerCount: 8 },
    packs: {},
    nameConflict: null,
    aria2Rpc: null,
    peerLink: null,
    peerPairRequest: null,
    update: null,
    activeTab: "tasks",
    selectedTaskId: null,
    draftModalOpen: false,
    snackbars: [],
    themeMode: readLS<ThemeMode>("theme", "system"),
    language: readLS<LanguageCode>("lang", "zh-CN"),
    sortField: readLS<SortField>("sortField", "created"),
    sortDesc: readLS<boolean>("sortDesc", true),
    activeSectionOpen: readLS<boolean>("activeOpen", true),
    completedSectionOpen: readLS<boolean>("completedOpen", true),
    recentFolders: readLS<string[]>("recentFolders", []),

    setActiveTab: (activeTab) => set({ activeTab }),
    setSelectedTaskId: (selectedTaskId) => set({ selectedTaskId }),
    setDraftModalOpen: (draftModalOpen) => set({ draftModalOpen }),
    setThemeMode: (themeMode) => { writeLS("theme", themeMode); set({ themeMode }); },
    setLanguage: (language) => { writeLS("lang", language); set({ language }); },
    setSort: (sortField, sortDesc) => { writeLS("sortField", sortField); writeLS("sortDesc", sortDesc); set({ sortField, sortDesc }); },
    toggleActiveSection: () => { const n = !get().activeSectionOpen; writeLS("activeOpen", n); set({ activeSectionOpen: n }); },
    toggleCompletedSection: () => { const n = !get().completedSectionOpen; writeLS("completedOpen", n); set({ completedSectionOpen: n }); },
    addRecentFolder: (folder) => {
      const t = folder.trim();
      if (!t) return;
      const next = [t, ...get().recentFolders.filter((f) => f !== t)].slice(0, 6);
      writeLS("recentFolders", next);
      set({ recentFolders: next });
    },
    showSnackbar: (message, actionLabel, onAction) => {
      const id = snackbarSeq++;
      set((s) => ({ snackbars: [...s.snackbars.slice(-2), { id, message, actionLabel, onAction }] }));
      window.setTimeout(() => get().dismissSnackbar(id), 3800);
    },
    dismissSnackbar: (id) => set((s) => ({ snackbars: s.snackbars.filter((i) => i.id !== id) })),
    safeInvoke,
    updateSetting: (key, value) => safeInvoke("setSetting", key, value),
    resolvePeerPair: (id, approved) => { set({ peerPairRequest: null }); return safeInvoke("approvePeerPair", id, approved); },
    resolveNameConflict: (id, choice, rest) => { set({ nameConflict: null }); return safeInvoke("setNameConflictChoice", id, choice, rest); },
    login: async (username, password) => {
      await bridge.login(username, password);
      set({ authenticated: true });
      bridge.connect();
    },
    logout: async () => {
      try { await bridge.logout(); } catch { /* ignore */ }
      bridge.disconnect();
      set({ authenticated: false, tasks: [], rawTasks: [], progressMap: {}, hasLoadedTasks: false });
    },

    initBridge: () => {
      const unsubs = [
        bridge.onStatus((connection) => {
          set({ connection });
          if (connection === "connected") {
            bridge.query<Record<string, SettingRange>>("settingRanges").then((r) => r && set({ settingRanges: r })).catch(() => {});
            bridge.query<Record<string, PackDiscoveryEntry>>("packUis").then((p) => p && set({ packs: p })).catch(() => {});
            bridge.query<PeerLinkState>("peerLinkStatus").then((p) => p && set({ peerLink: p })).catch(() => {});
          }
        }),
        bridge.observe<TaskUiState[]>("tasks", (raw) => {
          const list = Array.isArray(raw) ? raw : [];
          set({ rawTasks: list, tasks: mergeTasks(list, get().progressMap, get().tasks), hasLoadedTasks: true });
        }),
        bridge.observe<Record<string, TaskUiState>>("taskProgress", (map) => {
          const m = map && typeof map === "object" ? map : {};
          set({ progressMap: m, tasks: mergeTasks(get().rawTasks, m, get().tasks) });
        }),
        bridge.observe<Settings>("settings", (settings) => settings && set({ settings })),
        bridge.observe<CategoryState>("categoryState", (c) =>
          c && set({ categories: { isEnabled: Boolean(c.isEnabled), categories: Array.isArray(c.categories) ? c.categories : [] } })
        ),
        bridge.observe<DraftProjection>("draftState", (d) =>
          d && set({ draft: { items: Array.isArray(d.items) ? d.items : [], outputFolder: d.outputFolder || "", subworkerCount: d.subworkerCount || 8 } })
        ),
        bridge.observe<Record<string, PackDiscoveryEntry>>("packs", (packs) => packs && set({ packs })),
        bridge.observe<NameConflict | null>("nameConflict", (nameConflict) => set({ nameConflict: nameConflict || null })),
        bridge.observe<Aria2RpcState | null>("aria2Rpc", (aria2Rpc) => set({ aria2Rpc: aria2Rpc || null })),
        bridge.observe<PeerLinkState | null>("peerLink", (peerLink) => set({ peerLink: peerLink || null })),
        bridge.observe<PeerPairRequest | null>("peerPairRequest", (peerPairRequest) => set({ peerPairRequest: peerPairRequest || null })),
        bridge.observe<UpdateStatus | null>("update", (update) => set({ update: update || null })),
        bridge.observeEvent<NoticeEvent>("notice", (n) => {
          if (!n) return;
          if (n.kind === "draftTaken") {
            set({ draftModalOpen: true, activeTab: "tasks" });
            get().showSnackbar(`已接管 ${n.count ?? 1} 个新下载链接，请确认`);
            return;
          }
          const detail = formatTaskError(n as { message?: string; params?: Record<string, unknown> });
          const msg = (() => {
            switch (n.kind) {
              case "taskCompleted": return `下载完成：${n.name ?? ""}`;
              case "taskFailed": return `下载失败：${n.name ?? ""}${detail ? `（${detail}）` : ""}`;
              case "taskEditFailed": return `修改任务失败：${n.name ?? ""}${detail ? `（${detail}）` : ""}`;
              case "diskSpace": return `磁盘空间不足（可用 ${formatSize(n.free ?? 0)}，需要 ${formatSize(n.needed ?? 0)}）`;
              case "overwriteFailed": return `覆盖同名文件失败：${n.name ?? ""}`;
              case "parseFailed": return `链接解析失败：${n.url ?? ""}${detail ? `（${detail}）` : ""}`;
              case "restartRequired": return "部分设置需要重启应用后生效";
              case "checksumCompleted": return `校验计算完成：${n.name ?? ""}`;
              case "checksumFailed": return `校验计算失败：${n.name ?? ""}`;
              default: return detail || n.kind || "";
            }
          })();
          if (msg) get().showSnackbar(msg, n.action);
        }),
      ];
      let cancelled = false;
      const paramPlatform = new URLSearchParams(window.location.search).get("platform");
      const overridePlatform: PlatformKind | null = paramPlatform === "docker" || paramPlatform === "fnos" ? paramPlatform : null;

      bridge.fetchHealth()
        .then((h) => {
          if (cancelled) return;
          const platform: PlatformKind = overridePlatform ?? (h?.platform === "docker" ? "docker" : "fnos");
          const uiMode: UiMode = overridePlatform
            ? (overridePlatform === "docker" ? "standalone" : "iframe")
            : (h?.uiMode === "standalone" || platform === "docker" ? "standalone" : "iframe");
          const authRequired = Boolean(h?.authRequired);
          const authenticated = authRequired ? Boolean(h?.authenticated) : true;
          const version = typeof h?.version === "string" ? h.version : "";
          set({ platform, uiMode, authRequired, authenticated, healthReady: true, version });
          if (authenticated) bridge.connect();
        })
        .catch(() => {
          if (cancelled) return;
          const platform: PlatformKind = overridePlatform ?? "fnos";
          const uiMode: UiMode = platform === "docker" ? "standalone" : "iframe";
          set({ platform, uiMode, authRequired: false, authenticated: true, healthReady: true });
          bridge.connect();
        });

      return () => { cancelled = true; unsubs.forEach((u) => u()); bridge.disconnect(); };
    },
  };
});
