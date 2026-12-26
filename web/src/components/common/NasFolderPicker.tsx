import { useEffect, useState } from "react";
import { bridge, NasFsError } from "../../bridge/client";
import { useAppStore } from "../../bridge/store";
import { translate } from "../../i18n";
import type { LanguageCode, NasFsListResponse, NasFsRoot } from "../../types/bridge";
import { formatSize } from "../../utils/format";
import { Dialog } from "../md3/Dialog";
import { Button, IconButton } from "../md3/Button";
import { Icon } from "../md3/Icon";
import { Chip } from "../md3/Chip";
import { TextField } from "../md3/TextField";

export interface NasFolderPickerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  initialPath?: string;
  onSelect: (path: string) => void;
}

const FNOS_ERROR_TEXT: Record<string, string> = {
  PERMISSION_DENIED: "当前目录没有访问权限，请检查飞牛应用文件夹权限或切回默认共享目录。",
  READ_ONLY_DIR: "当前目录仅有只读权限，无法写入下载文件或新建文件夹。请在飞牛系统设置中勾选「读写权限」或切回默认共享目录。",
  PATH_NOT_FOUND: "目录不存在或外接存储已离线，请切回默认共享目录。",
};
const DOCKER_ERROR_TEXT: Record<string, string> = {
  PERMISSION_DENIED: "当前目录没有访问权限，请检查 Docker 卷挂载权限（PUID/PGID）或 GD_DOWNLOAD_ROOTS 配置。",
  READ_ONLY_DIR: "当前目录仅有只读权限，无法写入下载文件或新建文件夹。请检查 Docker 卷挂载权限或切回默认挂载目录。",
  PATH_NOT_FOUND: "目录不存在，请检查 Docker 卷挂载配置或切回默认挂载目录。",
};

const isUnder = (path: string, root: string) => path === root || path.startsWith(`${root}/`);

