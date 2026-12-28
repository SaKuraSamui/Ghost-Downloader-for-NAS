import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent, type MouseEvent } from "react";
import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { useShallow } from "zustand/react/shallow";
import { bridge } from "../bridge/client";
import { useAppStore } from "../bridge/store";
import { translate } from "../i18n";
import type { SortField, TaskUiState } from "../types/bridge";
import { formatSpeed } from "../utils/format";
import { Icon } from "../components/md3/Icon";
import { Button, IconButton } from "../components/md3/Button";
import { Chip, SegmentedButtonGroup } from "../components/md3/Chip";
import { TaskCard } from "../components/tasks/TaskCard";
import { TaskDetailSheet } from "../components/tasks/TaskDetailSheet";
import { ChecksumDialog, DeleteTasksDialog, SpeedLimitDialog } from "../components/tasks/TaskDialogs";

type FilterMode = "all" | "active" | "completed";
const SORT_OPTIONS: Array<[SortField, string]> = [["created", "创建时间"], ["name", "名称"], ["size", "文件大小"], ["progress", "进度"], ["speed", "速度"]];
const MENU_CLS = "z-50 min-w-[168px] rounded-[16px] bg-[var(--md-sys-color-surface-container-high)] p-1.5 shadow-[var(--md-sys-elevation-3)] border border-[var(--md-sys-color-outline-variant)]/40 text-sm";
const ITEM_CLS = "flex items-center justify-between gap-2.5 px-3 py-2.5 rounded-[10px] hover:bg-[var(--md-sys-color-surface-container-highest)] outline-none cursor-pointer";

export interface TasksViewProps {
  onOpenDraftWithUrls: (urls?: string) => void;
  onSelectingChange?: (selecting: boolean) => void;
}

