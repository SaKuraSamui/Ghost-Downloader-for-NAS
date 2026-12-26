import { useEffect, useRef, useState } from "react";
import { bridge } from "../../bridge/client";
import { useAppStore } from "../../bridge/store";
import { translate } from "../../i18n";
import { DraftControlsBar, DraftCoverThumbnail } from "../../packs/DraftPackControls";
import { sendDraftAction, type DraftControl } from "../../packs/draftHelpers";
import { formatPackDisplayName, getPackUi } from "../../packs/registry";
import type { DraftItem } from "../../types/bridge";
import { formatSize, formatTaskError, isValidPath } from "../../utils/format";
import { NasFolderPicker } from "../common/NasFolderPicker";
import { Button, IconButton } from "../md3/Button";
import { Dialog } from "../md3/Dialog";
import { Icon, type IconName } from "../md3/Icon";
import { Slider } from "../md3/Slider";
import { TextArea, TextField } from "../md3/TextField";
import { DraftEditModal, DraftFileSelectModal } from "./DraftEditModal";

export interface DraftModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  initialUrls?: string;
}

function getDraftItemIcon(item: DraftItem): IconName {
  if (item.error) return "error";
  if (/bili|yt|m3u8|ffmpeg/i.test(item.packId || "")) return "video";
  const lower = (item.name || item.url || "").toLowerCase();
  if (/\.(mp4|mkv|webm|mov|avi|flv|ts)$/.test(lower)) return "video";
  if (/\.(mp3|flac|wav|aac|m4a|ogg|opus)$/.test(lower)) return "audio";
  if (/\.(zip|rar|7z|tar|gz|xz|zst)$/.test(lower)) return "archive";
  if (/\.(png|jpe?g|webp|gif|bmp|svg)$/.test(lower)) return "image";
  if (/\.(iso|img|dmg)$/.test(lower)) return "disc";
  return "file";
}

