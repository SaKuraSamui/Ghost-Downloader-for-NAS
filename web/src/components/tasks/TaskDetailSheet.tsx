import { useEffect, useState } from "react";
import { bridge } from "../../bridge/client";
import { useAppStore } from "../../bridge/store";
import { translate } from "../../i18n";
import { getPackUi } from "../../packs/registry";
import type { TaskDetail } from "../../types/bridge";
import { copyToClipboard } from "../../utils/clipboard";
import { formatSize, formatSizeProgress, formatSpeed, formatTaskError, formatTimestamp } from "../../utils/format";
import { Sheet } from "../md3/Sheet";
import { Button, IconButton } from "../md3/Button";
import { Icon } from "../md3/Icon";
import { WavyProgress } from "../md3/WavyProgress";
import { TextField } from "../md3/TextField";

export interface TaskDetailSheetProps {
  taskId: string | null;
  onClose: () => void;
  onRequestDelete: (taskId: string) => void;
  onRequestChecksum: (taskId: string, computed: string[]) => void;
}

export function TaskDetailSheet({ taskId, onClose, onRequestDelete, onRequestChecksum }: TaskDetailSheetProps) {
  const { language, categories, showSnackbar } = useAppStore();
  const liveTask = useAppStore((s) => (taskId ? s.tasks.find((t) => t.id === taskId) : undefined));

  const [detail, setDetail] = useState<TaskDetail | null>(null);
  const [renaming, setRenaming] = useState(false);
  const [renameVal, setRenameVal] = useState("");
  const [expectedHash, setExpectedHash] = useState("");
  const [hashMatch, setHashMatch] = useState<string | null | undefined>();
  const [editingFiles, setEditingFiles] = useState(false);
  const [selectedIdx, setSelectedIdx] = useState<Set<number>>(new Set());

  const fetchDetail = async (id: string) => {
    try {
      const res = await bridge.query<TaskDetail>("taskDetail", id);
      if (res) {
        setDetail(res);
        setSelectedIdx(new Set(res.files?.filter((f) => f.isSelected).map((f) => f.index)));
      }
    } catch { /* removed */ }
  };

  useEffect(() => {
    setDetail(null); setRenaming(false); setEditingFiles(false); setExpectedHash(""); setHashMatch(undefined);
    if (taskId) fetchDetail(taskId);
  }, [taskId]);

  const merged: TaskDetail | null = detail
    ? { ...detail, ...(liveTask ?? {}) }
    : liveTask ? { ...liveTask, canRename: false, files: [] } : null;

  useEffect(() => {
    if (!taskId || !expectedHash.trim()) { setHashMatch(undefined); return; }
    let dead = false;
    bridge.query<string | null>("matchChecksum", taskId, expectedHash.trim())
      .then((r) => !dead && setHashMatch(r)).catch(() => !dead && setHashMatch(null));
    return () => { dead = true; };
  }, [taskId, expectedHash, merged?.checksums]);

  const copy = async (t: string) => { if (await copyToClipboard(t)) showSnackbar(translate(language, "copied")); };
  const handleRename = async () => {
    if (!taskId || !renameVal.trim()) return;
    try { await bridge.invoke("setTaskName", taskId, renameVal.trim()); setRenaming(false); await fetchDetail(taskId); }
    catch (e) { showSnackbar(e instanceof Error ? e.message : String(e)); }
  };
  const handleSaveFiles = async () => {
    if (!taskId) return;
    try {
      await bridge.invoke("applyTaskFileEdits", taskId, { selected: Array.from(selectedIdx).sort((a, b) => a - b) });
      setEditingFiles(false);
      await fetchDetail(taskId);
      showSnackbar("文件选择已更新");
    } catch (e) { showSnackbar(e instanceof Error ? e.message : String(e)); }
  };

  const isRunning = merged?.status === "RUNNING";
  const isActive = isRunning || merged?.status === "WAITING";
  const isCompleted = merged?.status === "COMPLETED";
  const upSpeed = merged?.uploadSpeed ?? merged?.secondarySpeed ?? 0;
  const canFinish = Boolean(merged?.canFinish ?? merged?.canStop);
  const packUi = merged ? getPackUi(merged.packId) : undefined;
  const packDetailMerged = merged ? { ...(merged.packFields ?? {}), ...(merged.packDetail ?? {}) } : {};
  const category = categories.categories.find((c) => c.categoryId === merged?.categoryId);
  const checksumEntries = Object.entries(merged?.checksums || {});

  return (
    <Sheet open={Boolean(taskId)} onOpenChange={(o) => !o && onClose()} title={translate(language, "taskDetailTitle")}>
      {!merged ? (
        <div className="py-12 text-center text-sm text-[var(--md-sys-color-on-surface-variant)]">加载中…</div>
      ) : (
        <div className="space-y-5">
          <div className="space-y-2.5">
            {renaming ? (
              <div className="flex items-center gap-2">
                <TextField className="flex-1" value={renameVal} onChange={(e) => setRenameVal(e.target.value)} onKeyDown={(e) => e.key === "Enter" && handleRename()} autoFocus />
                <Button size="sm" onClick={handleRename}>{translate(language, "actionSave")}</Button>
                <Button size="sm" variant="text" onClick={() => setRenaming(false)}>{translate(language, "actionCancel")}</Button>
              </div>
            ) : (
              <div className="flex items-start justify-between gap-2">
                <h4 className="text-base font-medium break-all leading-snug">{merged.name}</h4>
                {merged.canRename && <IconButton size="sm" label="重命名" onClick={() => { setRenameVal(merged.name); setRenaming(true); }}><Icon name="edit" size={18} /></IconButton>}
              </div>
            )}
            <div className="text-xs text-[var(--md-sys-color-on-surface-variant)]">
              {isRunning && merged.speed > 0 ? `${formatSpeed(merged.speed)} · ` : ""}
              {formatSizeProgress(merged.received, merged.fileSize)}
              {upSpeed > 0 ? ` · ↑ ${formatSpeed(upSpeed)}` : ""}
            </div>
            {!isCompleted && merged.status !== "FAILED" && merged.progressMode !== "hidden" && (
              <WavyProgress progress={merged.progress} status={merged.status} indeterminate={merged.progressMode === "indeterminate"} />
            )}
            {merged.error && <div className="rounded-[12px] bg-[var(--md-sys-color-error-container)] text-[var(--md-sys-color-on-error-container)] px-3 py-2 text-xs">{formatTaskError(merged.error)}</div>}
          </div>

          <div className="flex flex-wrap gap-2">
            {canFinish ? (
              <Button size="sm" variant="filled" icon={<Icon name="stop" size={16} />} onClick={() => bridge.invoke("finishTask", merged.id).catch((e) => showSnackbar(String(e)))}>
                {translate(language, "actionStop")}
              </Button>
            ) : !isCompleted ? (
              <Button size="sm" variant="filled" icon={<Icon name={isActive ? "pause" : "play"} size={16} />} onClick={() => bridge.invoke(isActive ? "pause" : "resume", merged.id).catch((e) => showSnackbar(String(e)))}>
                {translate(language, isActive ? "actionPause" : "actionResume")}
              </Button>
            ) : merged.isSeeding ? (
              <Button size="sm" variant="filled" icon={<Icon name="pause" size={16} />} onClick={() => bridge.invoke("stopSeeding", merged.id).catch((e) => showSnackbar(String(e)))}>
                停止做种
              </Button>
            ) : merged.canSeed && !merged.isFileMissing ? (
              <Button size="sm" variant="tonal" icon={<Icon name="play" size={16} />} onClick={() => bridge.invoke("startSeeding", merged.id).catch((e) => showSnackbar(String(e)))}>
                开始做种
              </Button>
            ) : null}
            {isCompleted && merged.hasOutputFile && !merged.isOutputFolder && !merged.isFileMissing && (
              <a href={bridge.getNasDownloadUrl(merged.outputPath)} download className="inline-flex items-center gap-1.5 h-8 px-3 rounded-full text-xs font-medium bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)] hover:brightness-105">
                <Icon name="download" size={16} />{translate(language, "actionDownloadFile")}
              </a>
            )}
            {merged.hasOutputFile && !merged.isOutputFolder && (
              <Button size="sm" variant="tonal" icon={<Icon name="fingerprint" size={16} />} onClick={() => onRequestChecksum(merged.id, Object.keys(merged.checksums || {}))}>
                {translate(language, "actionChecksum")}
              </Button>
            )}
            <Button size="sm" variant="outlined" icon={<Icon name="delete" size={16} />} onClick={() => onRequestDelete(merged.id)}>{translate(language, "actionDelete")}</Button>
          </div>

          <Section title={translate(language, "taskInfo")}>
            <div className="rounded-[16px] bg-[var(--md-sys-color-surface)] p-3.5 space-y-3 text-xs">
              <InfoRow label="下载链接" value={merged.url} onCopy={() => copy(merged.url)} />
              <InfoRow label="保存位置" value={merged.outputPath || merged.outputFolder} onCopy={() => copy(merged.outputPath || merged.outputFolder)} />
              <InfoRow label="大小" value={formatSize(merged.fileSize)} />
              {categories.isEnabled && <InfoRow label="分类" value={category?.name || translate(language, "uncategorized")} />}
              {merged.createdAt > 0 && <InfoRow label="创建时间" value={formatTimestamp(merged.createdAt)} />}
            </div>
          </Section>

          {merged.hasOutputFile && !merged.isOutputFolder && (checksumEntries.length > 0 || merged.checksumProgress != null) && (
            <Section title={translate(language, "taskChecksum")}>
              <div className="rounded-[16px] bg-[var(--md-sys-color-surface)] p-3.5 space-y-2.5 text-xs">
                {merged.checksumProgress != null && (
                  <div className="space-y-1">
                    <div className="flex justify-between">
                      <span>计算中… {merged.checksumProgress}%</span>
                      <button type="button" className="text-[var(--md-sys-color-primary)] cursor-pointer" onClick={() => bridge.invoke("cancelChecksum", merged.id)}>取消</button>
                    </div>
                    <WavyProgress progress={merged.checksumProgress} status="RUNNING" />
                  </div>
                )}
                {checksumEntries.map(([alg, val]) => (
                  <div key={alg} className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="font-semibold uppercase text-[var(--md-sys-color-on-surface-variant)]">{alg}</div>
                      <div className="font-mono break-all text-[11px]">{val}</div>
                    </div>
                    <IconButton size="sm" label="Copy" onClick={() => copy(val)}><Icon name="copy" size={16} /></IconButton>
                  </div>
                ))}
                {checksumEntries.length > 0 && (
                  <TextField
                    value={expectedHash} onChange={(e) => setExpectedHash(e.target.value)}
                    placeholder={translate(language, "checksumExpected")} error={hashMatch === null}
                    helperText={hashMatch === undefined ? undefined : hashMatch ? translate(language, "checksumMatched", { alg: hashMatch.toUpperCase() }) : translate(language, "checksumMismatched")}
                  />
                )}
              </div>
            </Section>
          )}

          {packUi?.detailExtra && Object.keys(packDetailMerged).length > 0 && <div>{packUi.detailExtra(packDetailMerged)}</div>}

          {merged.files && merged.files.length > 0 && (
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <div className="text-xs font-semibold uppercase tracking-wider text-[var(--md-sys-color-primary)]">{translate(language, "taskFiles")} ({merged.files.length})</div>
                {merged.canSelectFiles && !isCompleted && (editingFiles ? (
                  <div className="flex gap-1.5">
                    <Button size="sm" variant="text" onClick={() => setEditingFiles(false)}>{translate(language, "actionCancel")}</Button>
                    <Button size="sm" variant="tonal" onClick={handleSaveFiles}>{translate(language, "actionSave")}</Button>
                  </div>
                ) : (
                  <Button size="sm" variant="tonal" onClick={() => setEditingFiles(true)}>{translate(language, "actionFiles")}</Button>
                ))}
              </div>
              <div className="rounded-[16px] bg-[var(--md-sys-color-surface)] divide-y divide-[var(--md-sys-color-outline-variant)]/40 max-h-[240px] overflow-y-auto">
                {merged.files.map((f) => (
                  <label key={f.index} className="flex items-center gap-2.5 px-3 py-2 text-xs cursor-pointer">
                    {editingFiles && (
                      <input type="checkbox" checked={selectedIdx.has(f.index)} onChange={() => { const n = new Set(selectedIdx); n.has(f.index) ? n.delete(f.index) : n.add(f.index); setSelectedIdx(n); }} className="accent-[var(--md-sys-color-primary)]" />
                    )}
                    <span className="flex-1 min-w-0 truncate">{f.path}</span>
                    <span className="text-[var(--md-sys-color-on-surface-variant)] shrink-0">{formatSize(f.size)}</span>
                    <span className="text-[var(--md-sys-color-primary)] shrink-0 w-10 text-right">{!f.isSelected ? "未选" : f.isCompleted ? "100%" : `${Math.round(f.progress)}%`}</span>
                  </label>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </Sheet>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="space-y-2">
      <div className="text-xs font-semibold uppercase tracking-wider text-[var(--md-sys-color-primary)]">{title}</div>
      {children}
    </div>
  );
}

function InfoRow({ label, value, onCopy }: { label: string; value: string; onCopy?: () => void }) {
  return (
    <div className="flex items-start justify-between gap-2">
      <div className="min-w-0 flex-1">
        <div className="text-[11px] text-[var(--md-sys-color-on-surface-variant)]">{label}</div>
        <div className="text-xs text-[var(--md-sys-color-on-surface)] break-all mt-0.5">{value || "--"}</div>
      </div>
      {onCopy && value && <IconButton size="sm" label="Copy" onClick={onCopy}><Icon name="copy" size={16} /></IconButton>}
    </div>
  );
}
