import { useState, type MouseEvent } from "react";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { bridge } from "../../bridge/client";
import type { Category, TaskUiState } from "../../types/bridge";
import { useAppStore } from "../../bridge/store";
import { translate } from "../../i18n";
import { getPackUi } from "../../packs/registry";
import { copyToClipboard } from "../../utils/clipboard";
import { estimateRemaining, formatSizeProgress, formatSpeed, formatTaskError, formatTimestamp } from "../../utils/format";
import { Dialog } from "../md3/Dialog";
import { Icon, type IconName } from "../md3/Icon";
import { Button, IconButton } from "../md3/Button";
import { WavyProgress } from "../md3/WavyProgress";

export interface TaskCardProps {
  task: TaskUiState;
  category?: Category;
  isCategoryEnabled: boolean;
  isSelecting: boolean;
  isSelected: boolean;
  onSelectClick: (e: MouseEvent) => void;
  onOpenDetail: () => void;
  onRequestDelete: () => void;
  onRequestChecksum: () => void;
}

function fileIcon(name: string): IconName {
  const s = name.toLowerCase();
  if (/\.(mp4|mkv|avi|mov|webm|flv|ts)$/.test(s)) return "video";
  if (/\.(mp3|flac|wav|aac|ogg|m4a)$/.test(s)) return "audio";
  if (/\.(zip|rar|7z|tar|gz|xz|bz2)$/.test(s)) return "archive";
  if (/\.(png|jpg|jpeg|webp|gif|svg)$/.test(s)) return "image";
  if (/\.(iso|img|dmg)$/.test(s)) return "disc";
  return "file";
}