export function DraftModal({ open, onOpenChange, initialUrls }: DraftModalProps) {
  const platform = useAppStore((s) => s.platform);
  const language = useAppStore((s) => s.language);
  const draft = useAppStore((s) => s.draft);
  const settings = useAppStore((s) => s.settings);
  const preBlockRange = useAppStore((s) => s.settingRanges["preBlockNum"]) || { min: 1, max: 256 };
  const categories = useAppStore((s) => s.categories);
  const showSnackbar = useAppStore((s) => s.showSnackbar);

  const [urlsText, setUrlsText] = useState("");
  const [folderOverride, setFolderOverride] = useState<string | null>(null);
  const [threadsOverride, setThreadsOverride] = useState<number | null>(null);
  const [working, setWorking] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(false);

  const [filesUrl, setFilesUrl] = useState<string | null>(null);
  const [editUrl, setEditUrl] = useState<string | null>(null);
  const [renameTarget, setRenameTarget] = useState<{ url: string; value: string } | null>(null);
  const [categoryUrl, setCategoryUrl] = useState<string | null>(null);

  const debounceRef = useRef<number | null>(null);
  const lastParsedRef = useRef("");

  const folder = folderOverride ?? (draft.outputFolder || settings?.downloadFolder || "");
  const threads = threadsOverride ?? (draft.subworkerCount || settings?.preBlockNum || 8);

  const runBridge = async (fn: () => Promise<unknown>) => {
    try { await fn(); } catch (err) { showSnackbar(err instanceof Error ? err.message : String(err)); }
  };

  const triggerParse = async (rawUrls: string, targetFolder: string, subworkers: number) => {
    const trimmed = rawUrls.trim();
    if (!trimmed || trimmed === lastParsedRef.current) return;
    lastParsedRef.current = trimmed;
    await runBridge(async () => {
      if (isValidPath(targetFolder)) await bridge.invoke("setDraftOutputFolder", targetFolder);
      if (subworkers > 0) await bridge.invoke("setDraftSubworkerCount", subworkers);
      await bridge.invoke("parse", trimmed);
    });
  };

  useEffect(() => {
    if (open) {
      if (initialUrls) {
        setUrlsText(initialUrls);
        void triggerParse(initialUrls, folder, threads);
      } else if (draft.items.length > 0 && !urlsText) {
        const joined = draft.items.map((i) => i.url).join("\n");
        setUrlsText(joined);
        lastParsedRef.current = joined.trim();
      }
    }
    return () => { if (debounceRef.current !== null) window.clearTimeout(debounceRef.current); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, initialUrls]);

  const resetAndClose = () => {
    setUrlsText("");
    setFolderOverride(null);
    setThreadsOverride(null);
    lastParsedRef.current = "";
    onOpenChange(false);
  };

  const handleConfirm = async (autoStart: boolean) => {
    if (working) return;
    setWorking(true);
    try {
      if (debounceRef.current !== null) window.clearTimeout(debounceRef.current);
      if (isValidPath(folder)) await bridge.invoke("setDraftOutputFolder", folder);
      if (threads > 0) await bridge.invoke("setDraftSubworkerCount", threads);
      const trimmed = urlsText.trim();
      if (trimmed && trimmed !== lastParsedRef.current) {
        lastParsedRef.current = trimmed;
        await bridge.invoke("parse", trimmed);
        showSnackbar("已提交链接解析，请等待解析完成后点击下载");
        return;
      }
      if (readyCount === 0) {
        showSnackbar(draft.items.some((i) => i.isParsing) ? "正在解析链接，请稍候再试" : "暂无可确认的有效任务");
        return;
      }
      const remaining = await bridge.query<string[]>("confirmDraft", autoStart);
      if (Array.isArray(remaining) && remaining.length > 0) {
        const joined = remaining.join("\n");
        setUrlsText(joined);
        lastParsedRef.current = joined;
        showSnackbar(`已提交就绪任务，尚有 ${remaining.length} 项未确认（解析中或解析失败）`);
      } else {
        resetAndClose();
      }
    } catch (err) {
      showSnackbar(err instanceof Error ? err.message : String(err));
    } finally {
      setWorking(false);
    }
  };

  const handleCancel = () => {
    if (draft.items.length > 0) bridge.invoke("clearDraft").catch(() => {});
    resetAndClose();
  };

  const findItem = (url: string | null) => (url ? draft.items.find((i) => i.url === url) ?? null : null);
  const filesItem = findItem(filesUrl), editItem = findItem(editUrl), categoryItem = findItem(categoryUrl);
  const totalSize = draft.items.reduce((acc, i) => acc + (i.fileSize || 0), 0);
  const readyCount = draft.items.filter((i) => !i.isParsing && !i.error).length;
  const failedCount = draft.items.filter((i) => Boolean(i.error)).length;
  const canSubmit = !working && isValidPath(folder) && (readyCount > 0 || urlsText.trim().length > 0);

  const submitRename = () =>
    renameTarget?.value.trim() &&
    void runBridge(async () => {
      await bridge.invoke("setDraft", renameTarget.url, "setName", renameTarget.value.trim());
      setRenameTarget(null);
    });

  return (
    <>
      <Dialog
        open={open}
        onOpenChange={(next) => !next && handleCancel()}
        title={translate(language, "addTaskTitle")}
        maxWidthClass="max-w-[680px]"
        mobileBottomSheet
        footer={
          <>
            <Button variant="text" onClick={handleCancel} disabled={working}>{translate(language, "actionCancel")}</Button>
            <Button variant="tonal" onClick={() => void handleConfirm(false)} disabled={!canSubmit}>{translate(language, "downloadLater")}</Button>
            <Button variant="filled" icon={<Icon name="download" size={18} />} onClick={() => void handleConfirm(true)} disabled={!canSubmit}>{translate(language, "downloadNow")}</Button>
          </>
        }
      >
        <div className="space-y-4 pb-2">
          <TextArea
            label="下载链接"
            rows={3}
            value={urlsText}
            onChange={(e) => {
              const val = e.target.value;
              setUrlsText(val);
              if (debounceRef.current !== null) window.clearTimeout(debounceRef.current);
              debounceRef.current = window.setTimeout(() => void triggerParse(val, folder, threads), 350);
            }}
            placeholder={translate(language, "urlInputPlaceholder")}
            helperText="输入链接后自动解析（350ms 防抖），支持 Bilibili / YouTube / 磁力 / 直链，每行一个"
            disabled={working}
          />

          {draft.items.length > 0 && (
            <div className="space-y-2.5">
              <div className="flex items-center justify-between gap-2 text-xs px-1">
                <div className="flex items-center gap-2">
                  <span className="font-semibold text-[var(--md-sys-color-primary)]">{translate(language, "parseResults")} ({readyCount}/{draft.items.length})</span>
                  {failedCount > 0 && <span className="text-[var(--md-sys-color-error)] font-medium">{failedCount} 项解析失败</span>}
                </div>
                {totalSize > 0 && <span className="text-[var(--md-sys-color-on-surface-variant)] tabular-nums">{formatSize(totalSize)}</span>}
              </div>

              <div className="space-y-2.5">
                {draft.items.map((item) => {
                  const packUi = getPackUi(item.packId);
                  const controls = Array.isArray(item.packFields?.controls) ? (item.packFields.controls as DraftControl[]) : [];
                  const probingKinds = ((item as DraftItem & { probingKinds?: string[] }).probingKinds) ?? [];
                  const probeErrors = ((item as DraftItem & { probeErrors?: Record<string, { message?: string; params?: Record<string, unknown> }> }).probeErrors) ?? {};
                  const canInteract = !working && !item.isParsing && !item.error;
                  const selectedFileCount = item.files.filter((f) => f.isSelected).length;
                  const matchedCat = categories.categories.find((c) => c.categoryId === item.categoryId);
                  const coverUrl = typeof item.packFields?.coverUrl === "string" ? item.packFields.coverUrl : undefined;

                  return (
                    <div key={item.url} className="rounded-[20px] bg-[var(--md-sys-color-surface)] border border-[var(--md-sys-color-outline-variant)]/50 p-3.5 space-y-2.5">
                      <div className="flex items-start gap-2.5">
                        <DraftCoverThumbnail coverUrl={coverUrl} fallbackIcon={getDraftItemIcon(item)} isError={Boolean(item.error)} alt={item.name || item.url} />
                        <div className="min-w-0 flex-1">
                          <div className="text-sm font-medium line-clamp-2 leading-snug break-all">{item.name || item.url}</div>
                          {!item.isParsing && !item.error && (
                            <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[11px] text-[var(--md-sys-color-on-surface-variant)] mt-0.5">
                              {item.packId && <span className="px-1.5 py-0.2 rounded bg-[var(--md-sys-color-surface-container-low)] font-medium">{formatPackDisplayName(item.packId)}</span>}
                              {item.fileSize > 0 && <span className="tabular-nums">{formatSize(item.fileSize)}</span>}
                              {categories.isEnabled && matchedCat && <span>{matchedCat.name}</span>}
                            </div>
                          )}
                        </div>
                        <div className="flex items-center shrink-0">
                          {item.canEdit && (
                            <>
                              <IconButton size="sm" label="重命名" disabled={!canInteract} onClick={() => setRenameTarget({ url: item.url, value: item.name || "" })}><Icon name="edit" size={18} /></IconButton>
                              <IconButton size="sm" label="高级选项" disabled={!canInteract} onClick={() => setEditUrl(item.url)}><Icon name="tune" size={18} /></IconButton>
                            </>
                          )}
                          {categories.isEnabled && <IconButton size="sm" label="选择分类" disabled={working} onClick={() => setCategoryUrl(item.url)}><Icon name="folder" size={18} /></IconButton>}
                          <IconButton size="sm" label={translate(language, "actionRetry")} disabled={working} onClick={() => void bridge.invoke("refreshDraft", item.url)}><Icon name="refresh" size={18} /></IconButton>
                        </div>
                      </div>

                      {item.isParsing ? (
                        <div className="space-y-1.5">
                          <div className="h-1.5 w-full rounded-full bg-[var(--md-sys-color-surface-container-highest)] overflow-hidden"><div className="h-full w-1/2 rounded-full bg-[var(--md-sys-color-primary)] animate-pulse" /></div>
                          <div className="text-xs text-[var(--md-sys-color-on-surface-variant)]">{translate(language, "parsing")}</div>
                        </div>
                      ) : item.error ? (
                        <div className="flex items-center justify-between gap-2 rounded-[12px] bg-[var(--md-sys-color-error-container)]/35 px-3 py-2">
                          <span className="text-xs text-[var(--md-sys-color-error)] break-words flex-1">{formatTaskError(item.error) || "解析失败"}</span>
                          <Button size="sm" variant="text" disabled={working} onClick={() => void bridge.invoke("refreshDraft", item.url)}>{translate(language, "actionRetry")}</Button>
                        </div>
                      ) : (
                        <>
                          {probingKinds.length > 0 && (
                            <div className="flex items-center gap-2 text-xs text-[var(--md-sys-color-primary)] bg-[var(--md-sys-color-primary-container)]/40 rounded-[10px] px-3 py-1.5">
                              <span className="w-3.5 h-3.5 rounded-full border-2 border-[var(--md-sys-color-primary)] border-t-transparent animate-spin shrink-0" />
                              <span>{probingKinds.includes("playlist") ? "正在加载播放列表..." : "正在探测完整画质、音轨与字幕..."}</span>
                            </div>
                          )}
                          {Object.entries(probeErrors).map(([kind, err]) => (
                            <div key={kind} className="flex items-center justify-between gap-2 text-xs text-[var(--md-sys-color-error)] bg-[var(--md-sys-color-error-container)]/40 rounded-[10px] px-3 py-1.5">
                              <span className="truncate flex-1">{formatTaskError(err) || `探测 ${kind} 失败`}</span>
                              <Button size="sm" variant="text" onClick={() => void runBridge(() => sendDraftAction(item.url, "probe", kind))}>重试</Button>
                            </div>
                          ))}
                          {(controls.length > 0 || item.files.length > 1) && (
                            <div className="flex flex-wrap items-center gap-1.5">
                              <DraftControlsBar controls={controls} disabled={working} onSelect={(id, val) => runBridge(() => bridge.invoke("setDraft", item.url, "setControl", id, val))} />
                              {item.files.length > 1 && (
                                <button type="button" disabled={working} onClick={() => setFilesUrl(item.url)} className="inline-flex items-center gap-1 h-8 px-2.5 rounded-[9px] border border-[var(--md-sys-color-outline-variant)] bg-[var(--md-sys-color-surface-container-low)] text-xs font-medium text-[var(--md-sys-color-on-surface)] hover:bg-[var(--md-sys-color-secondary-container)] hover:text-[var(--md-sys-color-on-secondary-container)] transition-colors cursor-pointer select-none disabled:opacity-45">
                                  <Icon name="checklist" size={14} />
                                  <span className="tabular-nums">选集/文件 {selectedFileCount}/{item.files.length}</span>
                                </button>
                              )}
                            </div>
                          )}
                          {packUi?.draftExtra && (
                            <div>
                              {packUi.draftExtra({
                                packFields: item.packFields || {},
                                url: item.url,
                                send: (action, ...args) => sendDraftAction(item.url, action, ...args),
                              })}
                            </div>
                          )}
                        </>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          <div className="rounded-[20px] bg-[var(--md-sys-color-surface)] border border-[var(--md-sys-color-outline-variant)]/50 p-4 space-y-3.5">
            <div className="text-xs font-semibold uppercase tracking-wider text-[var(--md-sys-color-primary)]">{translate(language, "downloadSettings")}</div>
            <div className="flex items-end gap-2">
              <TextField className="flex-1" label={translate(language, "downloadPath")} value={folder} onChange={(e) => setFolderOverride(e.target.value)} placeholder={platform === "docker" ? "/downloads" : "/vol1/1000/GhostDownloader/downloads"} error={folder.length > 0 && !isValidPath(folder)} disabled={working} />
              <Button variant="tonal" icon={<Icon name="folder_open" size={18} />} onClick={() => setPickerOpen(true)} disabled={working} className="h-11 shrink-0">{translate(language, "browseNas")}</Button>
            </div>
            <div>
              <div className="flex items-center justify-between text-xs mb-1 px-1">
                <span className="text-[var(--md-sys-color-on-surface-variant)]">{translate(language, "preBlockNum")}</span>
                <span className="font-medium text-[var(--md-sys-color-primary)] tabular-nums">{threads}</span>
              </div>
              <Slider
                value={threads}
                min={preBlockRange.min}
                max={preBlockRange.max}
                disabled={working}
                ariaLabel={translate(language, "preBlockNum")}
                onChange={setThreadsOverride}
                onCommit={(v) => void runBridge(() => bridge.invoke("setDraftSubworkerCount", v))}
              />
            </div>
          </div>
        </div>
      </Dialog>

      <DraftFileSelectModal open={Boolean(filesItem)} item={filesItem} categories={categories.isEnabled ? categories.categories : []} onClose={() => setFilesUrl(null)} />
      <DraftEditModal open={Boolean(editItem)} item={editItem} onClose={() => setEditUrl(null)} onOpenFiles={editItem && editItem.files.length > 1 ? () => setFilesUrl(editItem.url) : undefined} />

      <Dialog
        open={Boolean(renameTarget)}
        onOpenChange={(next) => !next && setRenameTarget(null)}
        title="重命名任务"
        maxWidthClass="max-w-[420px]"
        mobileBottomSheet
        footer={
          <>
            <Button variant="text" onClick={() => setRenameTarget(null)}>取消</Button>
            <Button variant="filled" disabled={!renameTarget?.value.trim()} onClick={submitRename}>确认</Button>
          </>
        }
      >
        <div className="pb-2">
          <TextField label="文件名 / 任务名称" value={renameTarget?.value ?? ""} onChange={(e) => setRenameTarget((p) => (p ? { ...p, value: e.target.value } : p))} onKeyDown={(e) => e.key === "Enter" && submitRename()} autoFocus />
        </div>
      </Dialog>

      <Dialog open={Boolean(categoryItem)} onOpenChange={(next) => !next && setCategoryUrl(null)} title="选择分类" description={categoryItem?.name || categoryItem?.url} maxWidthClass="max-w-[420px]" mobileBottomSheet>
        {categoryItem && (
          <div className="space-y-1 pb-2">
            {[
              { choice: null as string | null, label: "自动匹配分类", selected: categoryItem.categoryChoice == null },
              { choice: "", label: "未分类", selected: categoryItem.categoryChoice === "" },
              ...categories.categories.map((cat) => ({ choice: cat.categoryId, label: cat.name, selected: categoryItem.categoryChoice === cat.categoryId })),
            ].map((opt) => (
              <button
                key={String(opt.choice)}
                type="button"
                onClick={() => void runBridge(async () => { await bridge.invoke("setDraft", categoryItem.url, "setCategory", opt.choice); setCategoryUrl(null); })}
                className={`w-full flex items-center justify-between min-h-[44px] px-3.5 py-2 rounded-[14px] text-sm cursor-pointer transition-colors ${opt.selected ? "bg-[var(--md-sys-color-secondary-container)] text-[var(--md-sys-color-on-secondary-container)] font-medium" : "hover:bg-[color-mix(in_srgb,var(--md-sys-color-on-surface)_6%,transparent)]"}`}
              >
                <span className="truncate">{opt.label}</span>
                {opt.selected && <Icon name="check" size={18} />}
              </button>
            ))}
          </div>
        )}
      </Dialog>

      <NasFolderPicker open={pickerOpen} onOpenChange={setPickerOpen} initialPath={folder} onSelect={setFolderOverride} />
    </>
  );
}
