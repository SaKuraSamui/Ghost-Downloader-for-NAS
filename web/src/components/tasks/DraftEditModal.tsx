import { useEffect, useMemo, useState } from "react";
import { bridge } from "../../bridge/client";
import { useAppStore } from "../../bridge/store";
import { formatOptionLabel, sendDraftAction } from "../../packs/draftHelpers";
import { getPackUi } from "../../packs/registry";
import type { Category, DraftFile, DraftItem, DraftOption } from "../../types/bridge";
import { formatSize, isValidPath } from "../../utils/format";
import { NasFolderPicker } from "../common/NasFolderPicker";
import { Button, IconButton } from "../md3/Button";
import { Dialog } from "../md3/Dialog";
import { Icon } from "../md3/Icon";
import { Switch } from "../md3/Switch";
import { SelectField, TextArea, TextField } from "../md3/TextField";

/* === 1. DraftFileSelectModal — Hierarchical Multi-file / Episode Picker === */

type TreeRow =
  | { kind: "folder"; depth: number; key: string; label: string; descendants: number[] }
  | { kind: "file"; depth: number; file: DraftFile };

function buildFileTreeRows(files: DraftFile[], collapsed: Set<string>): TreeRow[] {
  const rows: TreeRow[] = [];
  const walk = (level: DraftFile[], parent: string[]) => {
    const depth = parent.length;
    const grouped = new Map<string, DraftFile[]>();
    for (const f of level) if (f.groups?.length > depth) (grouped.get(f.groups[depth]) ?? grouped.set(f.groups[depth], []).get(f.groups[depth])!).push(f);
    const seen = new Set<string>();
    for (const f of level) {
      if (!f.groups || f.groups.length <= depth) { rows.push({ kind: "file", depth, file: f }); continue; }
      const g = f.groups[depth];
      if (seen.has(g)) continue;
      seen.add(g);
      const members = grouped.get(g) ?? [];
      const next = [...parent, g];
      const key = next.join("\u0000");
      rows.push({ kind: "folder", depth, key, label: g, descendants: members.map((m) => m.index) });
      if (!collapsed.has(key)) walk(members, next);
    }
  };
  walk(files, []);
  return rows;
}

const baseName = (p: string) => (p.includes("/") ? p.slice(p.lastIndexOf("/") + 1) : p);
const replaceBase = (p: string, name: string) => (p.includes("/") ? `${p.slice(0, p.lastIndexOf("/") + 1)}${name}` : name);

export interface DraftFileSelectModalProps {
  open: boolean;
  item: DraftItem | null;
  categories?: Category[];
  onClose: () => void;
}