function RootGroup({ title, hint, roots, isShare, currentPath, language, onSelect }: {
  title: string; hint?: string; roots: NasFsRoot[]; isShare: boolean; currentPath: string; language: LanguageCode; onSelect: (path: string) => void;
}) {
  if (!roots.length) return null;
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between px-1">
        <span className="text-xs font-semibold text-[var(--md-sys-color-primary)]">{title}</span>
        {hint && <span className="text-[11px] text-[var(--md-sys-color-on-surface-variant)]">{hint}</span>}
      </div>
      <div className="flex flex-col gap-1.5">
        {roots.map((root) => {
          const selected = Boolean(currentPath && isUnder(currentPath, root.path));
          const offline = !isShare && root.exists === false;
          const readOnly = !isShare && !offline && root.writable === false;
          const [badgeText, badgeCls] = isShare
            ? ["默认可写", "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"]
            : offline
              ? ["离线", "bg-[var(--md-sys-color-error-container)] text-[var(--md-sys-color-on-error-container)]"]
              : readOnly
                ? ["只读", "bg-amber-500/15 text-amber-700 dark:text-amber-300"]
                : ["可写", "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300"];
          return (
            <button
              key={root.path}
              type="button"
              disabled={offline}
              onClick={() => !offline && onSelect(root.path)}
              className={`flex items-center justify-between gap-2 px-3 py-2.5 rounded-[14px] text-left transition-colors ${
                offline ? "opacity-55 cursor-not-allowed bg-[var(--md-sys-color-surface)]"
                  : selected ? "cursor-pointer bg-[var(--md-sys-color-secondary-container)] text-[var(--md-sys-color-on-secondary-container)]"
                  : "cursor-pointer bg-[var(--md-sys-color-surface)] hover:bg-[var(--md-sys-color-surface-container)]"
              }`}
            >
              <div className="flex items-center gap-2.5 min-w-0 flex-1">
                <Icon name={isShare ? "folder" : "folder_open"} size={18} className={isShare ? "text-[var(--md-sys-color-primary)]" : "text-[var(--md-sys-color-on-surface-variant)]"} />
                <div className="min-w-0">
                  <div className="text-xs font-medium truncate">{root.label || root.name || (isShare ? "默认下载目录" : root.path)}</div>
                  <div className="text-[11px] font-mono opacity-75 truncate">{root.path}</div>
                </div>
              </div>
              <div className="flex items-center gap-1.5 shrink-0">
                {!offline && typeof root.freeBytes === "number" && root.freeBytes > 0 && (
                  <span className="text-[11px] opacity-80">{translate(language, "freeSpace")} {formatSize(root.freeBytes)}</span>
                )}
                <span className={`px-2 py-0.5 rounded-full text-[10px] font-medium ${badgeCls}`}>{badgeText}</span>
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function NasFolderPicker({ open, onOpenChange, initialPath, onSelect }: NasFolderPickerProps) {
  const platform = useAppStore((s) => s.platform);
  const language = useAppStore((s) => s.language);
  const recentFolders = useAppStore((s) => s.recentFolders);
  const addRecentFolder = useAppStore((s) => s.addRecentFolder);
  const showSnackbar = useAppStore((s) => s.showSnackbar);

  const [roots, setRoots] = useState<NasFsRoot[]>([]);
  const [defaultRoot, setDefaultRoot] = useState("");
  const [data, setData] = useState<NasFsListResponse | null>(null);
  const [currentPath, setCurrentPath] = useState(initialPath || "");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<{ code?: string; message: string } | null>(null);
  const [creating, setCreating] = useState(false);
  const [newFolderName, setNewFolderName] = useState("");
  const [usbTipsOpen, setUsbTipsOpen] = useState(false);

  const handleFsError = (err: unknown, toastFallback = false) => {
    if (err instanceof NasFsError) {
      if (err.defaultRoot) setDefaultRoot(err.defaultRoot);
      setError({ code: err.code, message: err.message });
    } else {
      const msg = err instanceof Error ? err.message : String(err);
      if (toastFallback) showSnackbar(msg);
      else setError({ message: msg });
    }
  };

  const loadDir = async (target?: string) => {
    setLoading(true);
    setError(null);
    try {
      const res = await bridge.listNasFs(target || undefined, true);
      setData(res);
      setCurrentPath(res.path);
      if (res.defaultRoot) setDefaultRoot(res.defaultRoot);
      if (res.roots?.length) setRoots((prev) => (prev.length ? prev : res.roots!));
    } catch (err) {
      handleFsError(err);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (!open) return;
    setCreating(false);
    setNewFolderName("");
    setUsbTipsOpen(false);
    bridge.getNasRoots().then((res) => {
      const list = Array.isArray(res.roots) ? res.roots : [];
      setRoots(list);
      const fallback = res.defaultRoot || res.defaultFolder || list.find((r) => r.isDefault)?.path || list.find((r) => r.source === "share" && r.writable !== false)?.path || list[0]?.path;
      if (fallback) setDefaultRoot(fallback);
    }).catch(() => {});
    loadDir(initialPath);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, initialPath]);

  const isDocker = platform === "docker";
  const errorMap = isDocker ? DOCKER_ERROR_TEXT : FNOS_ERROR_TEXT;
  const effectiveRoots = roots.length ? roots : data?.roots ?? [];
  const activeRoot = effectiveRoots.find((r) => currentPath && isUnder(currentPath, r.path));
  const isCurrentWritable = !error && data?.writable !== false && activeRoot?.writable !== false && activeRoot?.exists !== false;
  const emptyMsg = loading ? "加载目录中…" : error ? (isDocker ? "请从上方切换至其他 Docker 挂载目录" : "请从上方切换至其他已授权目录或默认共享目录") : !data?.entries.length ? "当前目录下无子文件夹" : null;

  const handleCreateFolder = async () => {
    const name = newFolderName.trim();
    if (!name || !currentPath) return;
    try {
      const created = await bridge.mkdirNasFs(currentPath, name);
      setCreating(false);
      setNewFolderName("");
      await loadDir(created);
    } catch (err) {
      handleFsError(err, true);
    }
  };

  const handleConfirm = () => {
    if (!currentPath || !isCurrentWritable) return;
    addRecentFolder(currentPath);
    onSelect(currentPath);
    onOpenChange(false);
  };

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={translate(language, "nasFolderTitle")}
      maxWidthClass="max-w-[580px]"
      mobileBottomSheet
      footer={
        <>
          <Button variant="text" onClick={() => onOpenChange(false)}>{translate(language, "actionCancel")}</Button>
          <Button variant="filled" onClick={handleConfirm} disabled={!currentPath || !isCurrentWritable}>{isCurrentWritable ? "选择此目录" : "当前目录不可写"}</Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        {platform === "docker" ? (
          <RootGroup title="Docker 挂载目录" hint="通过容器卷映射可见" roots={effectiveRoots} isShare={false} currentPath={currentPath} language={language} onSelect={loadDir} />
        ) : (
          <>
            <RootGroup title="应用默认共享目录" hint="开箱可用 · 文件管理可见" roots={effectiveRoots.filter((r) => !r.source || r.source === "share")} isShare currentPath={currentPath} language={language} onSelect={loadDir} />
            <RootGroup title="已授权的 NAS 文件夹" roots={effectiveRoots.filter((r) => r.source === "authorized")} isShare={false} currentPath={currentPath} language={language} onSelect={loadDir} />
          </>
        )}

        {recentFolders.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-xs text-[var(--md-sys-color-on-surface-variant)] mr-1">最近:</span>
            {recentFolders.slice(0, 4).map((f) => <Chip key={f} label={f.split("/").filter(Boolean).pop() || f} onClick={() => loadDir(f)} />)}
          </div>
        )}

        <div className="flex items-center gap-1.5 rounded-[12px] bg-[var(--md-sys-color-surface-container-low)] px-3 py-2">
          <IconButton size="sm" label="上级目录" disabled={!data?.parent || loading} onClick={() => data?.parent && loadDir(data.parent)}><Icon name="arrow_up" size={18} /></IconButton>
          <span className="flex-1 text-xs font-mono truncate text-[var(--md-sys-color-on-surface)]">{currentPath || "/"}</span>
          <IconButton size="sm" label={translate(language, "newFolder")} disabled={!isCurrentWritable || loading} onClick={() => setCreating((v) => !v)}><Icon name="create_new_folder" size={18} /></IconButton>
          <IconButton size="sm" label={translate(language, "actionRefresh")} onClick={() => loadDir(currentPath)}><Icon name="refresh" size={18} /></IconButton>
        </div>

        {(error || !isCurrentWritable) && (
          <div className="rounded-[14px] bg-[var(--md-sys-color-error-container)] text-[var(--md-sys-color-on-error-container)] p-3 text-xs space-y-2">
            <div className="flex items-start gap-2">
              <Icon name="warning" size={16} className="mt-0.5 shrink-0" />
              <span className="leading-relaxed">
                {error ? (error.code && errorMap[error.code]) || error.message : (isDocker ? "当前目录为只读权限，仅支持浏览，无法保存下载文件。请检查 Docker 卷挂载权限或切回默认挂载目录。" : "当前目录为只读权限，仅支持浏览，无法保存下载文件。请在飞牛文件夹权限中勾选「读写权限」或切回默认共享目录。")}
              </span>
            </div>
            {defaultRoot && defaultRoot !== currentPath && (
              <div className="flex justify-end"><Button size="sm" variant="tonal" onClick={() => loadDir(defaultRoot)}>{isDocker ? "一键切回默认挂载目录" : "一键切回默认共享目录"}</Button></div>
            )}
          </div>
        )}

        {creating && isCurrentWritable && (
          <div className="flex items-center gap-2">
            <TextField className="flex-1" value={newFolderName} onChange={(e) => setNewFolderName(e.target.value)} placeholder={translate(language, "folderNamePlaceholder")} onKeyDown={(e) => e.key === "Enter" && handleCreateFolder()} autoFocus />
            <Button size="sm" variant="tonal" onClick={handleCreateFolder}>{translate(language, "actionConfirm")}</Button>
          </div>
        )}

        <div className="min-h-[170px] max-h-[240px] overflow-y-auto rounded-[16px] bg-[var(--md-sys-color-surface)] border border-[var(--md-sys-color-outline-variant)]/60 p-1.5">
          {emptyMsg ? (
            <div className={`h-[160px] flex items-center justify-center text-[var(--md-sys-color-on-surface-variant)] px-4 text-center ${error ? "text-xs" : "text-sm"}`}>{emptyMsg}</div>
          ) : (
            <div className="flex flex-col gap-0.5">
              {data!.entries.filter((e) => e.isDir).map((entry) => (
                <button key={entry.path} type="button" onClick={() => loadDir(entry.path)} className="flex items-center gap-3 px-3 py-2.5 rounded-[12px] text-left hover:bg-[var(--md-sys-color-surface-container)] transition-colors cursor-pointer">
                  <Icon name="folder" size={20} className="text-[var(--md-sys-color-primary)]" />
                  <span className="flex-1 text-sm truncate">{entry.name}</span>
                  <Icon name="chevron_right" size={18} className="text-[var(--md-sys-color-on-surface-variant)]" />
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-[16px] bg-[var(--md-sys-color-surface-container-low)] p-3 text-xs text-[var(--md-sys-color-on-surface-variant)] space-y-2">
          {platform === "docker" ? (
            <div className="flex items-start gap-2 leading-relaxed">
              <Icon name="info" size={16} className="text-[var(--md-sys-color-primary)] mt-0.5 shrink-0" />
              <span>
                想保存到其他宿主机或 NAS 目录？请在 <strong className="text-[var(--md-sys-color-on-surface)] font-medium">docker-compose.yml</strong> 或容器设置中添加卷映射，并在环境变量 <strong className="text-[var(--md-sys-color-on-surface)] font-medium">GD_DOWNLOAD_ROOTS</strong> 中追加对应容器路径后重启容器即可。
              </span>
            </div>
          ) : (
            <>
              <div className="flex items-start gap-2 leading-relaxed">
                <Icon name="info" size={16} className="text-[var(--md-sys-color-primary)] mt-0.5 shrink-0" />
                <span>
                  想保存到其他共享文件夹或外接硬盘？前往 <strong className="text-[var(--md-sys-color-on-surface)] font-medium">飞牛桌面 → 系统设置 → 应用 → Ghost Downloader → 文件夹权限</strong> 勾选<strong className="text-[var(--md-sys-color-on-surface)] font-medium">读写权限</strong>，保存并重启应用即可。
                </span>
              </div>
              <button type="button" onClick={() => setUsbTipsOpen((v) => !v)} className="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--md-sys-color-primary)] cursor-pointer hover:underline pl-6">
                <Icon name={usbTipsOpen ? "chevron_down" : "chevron_right"} size={14} /><span>外接硬盘授权小贴士</span>
              </button>
              {usbTipsOpen && (
                <div className="pl-6 text-[11px] leading-relaxed text-[var(--md-sys-color-on-surface-variant)]">
                  外接 USB / 移动硬盘需先在飞牛「文件管理 → 设置」中将外接存储设为「所有账号可见」，然后再前往应用「文件夹权限」勾选该目录的读写权限并重启应用。
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </Dialog>
  );
}