export function TaskCard({
  task, category, isCategoryEnabled, isSelecting, isSelected, onSelectClick, onOpenDetail, onRequestDelete, onRequestChecksum,
}: TaskCardProps) {
  const { language, showSnackbar } = useAppStore();
  const [playingVideo, setPlayingVideo] = useState(false);
  const packUi = getPackUi(task.packId);
  const run = (method: string, ...args: unknown[]) =>
    bridge.invoke(method, ...args).catch((e) => showSnackbar(e instanceof Error ? e.message : String(e)));
  const copy = (text: string) => copyToClipboard(text).then((ok) => ok && showSnackbar(translate(language, "copied")));
  const downloadLocal = () => {
    const a = document.createElement("a");
    a.href = bridge.getNasDownloadUrl(task.outputPath);
    a.download = task.name;
    a.click();
  };
  const isRunning = task.status === "RUNNING";
  const isWaiting = task.status === "WAITING";
  const isFailed = task.status === "FAILED";
  const isCompleted = task.status === "COMPLETED";
  const isActive = isRunning || isWaiting;
  const canDownloadLocal = isCompleted && task.hasOutputFile && !task.isOutputFolder && !task.isFileMissing;
  const canStreamVideo = canDownloadLocal && /\.(mp4|mkv|webm|mov|m4v|ogv)$/i.test(task.name || "");

  const leadingStyle = isFailed
    ? "bg-[var(--md-sys-color-error-container)] text-[var(--md-sys-color-error)]"
    : isCompleted
      ? "bg-[var(--md-sys-color-secondary-container)] text-[var(--md-sys-color-on-secondary-container)]"
      : "bg-[var(--md-sys-color-primary-container)] text-[var(--md-sys-color-on-primary-container)]";

  const statusPrimary = task.checksumProgress != null
    ? `校验中 ${task.checksumProgress}%`
    : isFailed ? (formatTaskError(task.error) || translate(language, "statusFailed"))
    : isCompleted ? (task.isFileMissing ? translate(language, "statusMissing") : task.completedAt ? `${translate(language, "statusCompleted")} · ${formatTimestamp(task.completedAt)}` : translate(language, "statusCompleted"))
    : isRunning ? translate(language, "statusRunning")
    : task.statusText || translate(language, isWaiting ? "statusWaiting" : "statusPaused");

  const eta = isRunning ? estimateRemaining(task.received, task.fileSize, task.speed) : null;
  const upSpeed = task.uploadSpeed ?? task.secondarySpeed ?? 0;
  const canFinish = Boolean(task.canFinish ?? task.canStop);
  const desktopStatus = isRunning
    ? [task.speed > 0 && formatSpeed(task.speed), eta && `${translate(language, "remaining")} ${eta}`, formatSizeProgress(task.received, task.fileSize), upSpeed > 0 && `↑ ${formatSpeed(upSpeed)}`].filter(Boolean).join(" · ")
    : `${statusPrimary} · ${formatSizeProgress(task.received || task.fileSize, task.fileSize)}${upSpeed > 0 ? ` · ↑ ${formatSpeed(upSpeed)}` : ""}`;

  const showProgress = task.checksumProgress != null || (!isCompleted && !isFailed && task.progressMode !== "hidden");
  const isIndeterminate = task.checksumProgress == null && (task.progressMode === "indeterminate" || (isWaiting && task.progress <= 0));

  const mainAction = canFinish
    ? { icon: "stop" as IconName, label: translate(language, "actionStop"), run: () => run("finishTask", task.id) }
    : isActive ? { icon: "pause" as IconName, label: translate(language, "actionPause"), run: () => run("pause", task.id) }
    : isFailed ? { icon: "refresh" as IconName, label: translate(language, "actionRetry"), run: () => run("resume", task.id) }
    : task.isSeeding ? { icon: "pause" as IconName, label: "停止做种", run: () => run("stopSeeding", task.id) }
    : isCompleted && task.canSeed && !task.isFileMissing ? { icon: "play" as IconName, label: "开始做种", run: () => run("startSeeding", task.id) }
    : canDownloadLocal ? { icon: "download" as IconName, label: translate(language, "actionDownloadFile"), run: downloadLocal }
    : isCompleted ? { icon: "folder_open" as IconName, label: translate(language, "actionCopyPath"), run: () => copy(task.outputPath || task.outputFolder) }
    : { icon: "play" as IconName, label: translate(language, "actionResume"), run: () => run("resume", task.id) };

  const leadingBtn = (
    <button
      type="button"
      onClick={(e) => { e.stopPropagation(); onSelectClick(e); }}
      aria-label={isSelected ? "Deselect" : "Select"}
      className={`w-11 h-11 rounded-[14px] flex items-center justify-center shrink-0 transition-colors cursor-pointer ${
        isSelecting
          ? isSelected ? "bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)]" : "border-2 border-[var(--md-sys-color-outline)] text-transparent"
          : leadingStyle
      }`}
    >
      <Icon name={isSelecting ? "check" : isCompleted ? "check" : isFailed ? "error" : fileIcon(task.name)} size={isSelecting ? 20 : 22} />
    </button>
  );

  const badges = (
    <>
      {isCategoryEnabled && category && (
        <span className="px-2 py-0.5 rounded-[6px] text-[11px] font-medium bg-[var(--md-sys-color-tertiary-container)] text-[var(--md-sys-color-on-tertiary-container)] shrink-0">{category.name}</span>
      )}
      {task.fileCount > 1 && (
        <span className="px-1.5 py-0.5 rounded-[6px] text-[11px] bg-[var(--md-sys-color-surface-container-high)] text-[var(--md-sys-color-on-surface-variant)] shrink-0">
          {task.selectedFileCount || task.fileCount}/{task.fileCount}
        </span>
      )}
    </>
  );

  const packExtraNode = !isSelecting && packUi?.taskExtra && task.packFields && Object.keys(task.packFields).length > 0 && (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 mt-1">{packUi.taskExtra(task.packFields)}</div>
  );

  const menuItems: Array<{ icon: IconName; label: string; onSelect: () => void; danger?: boolean; sep?: boolean }> = [
    ...(canStreamVideo ? [{ icon: "play" as IconName, label: "在线播放", onSelect: () => setPlayingVideo(true) }] : []),
    { icon: "info", label: "查看详情", onSelect: onOpenDetail },
    { icon: "link", label: translate(language, "actionCopyUrl"), onSelect: () => copy(task.url) },
    { icon: "folder_open", label: translate(language, "actionCopyPath"), onSelect: () => copy(task.outputPath || task.outputFolder) },
    ...(canDownloadLocal ? [{ icon: "download" as IconName, label: translate(language, "actionDownloadFile"), onSelect: downloadLocal }] : []),
    ...(task.hasOutputFile && !task.isOutputFolder ? [{ icon: "fingerprint" as IconName, label: translate(language, "actionChecksum"), onSelect: onRequestChecksum }] : []),
    ...(task.status === "WAITING" || task.status === "PAUSED" ? [{ icon: "vertical_align_top" as IconName, label: translate(language, "actionMoveToFront"), onSelect: () => run("moveToFront", [task.id]) }] : []),
    { icon: "refresh", label: translate(language, "actionRedownload"), onSelect: () => run("redownload", task.id) },
    { icon: "delete", label: translate(language, "actionDelete"), onSelect: onRequestDelete, danger: true, sep: true },
  ];

  const moreMenu = (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <IconButton label="More" size="md"><Icon name="more_vert" size={20} /></IconButton>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content align="end" sideOffset={4} className="z-50 min-w-[184px] rounded-[16px] bg-[var(--md-sys-color-surface-container-high)] p-1.5 shadow-[var(--md-sys-elevation-3)] border border-[var(--md-sys-color-outline-variant)]/40 text-sm">
          {menuItems.map((m) => (
            <div key={m.label}>
              {m.sep && <DropdownMenu.Separator className="my-1 h-px bg-[var(--md-sys-color-outline-variant)]/50" />}
              <DropdownMenu.Item onSelect={m.onSelect} className={`flex items-center gap-2.5 px-3 py-2.5 rounded-[10px] outline-none cursor-pointer transition-colors ${m.danger ? "text-[var(--md-sys-color-error)] hover:bg-[var(--md-sys-color-error-container)]/40" : "text-[var(--md-sys-color-on-surface)] hover:bg-[var(--md-sys-color-surface-container-highest)]"}`}>
                <Icon name={m.icon} size={17} /><span>{m.label}</span>
              </DropdownMenu.Item>
            </div>
          ))}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );

  return (
    <div
      onClick={(e) => (isSelecting || e.shiftKey || e.ctrlKey || e.metaKey ? onSelectClick(e) : onOpenDetail())}
      className={`group rounded-[20px] transition-colors duration-150 cursor-pointer select-none ${isSelected ? "bg-[var(--md-sys-color-secondary-container)]" : "bg-[var(--md-sys-color-surface-container-low)] hover:bg-[var(--md-sys-color-surface-container)]"}`}
    >
      {/* Mobile Android MD3 Expressive Card (<768px) */}
      <div className="md:hidden p-4 space-y-2.5">
        <div className="flex items-start gap-3">
          {leadingBtn}
          <div className="flex-1 min-w-0">
            <span className="text-[15px] font-medium text-[var(--md-sys-color-on-surface)] line-clamp-2 leading-snug break-all">{task.name || task.url || task.id}</span>
            <div className="flex items-center justify-between gap-2 mt-1 text-xs tabular-nums">
              <span className={`truncate ${isFailed ? "text-[var(--md-sys-color-error)]" : "text-[var(--md-sys-color-on-surface-variant)]"}`}>{statusPrimary}</span>
              {isRunning && (
                <div className="flex items-center gap-2 shrink-0 text-[var(--md-sys-color-primary)] font-medium">
                  {task.speed > 0 && <span>{formatSpeed(task.speed)}</span>}
                  {task.progress > 0 && <span>{Math.round(task.progress)}%</span>}
                </div>
              )}
            </div>
          </div>
        </div>
        {showProgress && <WavyProgress progress={task.checksumProgress ?? task.progress} status={task.checksumProgress != null ? "RUNNING" : task.status} indeterminate={isIndeterminate} />}
        <div className="flex items-center justify-between gap-2 text-xs text-[var(--md-sys-color-on-surface-variant)] tabular-nums">
          <span className="truncate">{formatSizeProgress(task.received, task.fileSize)}{eta ? ` · ${translate(language, "remaining")} ${eta}` : ""}{upSpeed > 0 ? ` · ↑ ${formatSpeed(upSpeed)}` : ""}</span>
          <div className="flex items-center gap-1.5 shrink-0">{badges}</div>
        </div>
        {packExtraNode}
        {!isSelecting && (
          <div className="flex items-center justify-between gap-2 pt-1" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center gap-2">
              <Button variant="tonal" size="md" icon={<Icon name={mainAction.icon} size={18} />} onClick={mainAction.run} className="min-h-[40px]">{mainAction.label}</Button>
              {canStreamVideo && <Button variant="outlined" size="md" icon={<Icon name="play" size={18} />} onClick={() => setPlayingVideo(true)} className="min-h-[40px]">在线播放</Button>}
            </div>
            {moreMenu}
          </div>
        )}
      </div>

      {/* Desktop Horizontal Card (>=768px) */}
      <div className="hidden md:flex items-center gap-3.5 px-4 py-3">
        {leadingBtn}
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 min-w-0">
            <span className="text-sm font-medium text-[var(--md-sys-color-on-surface)] truncate">{task.name || task.url || task.id}</span>
            {badges}
          </div>
          <div className={`text-xs truncate mt-0.5 tabular-nums ${isFailed ? "text-[var(--md-sys-color-error)]" : "text-[var(--md-sys-color-on-surface-variant)]"}`}>{desktopStatus}</div>
          {showProgress && <WavyProgress className="mt-2" progress={task.checksumProgress ?? task.progress} status={task.checksumProgress != null ? "RUNNING" : task.status} indeterminate={isIndeterminate} />}
          {packExtraNode}
        </div>
        {!isSelecting && (
          <div className="flex items-center gap-1 shrink-0" onClick={(e) => e.stopPropagation()}>
            {(!isCompleted || task.canSeed || task.isSeeding) && <IconButton variant={isActive || task.isSeeding ? "filled" : "tonal"} label={mainAction.label} onClick={mainAction.run}><Icon name={mainAction.icon} size={20} /></IconButton>}
            {canStreamVideo && <IconButton variant="tonal" label="在线播放" onClick={() => setPlayingVideo(true)}><Icon name="play" size={19} /></IconButton>}
            {canDownloadLocal && <IconButton label={translate(language, "actionDownloadFile")} onClick={downloadLocal}><Icon name="download" size={19} /></IconButton>}
            <IconButton label={translate(language, "actionCopyPath")} onClick={() => copy(task.outputPath || task.outputFolder)}><Icon name="folder_open" size={19} /></IconButton>
            <IconButton label={translate(language, "actionDelete")} onClick={onRequestDelete}><Icon name="delete" size={19} /></IconButton>
            {moreMenu}
          </div>
        )}
      </div>

      {playingVideo && (
        <div onClick={(e) => e.stopPropagation()}>
          <Dialog open={playingVideo} onOpenChange={setPlayingVideo} title={task.name || "在线播放"} maxWidthClass="max-w-[920px]" mobileBottomSheet>
            <div className="rounded-[16px] overflow-hidden bg-black aspect-video flex items-center justify-center">
              <video
                src={bridge.getTaskStreamUrl(task.id)}
                controls
                autoPlay
                playsInline
                className="w-full h-full max-h-[70vh] object-contain"
              />
            </div>
          </Dialog>
        </div>
      )}
    </div>
  );
}