export function TasksView({ onOpenDraftWithUrls, onSelectingChange }: TasksViewProps) {
  const {
    language, tasks, hasLoadedTasks, isSpeedLimitEnabled, shouldDeleteFilesOnRemove,
    categories, sortField, sortDesc, setSort,
    activeSectionOpen, completedSectionOpen, toggleActiveSection, toggleCompletedSection,
    selectedTaskId, setSelectedTaskId, showSnackbar, safeInvoke,
  } = useAppStore(useShallow((s) => ({
    language: s.language,
    tasks: s.tasks,
    hasLoadedTasks: s.hasLoadedTasks,
    isSpeedLimitEnabled: Boolean(s.settings?.isSpeedLimitEnabled),
    shouldDeleteFilesOnRemove: Boolean(s.settings?.shouldDeleteFilesOnRemove),
    categories: s.categories,
    sortField: s.sortField,
    sortDesc: s.sortDesc,
    setSort: s.setSort,
    activeSectionOpen: s.activeSectionOpen,
    completedSectionOpen: s.completedSectionOpen,
    toggleActiveSection: s.toggleActiveSection,
    toggleCompletedSection: s.toggleCompletedSection,
    selectedTaskId: s.selectedTaskId,
    setSelectedTaskId: s.setSelectedTaskId,
    showSnackbar: s.showSnackbar,
    safeInvoke: s.safeInvoke,
  })));

  const [filter, setFilter] = useState<FilterMode>("all");
  const [query, setQuery] = useState("");
  const [mobileSearchOpen, setMobileSearchOpen] = useState(false);
  const [categoryFilter, setCategoryFilter] = useState<string | null>(null);
  const [isSelecting, setIsSelecting] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const lastClickedIdRef = useRef<string | null>(null);
  const [draggingOver, setDraggingOver] = useState(false);
  const [deleteIds, setDeleteIds] = useState<string[]>([]);
  const [speedDialogOpen, setSpeedDialogOpen] = useState(false);
  const [checksumTarget, setChecksumTarget] = useState<{ id: string; computed: string[] } | null>(null);

  useEffect(() => { onSelectingChange?.(isSelecting); return () => onSelectingChange?.(false); }, [isSelecting, onSelectingChange]);

  const totalSpeed = useMemo(() => tasks.reduce((s, t) => s + (t.status === "RUNNING" ? t.speed || 0 : 0), 0), [tasks]);

  const filteredTasks = useMemo(() => {
    const q = query.trim().toLowerCase();
    const dir = sortDesc ? -1 : 1;
    return tasks
      .filter((t) =>
        (filter !== "active" || t.status !== "COMPLETED") &&
        (filter !== "completed" || t.status === "COMPLETED") &&
        (categoryFilter === null || t.categoryId === categoryFilter) &&
        (!q || t.name.toLowerCase().includes(q) || t.url.toLowerCase().includes(q))
      )
      .sort((a, b) => {
        if (sortField === "name") return a.name.localeCompare(b.name) * dir;
        if (sortField === "size") return ((a.fileSize || 0) - (b.fileSize || 0)) * dir;
        if (sortField === "progress") return ((a.progress || 0) - (b.progress || 0)) * dir;
        if (sortField === "speed") return ((a.speed || 0) - (b.speed || 0)) * dir;
        return ((a.createdAt || 0) - (b.createdAt || 0)) * dir;
      });
  }, [tasks, filter, query, categoryFilter, sortField, sortDesc]);

  const activeTasks = useMemo(() => filteredTasks.filter((t) => t.status !== "COMPLETED"), [filteredTasks]);
  const completedTasks = useMemo(() => filteredTasks.filter((t) => t.status === "COMPLETED"), [filteredTasks]);
  const orderedIds = useMemo(() => filteredTasks.map((t) => t.id), [filteredTasks]);
  const categoryMap = useMemo(
    () => new Map(categories.categories.map((c) => [c.categoryId, c])),
    [categories.categories]
  );
  const orderedIdsRef = useRef(orderedIds);
  orderedIdsRef.current = orderedIds;

  useEffect(() => {
    const inInput = (el: EventTarget | null) => {
      const t = el as HTMLElement | null;
      return Boolean(t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable));
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && isSelecting) { setIsSelecting(false); setSelectedIds(new Set()); }
      if (!inInput(e.target) && (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "a") {
        e.preventDefault(); setIsSelecting(true); setSelectedIds(new Set(orderedIds));
      }
    };
    const onPaste = (e: ClipboardEvent) => {
      if (inInput(e.target)) return;
      const text = e.clipboardData?.getData("text/plain")?.trim();
      if (text && /^(https?:\/\/|magnet:\?|ed2k:\/\/|ftp:\/\/)/i.test(text)) { e.preventDefault(); onOpenDraftWithUrls(text); }
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("paste", onPaste);
    return () => { window.removeEventListener("keydown", onKeyDown); window.removeEventListener("paste", onPaste); };
  }, [isSelecting, orderedIds, onOpenDraftWithUrls]);

  const handleSelectClick = useCallback((taskId: string, e: MouseEvent) => {
    setIsSelecting(true);
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (e.shiftKey && lastClickedIdRef.current) {
        const ids = orderedIdsRef.current;
        const [a, b] = [ids.indexOf(lastClickedIdRef.current), ids.indexOf(taskId)];
        if (a >= 0 && b >= 0) { for (let i = Math.min(a, b); i <= Math.max(a, b); i++) next.add(ids[i]); return next; }
      }
      next.has(taskId) ? next.delete(taskId) : next.add(taskId);
      return next;
    });
    lastClickedIdRef.current = taskId;
  }, []);

  const handleOpenDetail = useCallback((taskId: string) => setSelectedTaskId(taskId), [setSelectedTaskId]);
  const handleRequestDelete = useCallback((taskId: string) => setDeleteIds([taskId]), []);
  const handleRequestChecksum = useCallback((taskId: string, computed: string[]) => setChecksumTarget({ id: taskId, computed }), []);

  const handleDrop = (e: DragEvent) => {
    e.preventDefault(); setDraggingOver(false);
    const text = (e.dataTransfer.getData("text/uri-list") || e.dataTransfer.getData("text/plain")).trim();
    if (text) onOpenDraftWithUrls(text);
  };

  const runBridge = async (fn: () => Promise<void>) => {
    try { await fn(); } catch (err) { showSnackbar(err instanceof Error ? err.message : String(err)); }
  };

  const sortMenuContent = (
    <DropdownMenu.Portal>
      <DropdownMenu.Content align="end" sideOffset={4} className={MENU_CLS}>
        {SORT_OPTIONS.map(([field, label]) => (
          <DropdownMenu.Item key={field} onSelect={() => setSort(field, sortField === field ? !sortDesc : true)} className={ITEM_CLS}>
            <span>{label}</span>
            {sortField === field && <span className="text-xs font-medium text-[var(--md-sys-color-primary)]">{sortDesc ? "↓" : "↑"}</span>}
          </DropdownMenu.Item>
        ))}
      </DropdownMenu.Content>
    </DropdownMenu.Portal>
  );

  const renderTaskCard = (task: TaskUiState) => (
    <TaskCard
      key={task.id} task={task}
      category={categoryMap.get(task.categoryId)}
      isCategoryEnabled={categories.isEnabled} isSelecting={isSelecting} isSelected={selectedIds.has(task.id)}
      onSelectClick={handleSelectClick}
      onOpenDetail={handleOpenDetail}
      onRequestDelete={handleRequestDelete}
      onRequestChecksum={handleRequestChecksum}
    />
  );

  const filterOpts: Array<{ value: FilterMode; label: string }> = [
    { value: "all", label: translate(language, "filterAll") },
    { value: "active", label: translate(language, "filterActive") },
    { value: "completed", label: translate(language, "filterCompleted") },
  ];

  const sections = [
    { show: filter !== "completed" && activeTasks.length > 0, title: translate(language, "activeSection"), open: activeSectionOpen, toggle: toggleActiveSection, list: activeTasks },
    { show: filter !== "active" && completedTasks.length > 0, title: translate(language, "completedSection"), open: completedSectionOpen, toggle: toggleCompletedSection, list: completedTasks },
  ];

  return (
    <div className="relative flex flex-col h-full min-h-0" onDragOver={(e) => { e.preventDefault(); setDraggingOver(true); }} onDragLeave={() => setDraggingOver(false)} onDrop={handleDrop}>
      {draggingOver && (
        <div className="absolute inset-3 z-30 rounded-[24px] border-2 border-dashed border-[var(--md-sys-color-primary)] bg-[var(--md-sys-color-primary-container)]/35 flex items-center justify-center pointer-events-none">
          <div className="px-5 py-3 rounded-full bg-[var(--md-sys-color-primary)] text-[var(--md-sys-color-on-primary)] font-medium text-sm shadow-[var(--md-sys-elevation-2)]">释放下载链接以解析并添加任务</div>
        </div>
      )}

      {/* Mobile Android MD3 TopAppBar (<768px) */}
      <div className="md:hidden shrink-0">
        <header className={`flex items-center gap-1 px-2 min-h-[64px] transition-colors duration-200 ${isSelecting ? "bg-[var(--md-sys-color-secondary-container)] text-[var(--md-sys-color-on-secondary-container)]" : "bg-[var(--md-sys-color-surface)] text-[var(--md-sys-color-on-surface)]"}`}>
          {mobileSearchOpen ? (
            <>
              <IconButton label="Back" onClick={() => { setMobileSearchOpen(false); setQuery(""); }}><Icon name="arrow_back" size={22} /></IconButton>
              <input type="text" autoFocus value={query} onChange={(e) => setQuery(e.target.value)} placeholder={translate(language, "searchTasks")} className="flex-1 min-w-0 bg-transparent text-base focus:outline-none placeholder:text-[var(--md-sys-color-on-surface-variant)]" />
              {query && <IconButton label="Clear" onClick={() => setQuery("")}><Icon name="close" size={20} /></IconButton>}
            </>
          ) : isSelecting ? (
            <>
              <IconButton label={translate(language, "actionCancel")} onClick={() => { setIsSelecting(false); setSelectedIds(new Set()); }}><Icon name="close" size={22} /></IconButton>
              <span className="flex-1 text-lg font-medium truncate px-1">{translate(language, "selectedCount", { n: selectedIds.size })}</span>
              <IconButton label={translate(language, "searchTasks")} onClick={() => setMobileSearchOpen(true)}><Icon name="search" size={22} /></IconButton>
              <DropdownMenu.Root>
                <DropdownMenu.Trigger asChild><IconButton label={translate(language, "sort")}><Icon name="sort" size={22} /></IconButton></DropdownMenu.Trigger>
                {sortMenuContent}
              </DropdownMenu.Root>
            </>
          ) : (
            <>
              <h1 className="text-[22px] font-medium tracking-tight pl-2.5 pr-2 truncate">{translate(language, "navTasks")}</h1>
              <div className="flex-1" />
              <button type="button" onClick={() => setSpeedDialogOpen(true)} className="inline-flex items-center gap-1 h-10 px-2.5 rounded-[10px] text-xs font-semibold text-[var(--md-sys-color-primary)] hover:bg-[color-mix(in_srgb,var(--md-sys-color-primary)_8%,transparent)] tabular-nums cursor-pointer shrink-0" title={translate(language, "speedLimitTitle")}>
                <Icon name="download" size={16} />
                <span>{isSpeedLimitEnabled ? `${formatSpeed(totalSpeed)} (限)` : formatSpeed(totalSpeed)}</span>
              </button>
              <IconButton label={translate(language, "searchTasks")} onClick={() => setMobileSearchOpen(true)}><Icon name="search" size={22} /></IconButton>
              <DropdownMenu.Root>
                <DropdownMenu.Trigger asChild><IconButton label="更多"><Icon name="more_vert" size={22} /></IconButton></DropdownMenu.Trigger>
                <DropdownMenu.Portal>
                  <DropdownMenu.Content align="end" sideOffset={4} className={`${MENU_CLS} min-w-[184px]`}>
                    <DropdownMenu.Item onSelect={() => void safeInvoke("resumeAll")} className={ITEM_CLS}><span className="flex items-center gap-2.5"><Icon name="play" size={18} />{translate(language, "startAll")}</span></DropdownMenu.Item>
                    <DropdownMenu.Item onSelect={() => void safeInvoke("pauseAll")} className={ITEM_CLS}><span className="flex items-center gap-2.5"><Icon name="pause" size={18} />{translate(language, "pauseAll")}</span></DropdownMenu.Item>
                    <DropdownMenu.Separator className="my-1 h-px bg-[var(--md-sys-color-outline-variant)]/50" />
                    <DropdownMenu.Item onSelect={() => { setIsSelecting(true); setSelectedIds(new Set()); }} className={ITEM_CLS}><span className="flex items-center gap-2.5"><Icon name="checklist" size={18} />{translate(language, "actionSelect")}</span></DropdownMenu.Item>
                    <DropdownMenu.Separator className="my-1 h-px bg-[var(--md-sys-color-outline-variant)]/50" />
                    <div className="px-3 py-1 text-[11px] font-semibold text-[var(--md-sys-color-on-surface-variant)]">{translate(language, "sort")}</div>
                    {SORT_OPTIONS.map(([field, label]) => (
                      <DropdownMenu.Item key={field} onSelect={() => setSort(field, sortField === field ? !sortDesc : true)} className={ITEM_CLS}>
                        <span>{label}</span>
                        {sortField === field && <span className="text-xs font-medium text-[var(--md-sys-color-primary)]">{sortDesc ? "↓" : "↑"}</span>}
                      </DropdownMenu.Item>
                    ))}
                  </DropdownMenu.Content>
                </DropdownMenu.Portal>
              </DropdownMenu.Root>
            </>
          )}
        </header>
        <div className="flex items-center gap-2 px-4 pb-2.5 overflow-x-auto no-scrollbar">
          {filterOpts.map((o) => <Chip key={o.value} label={o.label} selected={filter === o.value} onClick={() => setFilter(o.value)} className="shrink-0" />)}
          {categories.isEnabled && categories.categories.map((cat) => (
            <Chip key={cat.categoryId} label={cat.name} selected={categoryFilter === cat.categoryId} onClick={() => setCategoryFilter(categoryFilter === cat.categoryId ? null : cat.categoryId)} className="shrink-0" />
          ))}
        </div>
      </div>

      {/* Desktop Header & Toolbar (>=768px) */}
      <div className="hidden md:flex items-center justify-between gap-3 px-7 pt-5 pb-3 shrink-0">
        <h1 className="text-2xl font-medium tracking-tight">{translate(language, "navTasks")}</h1>
        <div className="flex items-center gap-2 h-11 w-[300px] px-4 rounded-full bg-[var(--md-sys-color-surface-container-high)]">
          <Icon name="search" size={20} className="text-[var(--md-sys-color-on-surface-variant)]" />
          <input type="text" value={query} onChange={(e) => setQuery(e.target.value)} placeholder={translate(language, "searchTasks")} className="flex-1 bg-transparent text-sm focus:outline-none placeholder:text-[var(--md-sys-color-on-surface-variant)]" />
          {query && <button type="button" onClick={() => setQuery("")} className="text-[var(--md-sys-color-on-surface-variant)] cursor-pointer"><Icon name="close" size={18} /></button>}
        </div>
      </div>

      <div className="hidden md:flex flex-wrap items-center gap-2 px-7 pb-3 shrink-0">
        <SegmentedButtonGroup<FilterMode> value={filter} onChange={setFilter} options={filterOpts} />
        <Button size="sm" variant="tonal" icon={<Icon name="play" size={16} />} onClick={() => void safeInvoke("resumeAll")}>{translate(language, "startAll")}</Button>
        <Button size="sm" variant="tonal" icon={<Icon name="pause" size={16} />} onClick={() => void safeInvoke("pauseAll")}>{translate(language, "pauseAll")}</Button>
        <IconButton size="sm" variant={isSelecting ? "tonal" : "standard"} label={translate(language, "actionSelect")} onClick={() => { setIsSelecting((v) => !v); setSelectedIds(new Set()); }}><Icon name="checklist" size={19} /></IconButton>
        <div className="flex-1" />
        <Chip label={isSpeedLimitEnabled ? `${formatSpeed(totalSpeed)} (限速)` : formatSpeed(totalSpeed)} selected={isSpeedLimitEnabled} icon={<Icon name="speed" size={15} />} onClick={() => setSpeedDialogOpen(true)} />
        <DropdownMenu.Root>
          <DropdownMenu.Trigger asChild><Button size="sm" variant="outlined" icon={<Icon name="sort" size={16} />}>{translate(language, "sort")}</Button></DropdownMenu.Trigger>
          {sortMenuContent}
        </DropdownMenu.Root>
        {categories.isEnabled && categories.categories.length > 0 && (
          <DropdownMenu.Root>
            <DropdownMenu.Trigger asChild>
              <Button size="sm" variant="outlined" icon={<Icon name="filter" size={16} />}>
                {categoryFilter === null ? translate(language, "category") : categoryMap.get(categoryFilter)?.name || translate(language, "uncategorized")}
              </Button>
            </DropdownMenu.Trigger>
            <DropdownMenu.Portal>
              <DropdownMenu.Content align="end" sideOffset={4} className={MENU_CLS}>
                <DropdownMenu.Item onSelect={() => setCategoryFilter(null)} className={ITEM_CLS}>{translate(language, "allCategories")}</DropdownMenu.Item>
                {categories.categories.map((cat) => <DropdownMenu.Item key={cat.categoryId} onSelect={() => setCategoryFilter(cat.categoryId)} className={ITEM_CLS}>{cat.name}</DropdownMenu.Item>)}
              </DropdownMenu.Content>
            </DropdownMenu.Portal>
          </DropdownMenu.Root>
        )}
      </div>

      {/* Task List */}
      <div className="flex-1 overflow-y-auto px-3 md:px-7 pb-32 md:pb-8">
        {filteredTasks.length === 0 ? (
          <div className="h-full min-h-[280px] flex flex-col items-center justify-center text-center px-6">
            <div className="w-20 h-20 rounded-[28px] bg-[var(--md-sys-color-primary-container)]/65 text-[var(--md-sys-color-on-primary-container)] flex items-center justify-center mb-4">
              <Icon name="download" size={34} />
            </div>
            <div className="text-base font-medium text-[var(--md-sys-color-on-surface)]">
              {!hasLoadedTasks ? "正在连接下载引擎…" : query ? translate(language, "emptySearch") : translate(language, "emptyTasks")}
            </div>
            {hasLoadedTasks && !query && (
              <>
                <p className="hidden md:block text-xs text-[var(--md-sys-color-on-surface-variant)] mt-1.5 max-w-sm">{translate(language, "emptyTasksHint")}</p>
                <p className="md:hidden text-xs text-[var(--md-sys-color-on-surface-variant)] mt-1.5 max-w-xs leading-relaxed">点击右下角 + 按钮或下方按钮添加下载任务</p>
                <Button variant="tonal" icon={<Icon name="add" size={18} />} onClick={() => onOpenDraftWithUrls()} className="mt-5">{translate(language, "newTask")}</Button>
              </>
            )}
          </div>
        ) : (
          <div className="space-y-3">
            {sections.filter((s) => s.show).map((s) => (
              <div key={s.title} className="space-y-2">
                <button type="button" onClick={s.toggle} className="w-full flex items-center justify-between min-h-[44px] px-2 text-[13px] font-semibold text-[var(--md-sys-color-on-surface)] cursor-pointer">
                  <div className="flex items-center gap-2">
                    <span>{s.title}</span>
                    <span className="text-[var(--md-sys-color-on-surface-variant)] font-normal">{s.list.length}</span>
                  </div>
                  <Icon name={s.open ? "chevron_down" : "chevron_right"} size={20} className="text-[var(--md-sys-color-on-surface-variant)]" />
                </button>
                {s.open && <div className="space-y-2.5">{s.list.map(renderTaskCard)}</div>}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Floating TaskSelectionBar */}
      {isSelecting && (
        <div className="fixed left-1/2 -translate-x-1/2 z-40 flex items-center gap-1 px-2.5 py-1.5 rounded-full bg-[var(--md-sys-color-surface-container-high)] shadow-[var(--md-sys-elevation-3)] border border-[var(--md-sys-color-outline-variant)]/50 bottom-[calc(5.25rem+env(safe-area-inset-bottom))] md:bottom-6">
          <IconButton label={translate(language, "actionResume")} disabled={!selectedIds.size} onClick={() => runBridge(async () => { for (const id of selectedIds) await bridge.invoke("resume", id); })}><Icon name="play" size={20} /></IconButton>
          <IconButton label={translate(language, "actionPause")} disabled={!selectedIds.size} onClick={() => runBridge(async () => { for (const id of selectedIds) await bridge.invoke("pause", id); })}><Icon name="pause" size={20} /></IconButton>
          <IconButton label={translate(language, "deleteSelected")} disabled={!selectedIds.size} onClick={() => setDeleteIds(Array.from(selectedIds))}><Icon name="delete" size={20} className="text-[var(--md-sys-color-error)]" /></IconButton>
          <DropdownMenu.Root>
            <DropdownMenu.Trigger asChild><IconButton label="更多选择操作"><Icon name="more_vert" size={20} /></IconButton></DropdownMenu.Trigger>
            <DropdownMenu.Portal>
              <DropdownMenu.Content side="top" align="end" sideOffset={8} className={MENU_CLS}>
                <DropdownMenu.Item onSelect={() => setSelectedIds(new Set(orderedIds))} className={ITEM_CLS}>{translate(language, "selectAll")}</DropdownMenu.Item>
                <DropdownMenu.Item onSelect={() => setSelectedIds(new Set(orderedIds.filter((id) => !selectedIds.has(id))))} className={ITEM_CLS}>{translate(language, "invertSelection")}</DropdownMenu.Item>
              </DropdownMenu.Content>
            </DropdownMenu.Portal>
          </DropdownMenu.Root>
        </div>
      )}

      <TaskDetailSheet taskId={selectedTaskId} onClose={() => setSelectedTaskId(null)} onRequestDelete={(id) => setDeleteIds([id])} onRequestChecksum={(id, computed) => setChecksumTarget({ id, computed })} />
      <DeleteTasksDialog
        open={deleteIds.length > 0} count={deleteIds.length} defaultDeleteFiles={shouldDeleteFilesOnRemove}
        onOpenChange={(o) => !o && setDeleteIds([])}
        onConfirm={(del) => {
          const ids = deleteIds;
          runBridge(async () => {
            await bridge.invoke("delete", ids, del);
            setSelectedIds(new Set()); setIsSelecting(false);
            if (selectedTaskId && ids.includes(selectedTaskId)) setSelectedTaskId(null);
          });
        }}
      />
      <SpeedLimitDialog open={speedDialogOpen} onOpenChange={setSpeedDialogOpen} />
      <ChecksumDialog open={Boolean(checksumTarget)} computed={checksumTarget?.computed ?? []} onOpenChange={(o) => !o && setChecksumTarget(null)} onSelectAlgorithm={(alg) => checksumTarget && void safeInvoke("startChecksum", checksumTarget.id, alg)} />
    </div>
  );
}