export function DraftFileSelectModal({ open, item, categories = [], onClose }: DraftFileSelectModalProps) {
  const showSnackbar = useAppStore((s) => s.showSnackbar);
  const [editedFiles, setEditedFiles] = useState<DraftFile[]>([]);
  const [selectedSet, setSelectedSet] = useState<Set<number>>(new Set());
  const [query, setQuery] = useState("");
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [renamingIndex, setRenamingIndex] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open || !item) return;
    setEditedFiles(item.files.map((f) => ({ ...f })));
    setSelectedSet(new Set(item.files.filter((f) => f.isSelected).map((f) => f.index)));
    setQuery("");
    setCollapsed(new Set());
    setRenamingIndex(null);
  }, [open, item]);

  const q = query.trim().toLowerCase();
  const filtered = useMemo(() => (q ? editedFiles.filter((f) => f.path.toLowerCase().includes(q) || (f.groups || []).some((g) => g.toLowerCase().includes(q))) : editedFiles), [editedFiles, q]);
  const visibleIndexes = useMemo(() => filtered.map((f) => f.index), [filtered]);
  const topGroupKeys = useMemo(() => new Set(editedFiles.map((f) => f.groups?.[0]).filter((x): x is string => Boolean(x))), [editedFiles]);
  const rows = useMemo(() => buildFileTreeRows(filtered, q ? new Set() : collapsed), [filtered, q, collapsed]);
  const selectedSize = useMemo(() => editedFiles.reduce((sum, f) => (selectedSet.has(f.index) && f.size > 0 ? sum + f.size : sum), 0), [editedFiles, selectedSet]);

  if (!item) return null;

  const setMany = (indexes: number[], on: boolean) =>
    setSelectedSet((prev) => { const next = new Set(prev); for (const i of indexes) on ? next.add(i) : next.delete(i); return next; });

  const handleApply = async () => {
    if (saving || !selectedSet.size) return;
    setSaving(true);
    try {
      const initSel = item.files.filter((f) => f.isSelected).map((f) => f.index).join(",");
      const nextSel = editedFiles.filter((f) => selectedSet.has(f.index)).map((f) => f.index).join(",");
      if (nextSel !== initSel) await bridge.invoke("setDraft", item.url, "setSelection", nextSel);
      if (item.canRenameFiles) {
        const origByIdx = new Map(item.files.map((f) => [f.index, f.path]));
        for (const f of editedFiles) {
          const t = f.path.trim();
          if (t && origByIdx.get(f.index) !== undefined && t !== origByIdx.get(f.index)) await bridge.invoke("setDraft", item.url, "setFileName", f.index, t);
        }
      }
      onClose();
    } catch (err) {
      showSnackbar(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => !next && !saving && onClose()}
      title={`选择文件 (${selectedSet.size}/${editedFiles.length})`}
      description={selectedSize > 0 ? `${item.name || item.url} · 已选 ${formatSize(selectedSize)}` : item.name || item.url}
      maxWidthClass="max-w-[600px]"
      mobileBottomSheet
      footer={
        <>
          <Button variant="text" onClick={onClose} disabled={saving}>取消</Button>
          <Button variant="filled" onClick={handleApply} disabled={saving || !selectedSet.size}>应用 ({selectedSet.size})</Button>
        </>
      }
    >
      <div className="space-y-3 pb-2">
        <TextField
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="搜索文件名、分 P 或剧集..."
          leading={<Icon name="search" size={18} className="text-[var(--md-sys-color-on-surface-variant)]" />}
          trailing={query ? <IconButton size="sm" label="清除搜索" onClick={() => setQuery("")}><Icon name="close" size={16} /></IconButton> : undefined}
        />

        <div className="flex flex-wrap items-center justify-between gap-1.5">
          <div className="flex flex-wrap items-center gap-1">
            <Button size="sm" variant="text" disabled={!visibleIndexes.length} onClick={() => setMany(visibleIndexes, true)}>全选</Button>
            <Button size="sm" variant="text" disabled={!visibleIndexes.length} onClick={() => setMany(visibleIndexes, false)}>全不选</Button>
            <Button size="sm" variant="text" disabled={!visibleIndexes.length} onClick={() => setSelectedSet((prev) => { const next = new Set(prev); for (const i of visibleIndexes) next.has(i) ? next.delete(i) : next.add(i); return next; })}>反选</Button>
          </div>
          {topGroupKeys.size > 0 && !q && (
            <div className="flex items-center gap-1">
              <IconButton size="sm" label="全部展开" onClick={() => setCollapsed(new Set())}><Icon name="folder_open" size={18} /></IconButton>
              <IconButton size="sm" label="全部折叠" onClick={() => setCollapsed(new Set(topGroupKeys))}><Icon name="folder" size={18} /></IconButton>
            </div>
          )}
        </div>

        {categories.length > 0 && visibleIndexes.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="text-[var(--md-sys-color-on-surface-variant)]">按分类勾选:</span>
            {categories.map((cat) => {
              const matched = filtered.filter((f) => f.categoryId === cat.categoryId).map((f) => f.index);
              if (!matched.length) return null;
              return (
                <button key={cat.categoryId} type="button" onClick={() => setSelectedSet((prev) => { const next = new Set(prev); for (const i of visibleIndexes) next.delete(i); for (const i of matched) next.add(i); return next; })} className="px-2 py-0.5 rounded-full bg-[var(--md-sys-color-surface-container-low)] hover:bg-[var(--md-sys-color-secondary-container)] transition-colors cursor-pointer">
                  {cat.name} ({matched.length})
                </button>
              );
            })}
          </div>
        )}

        {!rows.length ? (
          <div className="py-10 text-center text-sm text-[var(--md-sys-color-on-surface-variant)]">没有匹配的文件</div>
        ) : (
          <div className="rounded-[16px] bg-[var(--md-sys-color-surface)] border border-[var(--md-sys-color-outline-variant)]/50 divide-y divide-[var(--md-sys-color-outline-variant)]/30">
            {rows.map((row) => {
              if (row.kind === "folder") {
                const count = row.descendants.filter((i) => selectedSet.has(i)).length;
                const all = count === row.descendants.length;
                const expanded = Boolean(q) || !collapsed.has(row.key);
                return (
                  <div key={`d:${row.key}`} className="flex items-center gap-2 min-h-[46px] px-3 py-2 bg-[var(--md-sys-color-surface-container-low)]/60" style={{ paddingLeft: `${12 + row.depth * 16}px` }}>
                    <input type="checkbox" checked={all} ref={(el) => { if (el) el.indeterminate = count > 0 && !all; }} onChange={() => setMany(row.descendants, !all)} className="w-4 h-4 accent-[var(--md-sys-color-primary)] rounded cursor-pointer shrink-0" />
                    <button type="button" disabled={Boolean(q)} onClick={() => setCollapsed((p) => { const n = new Set(p); n.has(row.key) ? n.delete(row.key) : n.add(row.key); return n; })} className="flex items-center gap-2 min-w-0 flex-1 text-left cursor-pointer disabled:cursor-default">
                      <Icon name="folder" size={18} className="text-[var(--md-sys-color-primary)] shrink-0" />
                      <span className="text-sm font-medium truncate flex-1">{row.label}</span>
                      <span className="text-xs text-[var(--md-sys-color-on-surface-variant)] tabular-nums shrink-0">{count}/{row.descendants.length}</span>
                      <Icon name={expanded ? "chevron_down" : "chevron_right"} size={18} className="text-[var(--md-sys-color-on-surface-variant)] shrink-0" />
                    </button>
                  </div>
                );
              }
              const { file } = row;
              const selected = selectedSet.has(file.index);
              const renaming = renamingIndex === file.index;
              const name = baseName(file.path);
              return (
                <div key={`f:${file.index}`} className={`flex items-center gap-2.5 min-h-[46px] px-3 py-2 transition-colors ${selected ? "bg-[var(--md-sys-color-secondary-container)]/25" : "hover:bg-[color-mix(in_srgb,var(--md-sys-color-on-surface)_4%,transparent)]"}`} style={{ paddingLeft: `${12 + row.depth * 16}px` }}>
                  <input type="checkbox" checked={selected} onChange={(e) => setMany([file.index], e.target.checked)} className="w-4 h-4 accent-[var(--md-sys-color-primary)] rounded cursor-pointer shrink-0" />
                  <div className="min-w-0 flex-1">
                    {renaming ? (
                      <input type="text" autoFocus value={name} onChange={(e) => setEditedFiles((p) => p.map((f) => (f.index === file.index ? { ...f, path: replaceBase(f.path, e.target.value) } : f)))} onBlur={() => setRenamingIndex(null)} onKeyDown={(e) => (e.key === "Enter" || e.key === "Escape") && setRenamingIndex(null)} className="w-full h-8 px-2 rounded-[8px] border border-[var(--md-sys-color-primary)] bg-[var(--md-sys-color-surface)] text-sm focus:outline-none" />
                    ) : (
                      <button type="button" onClick={() => setMany([file.index], !selected)} className="w-full text-left cursor-pointer">
                        <div className="text-sm truncate">{name || file.path}</div>
                        {file.size > 0 && <div className="text-[11px] text-[var(--md-sys-color-on-surface-variant)] tabular-nums">{formatSize(file.size)}</div>}
                      </button>
                    )}
                  </div>
                  {item.canRenameFiles && (
                    <IconButton size="sm" label="重命名文件" onClick={() => setRenamingIndex((c) => (c === file.index ? null : file.index))}>
                      <Icon name={renaming ? "check" : "edit"} size={16} />
                    </IconButton>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>
    </Dialog>
  );
}

/* === 2. DraftEditModal — Direct Engine TaskOptions Editor (No Mirror Struct) === */

const OPTION_FIELDS: Array<{ key: string; label: string; kind?: "text" | "textarea" | "number" | "headers" | "lines"; rows?: number; placeholder?: string; helperText?: string }> = [
  { key: "url", label: "下载链接" },
  { key: "subworkerCount", label: "单任务线程数", kind: "number" },
  { key: "headers", label: "请求头 (Headers)", kind: "headers", rows: 3, placeholder: "Referer: https://example.com\nCookie: ...", helperText: "每行一个 Header: Value" },
  { key: "clientProfile", label: "客户端指纹 (Client Profile)" },
  { key: "userAgent", label: "User-Agent" },
  { key: "recordLimit", label: "直播录制时长限制 (HH:MM:SS)", placeholder: "01:00:00" },
  { key: "decryptionKeys", label: "解密密钥 (Decryption Keys)", kind: "lines", rows: 2, helperText: "每行一个 KID:KEY" },
  { key: "decryptionKeyFile", label: "解密密钥文件路径" },
  { key: "muxImports", label: "混流导入 (Mux Imports)", kind: "lines", rows: 2, helperText: "每行一条混流参数" },
];

const BOOL_FIELDS = [
  { key: "isSourceEnabled", label: "附带 LaTeX 源码" },
  { key: "isBibtexEnabled", label: "附带 BibTeX 引用" },
] as const;

const splitLines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);
const formatField = (val: unknown, kind?: string): string =>
  kind === "headers" && val && typeof val === "object"
    ? Object.entries(val as Record<string, string>).map(([k, v]) => `${k}: ${v}`).join("\n")
    : kind === "lines" && Array.isArray(val)
      ? val.join("\n")
      : String(val ?? "");

export interface DraftEditModalProps {
  open: boolean;
  item: DraftItem | null;
  onClose: () => void;
  onOpenFiles?: () => void;
}

export function DraftEditModal({ open, item, onClose, onOpenFiles }: DraftEditModalProps) {
  const showSnackbar = useAppStore((s) => s.showSnackbar);
  const preBlockRange = useAppStore((s) => s.settingRanges["preBlockNum"]) || { min: 1, max: 64 };
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [opts, setOpts] = useState<Record<string, unknown> | null>(null);
  const [textDrafts, setTextDrafts] = useState<Record<string, string>>({});
  const [folderPickerOpen, setFolderPickerOpen] = useState(false);

  const load = async (url: string) => {
    setLoading(true);
    setError(null);
    try {
      const raw = (await bridge.query<Record<string, unknown>>("draftOptions", url)) || {};
      const pf = raw.packFields && typeof raw.packFields === "object" ? (raw.packFields as Record<string, unknown>) : {};
      const data: Record<string, unknown> = { ...pf, ...raw };
      setOpts(data);
      const nextText: Record<string, string> = {};
      for (const f of OPTION_FIELDS) if (data[f.key] != null) nextText[f.key] = formatField(data[f.key], f.kind);
      setTextDrafts(nextText);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setOpts(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (open && item) void load(item.url);
    else if (!open) { setOpts(null); setError(null); }
  }, [open, item?.url]);

  if (!item) return null;
  const packUi = getPackUi(item.packId);
  const streams = Array.isArray(opts?.streams) ? (opts.streams as DraftOption[]) : [];

  const handleSave = async () => {
    if (!opts || saving) return;
    setError(null);
    const folder = String(opts.outputFolder ?? "").trim();
    if (!isValidPath(folder)) return setError("保存路径必须为有效路径");

    const payload: Record<string, unknown> = { outputFolder: folder };
    for (const f of OPTION_FIELDS) {
      if (opts[f.key] == null) continue;
      const raw = textDrafts[f.key] ?? "";
      if (f.kind === "headers") {
        const parsed: Record<string, string> = {};
        for (const line of splitLines(raw)) {
          const idx = line.indexOf(":");
          if (idx <= 0) return setError("请求头格式错误，请使用每行 `Header: Value` 格式");
          parsed[line.slice(0, idx).trim()] = line.slice(idx + 1).trim();
        }
        payload[f.key] = parsed;
      } else if (f.kind === "number") {
        const n = Number.parseInt(raw.trim(), 10);
        if (Number.isNaN(n) || n < preBlockRange.min || n > preBlockRange.max) return setError(`连接数必须在 ${preBlockRange.min} 到 ${preBlockRange.max} 之间`);
        payload[f.key] = n;
      } else if (f.kind === "lines") {
        payload[f.key] = splitLines(raw);
      } else {
        payload[f.key] = f.key === "url" ? raw.trim() : raw;
      }
    }
    if (opts.selectVideo != null) payload.selectVideo = String(opts.selectVideo);
    for (const b of BOOL_FIELDS) if (typeof opts[b.key] === "boolean") payload[b.key] = opts[b.key];

    setSaving(true);
    try {
      await bridge.invoke("applyDraftEdit", item.url, payload);
      showSnackbar("已更新任务高级选项");
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSaving(false);
    }
  };

  return (
    <>
      <Dialog
        open={open}
        onOpenChange={(next) => !next && !saving && onClose()}
        title="高级选项"
        description={item.name || item.url}
        maxWidthClass="max-w-[580px]"
        mobileBottomSheet
        footer={
          <>
            <Button variant="text" onClick={onClose} disabled={saving}>取消</Button>
            <Button variant="filled" onClick={handleSave} disabled={saving || loading || !opts}>{saving ? "保存中..." : "应用更改"}</Button>
          </>
        }
      >
        <div className="space-y-4 pb-2">
          {error && (
            <div className="rounded-[12px] bg-[var(--md-sys-color-error-container)]/50 text-[var(--md-sys-color-error)] text-xs px-3 py-2.5 flex items-center justify-between gap-2">
              <span>{error}</span>
              {!opts && <Button size="sm" variant="text" onClick={() => load(item.url)}>重试</Button>}
            </div>
          )}
          {loading && !opts && (
            <div className="py-10 flex flex-col items-center gap-2 text-xs text-[var(--md-sys-color-on-surface-variant)]">
              <span className="w-5 h-5 rounded-full border-2 border-[var(--md-sys-color-primary)] border-t-transparent animate-spin" />
              <span>正在加载高级选项...</span>
            </div>
          )}

          {opts && (
            <>
              {item.files.length > 1 && onOpenFiles && (
                <button type="button" onClick={onOpenFiles} className="w-full flex items-center justify-between gap-3 rounded-[14px] bg-[var(--md-sys-color-surface)] border border-[var(--md-sys-color-outline-variant)]/50 px-3.5 py-3 text-left hover:bg-[color-mix(in_srgb,var(--md-sys-color-on-surface)_4%,transparent)] transition-colors cursor-pointer">
                  <div>
                    <div className="text-sm font-medium">选择文件 / 分 P</div>
                    <div className="text-xs text-[var(--md-sys-color-on-surface-variant)]">已选 {item.files.filter((f) => f.isSelected).length} / {item.files.length} 个文件</div>
                  </div>
                  <Icon name="chevron_right" size={20} className="text-[var(--md-sys-color-on-surface-variant)]" />
                </button>
              )}

              {packUi?.draftExtra && (
                <div className="rounded-[14px] bg-[var(--md-sys-color-surface)] border border-[var(--md-sys-color-outline-variant)]/50 p-3">
                  {packUi.draftExtra({
                    packFields: item.packFields,
                    url: item.url,
                    send: (action, ...args) => sendDraftAction(item.url, action, ...args),
                  })}
                </div>
              )}

              <div className="flex items-end gap-2">
                <TextField className="flex-1" label="保存目录" value={String(opts.outputFolder ?? "")} onChange={(e) => setOpts((p) => (p ? { ...p, outputFolder: e.target.value } : p))} disabled={saving} />
                <Button variant="tonal" icon={<Icon name="folder_open" size={18} />} onClick={() => setFolderPickerOpen(true)} disabled={saving} className="h-11 shrink-0">浏览</Button>
              </div>

              {streams.length > 0 && (
                <SelectField label="视频流 / 清晰度" value={String(opts.selectVideo ?? "")} onChange={(e) => setOpts((p) => (p ? { ...p, selectVideo: e.target.value } : p))} disabled={saving} options={streams.map((s) => ({ value: s.key, label: formatOptionLabel(s) }))} />
              )}

              {OPTION_FIELDS.map((f) => {
                if (opts[f.key] == null) return null;
                const val = textDrafts[f.key] ?? "";
                const onChange = (v: string) => setTextDrafts((p) => ({ ...p, [f.key]: v }));
                if (f.kind === "headers" || f.kind === "lines") {
                  return <TextArea key={f.key} label={f.label} rows={f.rows} placeholder={f.placeholder} helperText={f.helperText} value={val} onChange={(e) => onChange(e.target.value)} disabled={saving} />;
                }
                if (f.kind === "number") {
                  return <TextField key={f.key} label={`${f.label} (${preBlockRange.min}–${preBlockRange.max})`} type="number" min={preBlockRange.min} max={preBlockRange.max} value={val} onChange={(e) => onChange(e.target.value)} disabled={saving} />;
                }
                return <TextField key={f.key} label={f.label} placeholder={f.placeholder} value={val} onChange={(e) => onChange(e.target.value)} disabled={saving} />;
              })}

              {BOOL_FIELDS.map((f) =>
                typeof opts[f.key] === "boolean" ? (
                  <div key={f.key} className="flex items-center justify-between min-h-[44px] px-1">
                    <span className="text-sm">{f.label}</span>
                    <Switch checked={Boolean(opts[f.key])} onCheckedChange={(v) => setOpts((p) => (p ? { ...p, [f.key]: v } : p))} disabled={saving} />
                  </div>
                ) : null
              )}
            </>
          )}
        </div>
      </Dialog>

      <NasFolderPicker open={folderPickerOpen} onOpenChange={setFolderPickerOpen} initialPath={String(opts?.outputFolder ?? "")} onSelect={(p) => setOpts((prev) => (prev ? { ...prev, outputFolder: p } : prev))} />
    </>
  );
}
