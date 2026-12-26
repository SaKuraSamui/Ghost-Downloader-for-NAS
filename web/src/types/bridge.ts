export type TaskStatus = "RUNNING" | "WAITING" | "PAUSED" | "COMPLETED" | "FAILED";
export type ThemeMode = "system" | "light" | "dark";
export type LanguageCode = "zh-CN" | "zh-TW" | "en" | "ja";
export type SortField = "created" | "name" | "size" | "progress" | "speed";
export type ConnectionStatus = "connecting" | "connected" | "reconnecting" | "disconnected";
export type PlatformKind = "fnos" | "docker";
export type UiMode = "iframe" | "standalone";

export interface HealthInfo {
  platform?: PlatformKind;
  uiMode?: UiMode;
  authRequired?: boolean;
  authenticated?: boolean;
  version?: string;
  engineReady?: boolean;
}

export interface TaskError { message: string; params?: Record<string, string>; }

export interface TaskUiState {
  id: string; packId: string; canPause: boolean; canEdit: boolean; categoryId: string;
  outputPath: string; outputFolder: string; hasOutputFile: boolean; isOutputFolder: boolean;
  isFileMissing: boolean; selectedFileCount: number; name: string; url: string;
  progress: number; speed: number; received: number; status: TaskStatus | string;
  fileSize: number; fileCount: number; createdAt: number; completedAt: number;
  queueOrder?: number | null; error?: TaskError | null;
  progressMode: "determinate" | "indeterminate" | "hidden" | string;
  statusText: string; uploadSpeed?: number; secondarySpeed?: number; canFinish?: boolean; canStop?: boolean; canSeed: boolean;
  isSeeding: boolean; fileSelectKind: string; canSelectFiles: boolean;
  packFields: Record<string, unknown>; packDetail?: Record<string, unknown>; checksums: Record<string, string>;
  checksumProgress?: number | null;
}

export interface TaskFile {
  index: number; categoryId: string; path: string; groups: string[]; size: number;
  isSelected: boolean; isCompleted: boolean; progress: number;
  startTime?: number | null; endTime?: number | null;
}

export interface TaskDetail extends TaskUiState { canRename: boolean; files: TaskFile[]; }
export interface Category { categoryId: string; name: string; icon: string; folder: string; extensions?: string[]; }
export interface CategoryState { isEnabled: boolean; categories: Category[]; }

export interface DraftFile {
  index: number; path: string; groups: string[]; size: number; isSelected: boolean; categoryId: string;
}
export interface DraftOption { key: string; label: string; params?: Record<string, string>; }
export interface DraftItem {
  url: string; isParsing: boolean; name: string; categoryChoice?: string | null;
  categoryId: string; outputFolder: string; fileSize: number; files: DraftFile[];
  error?: TaskError | null; canRenameFiles: boolean; canEdit: boolean;
  packId: string; packFields: Record<string, unknown>;
}
export interface DraftProjection { items: DraftItem[]; outputFolder: string; subworkerCount: number; }

export interface Settings extends Record<string, unknown> {
  downloadFolder: string; maxTaskNum: number; nameConflict: string; shouldRemoveMissingTasks: boolean;
  preBlockNum: number; autoSpeedUp: boolean; maxReassignSize: number; shouldPreserveLastModified: boolean;
  shouldUseSystemDns: boolean; isSpeedLimitEnabled: boolean;
  speedLimitation: number; shouldDeleteFilesOnRemove: boolean; shouldVerifySsl: boolean;
  proxyServer: string; recentCustomProxy: string; isAria2RpcEnabled: boolean; aria2RpcPort: number;
  aria2RpcToken: string; aria2RpcEmulateFingerprint: boolean;
  isPeerLinkEnabled?: boolean; peerLinkPort?: number; peerLinkToken?: string;
  isCategoryEnabled: boolean; hasCompletedOobe: boolean; shouldCheckUpdateAtStartup: boolean;
}

export interface SettingRange { min: number; max: number; }
export interface NameConflict {
  taskId: string; name: string; isFolder?: boolean;
  existingSize?: number; modifiedAt?: number; newSize?: number; restCount?: number;
}
export interface NoticeEvent {
  kind?: string; level?: "info" | "success" | "warning" | "error";
  title?: string; message?: string; action?: string; destination?: string;
  taskId?: string; name?: string; free?: number; needed?: number; url?: string; count?: number; version?: string;
}
export interface Aria2RpcState { status: string; port?: number; error?: TaskError | null; }
export interface PeerLinkClient { id: string; clientName: string; address: string; connectedAt: number; }
export interface PeerLinkState { enabled: boolean; port: number; token: string; connectedPeers: PeerLinkClient[]; }
export interface PeerPairRequest { id: string; clientName: string; version: string; address: string; }
export interface UpdateStatus {
  state: string;
  version?: string;
  currentVersion?: string;
  latestVersion?: string;
  progress?: number;
  canSelfUpdate?: boolean;
  releaseUrl?: string;
  upgradeCommand?: string;
  offlineUrl?: string;
  error?: TaskError | string | null;
  ignoredVersion?: string;
}
export interface ReleaseNotes {
  version: string;
  publishedAt?: string;
  body?: string;
  releaseUrl?: string;
  prerelease?: boolean;
}

export interface PackSchemaField {
  key: string; type: "boolean" | "number" | "string" | "select" | "secret" | "multiline";
  label: string; description?: string; unit?: string; min?: number; max?: number;
  options?: Array<{ value: string; label: string }>;
}
export interface PackDiscoveryEntry {
  packId: string; name?: string; version?: string; description?: string;
  configClass?: string; uiClass?: string; enabled?: boolean; schema?: PackSchemaField[];
}
export interface RuntimeInfo {
  id: string; name: string; version?: string; installed: boolean;
  path?: string; status?: string; canInstall?: boolean;
}

export interface NasFsRoot {
  path: string; name?: string; label?: string; source?: "share" | "authorized" | "mount";
  isDefault?: boolean; exists?: boolean; writable?: boolean;
  freeBytes?: number | null; totalBytes?: number | null;
}
export interface NasFsRootsResponse { roots: NasFsRoot[]; defaultRoot?: string; defaultFolder?: string; }
export interface NasFsEntry {
  name: string; path: string; isDir: boolean; size?: number; mtime?: number; modifiedAt?: number;
}
export interface NasFsListResponse {
  path: string; parent?: string | null; roots?: NasFsRoot[]; defaultRoot?: string;
  writable?: boolean; entries: NasFsEntry[]; freeBytes?: number | null; totalBytes?: number | null;
}
