import { useEffect, useState, type ReactNode } from "react";
import { bridge, resolveApiUrl } from "../../bridge/client";
import { useAppStore } from "../../bridge/store";
import { translate } from "../../i18n";
import { BUILTIN_PACKS, formatPackDisplayName, getPackUi, SchemaPackSettings } from "../../packs/registry";
import type { LanguageCode, ReleaseNotes, SettingRange, Settings, ThemeMode } from "../../types/bridge";
import { copyToClipboard } from "../../utils/clipboard";
import { formatTaskError } from "../../utils/format";
import { Button, IconButton } from "../md3/Button";
import { Dialog } from "../md3/Dialog";
import { Icon } from "../md3/Icon";
import {
  NumberSettingRow, RadioSettingRow, SelectSettingRow, SettingRowBase,
  SettingSection, SwitchSettingRow, TextSettingRow,
} from "../md3/SegmentedList";
import { TextField } from "../md3/TextField";
import { NasFolderPicker } from "../common/NasFolderPicker";

interface SectionProps { activeAnchor: string | null }

type FieldSpec =
  | { type: "switch"; key: keyof Settings; title: string; subtitle?: string }
  | { type: "number"; key: keyof Settings; title: string; subtitle?: string; fallback: number; min: number; max: number; unit?: string; rangeKey?: string; scale?: number }
  | { type: "text"; key: keyof Settings; title: string; subtitle?: string; placeholder?: string; isSecret?: boolean; trailingExtra?: ReactNode }
  | { type: "select"; key: keyof Settings; title: string; subtitle?: string; fallback: string; options: Array<{ value: string; label: string }> };

function FieldList({ fields, settings, ranges, update, activeAnchor }: {
  fields: FieldSpec[]; settings: Settings; ranges?: Record<string, SettingRange>;
  update: (key: string, val: unknown) => Promise<void>; activeAnchor: string | null;
}) {
  return (
    <>
      {fields.map((f) => {
        const k = String(f.key);
        const raw = settings[f.key];
        if (f.type === "switch") return <SwitchSettingRow key={k} title={f.title} subtitle={f.subtitle} checked={Boolean(raw)} onCheckedChange={(v) => update(k, v)} activeAnchor={activeAnchor} />;
        if (f.type === "select") return <SelectSettingRow key={k} title={f.title} subtitle={f.subtitle} value={String(raw ?? f.fallback)} options={f.options} onChange={(v) => update(k, v)} activeAnchor={activeAnchor} />;
        if (f.type === "number") {
          const r = f.rangeKey ? ranges?.[f.rangeKey] : undefined;
          const s = f.scale ?? 1;
          return <NumberSettingRow key={k} title={f.title} subtitle={f.subtitle} unit={f.unit} value={Math.round(((raw as number | undefined) ?? f.fallback) / s)} min={r?.min ?? f.min} max={r?.max ?? f.max} onCommit={(v) => update(k, v * s)} activeAnchor={activeAnchor} />;
        }
        return <TextSettingRow key={k} title={f.title} subtitle={f.subtitle} value={String(raw ?? "")} placeholder={f.placeholder} isSecret={f.isSecret} trailingExtra={f.trailingExtra} onCommit={(v) => update(k, v)} activeAnchor={activeAnchor} />;
      })}
    </>
  );
}

const DOWNLOAD_GENERAL_FIELDS: FieldSpec[] = [
  { type: "number", key: "maxTaskNum", rangeKey: "maxTaskNum", title: "最大任务数", subtitle: "最多能同时进行的任务数量", fallback: 3, min: 1, max: 20 },
  { type: "number", key: "preBlockNum", rangeKey: "preBlockNum", title: "预分配线程数", subtitle: "线程越多下载越快，过大可能触发服务器限流", fallback: 8, min: 1, max: 256 },
  { type: "switch", key: "autoSpeedUp", title: "自动提速", subtitle: "实时检测各线程效率并自动调整线程数" },
  { type: "number", key: "maxReassignSize", title: "最小再分配大小", subtitle: "线程剩余量大于此值时允许重新分配", unit: "KB", fallback: 512, min: 64, max: 65536 },
  { type: "switch", key: "isSpeedLimitEnabled", title: "启用全局限速", subtitle: "开启后所有下载任务共享全局速度上限" },
  { type: "number", key: "speedLimitation", title: "下载限速", unit: "KB/s", fallback: 4194304, min: 1, max: 102400, scale: 1024 },
];

const DOWNLOAD_FILE_FIELDS: FieldSpec[] = [
  { type: "select", key: "nameConflict", title: "同名文件处理", subtitle: "下载目录已有同名文件时的策略", fallback: "keepBoth", options: [{ value: "keepBoth", label: "保留两者" }, { value: "overwrite", label: "覆盖" }, { value: "ask", label: "每次询问" }] },
  { type: "switch", key: "shouldPreserveLastModified", title: "保留文件修改时间", subtitle: "下载完成后写入服务器返回的 Last-Modified" },
  { type: "switch", key: "shouldRemoveMissingTasks", title: "自动移除缺失的任务", subtitle: "文件被移动或删除时自动从已完成列表移除" },
  { type: "switch", key: "shouldDeleteFilesOnRemove", title: "删除任务时默认勾选删除文件" },
];

const ARIA2_FIELDS: FieldSpec[] = [
  { type: "switch", key: "isAria2RpcEnabled", title: "启用 Aria2 RPC" },
  { type: "number", key: "aria2RpcPort", title: "RPC 监听端口", fallback: 16800, min: 1024, max: 65535 },
  { type: "text", key: "aria2RpcToken", title: "RPC 密钥 (Token)", subtitle: "建议在局域网或公网访问时设置强密钥", isSecret: true },
];

const NETWORK_SWITCH_FIELDS: FieldSpec[] = [
  { type: "switch", key: "shouldVerifySsl", title: "验证 SSL 证书", subtitle: "下载遇到自签名证书报错时可关闭此项" },
  { type: "switch", key: "shouldUseSystemDns", title: "使用系统 DNS", subtitle: "兼容 TUN、VPN 与旁路由透明代理环境" },
];

const LoadingPlaceholder = () => (
  <div className="rounded-[20px] bg-[var(--md-sys-color-surface-container-low)] p-6 text-sm text-[var(--md-sys-color-on-surface-variant)]">正在同步引擎配置…</div>
);

export function DownloadSettingsSection({ activeAnchor }: SectionProps) {
  const platform = useAppStore((s) => s.platform);
  const settings = useAppStore((s) => s.settings);
  const ranges = useAppStore((s) => s.settingRanges);
  const updateSetting = useAppStore((s) => s.updateSetting);
  const showSnackbar = useAppStore((s) => s.showSnackbar);
  const [pickerOpen, setPickerOpen] = useState(false);
  if (!settings) return <LoadingPlaceholder />;

  const defaultDirLabel = platform === "docker" ? "默认挂载目录" : "默认共享目录";
  const handleRestoreDefaultFolder = async () => {
    try {
      const res = await bridge.getNasRoots();
      const target = res.defaultRoot || res.defaultFolder || res.roots?.find((r) => r.isDefault)?.path || res.roots?.[0]?.path;
      if (!target) return showSnackbar(`未获取到${defaultDirLabel}`);
      await updateSetting("downloadFolder", target);
      showSnackbar(`已恢复${defaultDirLabel}：${target}`);
    } catch (err) {
      showSnackbar(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <>
      <SettingSection title="综合下载设置">
        <FieldList fields={DOWNLOAD_GENERAL_FIELDS} settings={settings} ranges={ranges} update={updateSetting} activeAnchor={activeAnchor} />
      </SettingSection>
      <SettingSection title="文件与路径">
        <TextSettingRow
          title="下载路径"
          subtitle="文件默认保存位置（NAS 目录）"
          value={settings.downloadFolder ?? ""}
          onCommit={(v) => updateSetting("downloadFolder", v)}
          activeAnchor={activeAnchor}
          trailingExtra={
            <div className="flex items-center gap-1">
              <IconButton size="sm" variant="tonal" label="浏览 NAS 目录" onClick={() => setPickerOpen(true)}><Icon name="folder_open" size={18} /></IconButton>
              <IconButton size="sm" variant="standard" label={`恢复${defaultDirLabel}`} onClick={handleRestoreDefaultFolder}><Icon name="refresh" size={18} /></IconButton>
            </div>
          }
        />
        <FieldList fields={DOWNLOAD_FILE_FIELDS} settings={settings} update={updateSetting} activeAnchor={activeAnchor} />
      </SettingSection>
      <NasFolderPicker open={pickerOpen} onOpenChange={setPickerOpen} initialPath={settings.downloadFolder} onSelect={(p) => updateSetting("downloadFolder", p)} />
    </>
  );
}

export function CategorySettingsSection({ activeAnchor }: SectionProps) {
  const categories = useAppStore((s) => s.categories);
  const updateSetting = useAppStore((s) => s.updateSetting);
  const showSnackbar = useAppStore((s) => s.showSnackbar);
  const [form, setForm] = useState({ name: "", folder: "", exts: "" });

  const handleAdd = async () => {
    if (!form.name.trim()) return;
    try {
      await bridge.invoke("addCategory", {
        name: form.name.trim(),
        folder: form.folder.trim(),
        icon: "FOLDER",
        extensions: form.exts.split(",").map((s) => s.trim()).filter(Boolean),
      });
      setForm({ name: "", folder: "", exts: "" });
      showSnackbar("分类已添加");
    } catch (err) {
      showSnackbar(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <>
      <SettingSection title="下载分类">
        <SwitchSettingRow title="启用下载分类" subtitle="按文件扩展名自动归类到对应 NAS 子目录" checked={categories.isEnabled} onCheckedChange={(v) => updateSetting("isCategoryEnabled", v)} activeAnchor={activeAnchor} />
      </SettingSection>
      <SettingSection title={`已配置分类 (${categories.categories.length})`}>
        {categories.categories.length === 0 ? (
          <SettingRowBase title="暂无分类" subtitle="在下方添加新分类规则" />
        ) : categories.categories.map((cat) => (
          <SettingRowBase
            key={cat.categoryId}
            title={cat.name}
            subtitle={`${cat.folder || "默认路径"}${cat.extensions?.length ? `，${cat.extensions.join(", ")}` : ""}`}
            leading={<Icon name="folder" size={20} />}
            trailing={<IconButton size="sm" label="删除分类" onClick={() => bridge.invoke("removeCategory", cat.categoryId).catch((e) => showSnackbar(String(e)))}><Icon name="delete" size={18} /></IconButton>}
          />
        ))}
      </SettingSection>
      <SettingSection title="新增分类">
        <div className="bg-[var(--md-sys-color-surface-container-low)] p-4 space-y-3">
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <TextField label="分类名称" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="例如：视频" />
            <TextField label="目标子目录 / 路径" value={form.folder} onChange={(e) => setForm({ ...form, folder: e.target.value })} placeholder="留空则使用默认目录" />
          </div>
          <TextField label="匹配扩展名（逗号分隔）" value={form.exts} onChange={(e) => setForm({ ...form, exts: e.target.value })} placeholder="mp4, mkv, mov, webm" />
          <div className="flex justify-end"><Button size="sm" variant="filled" onClick={handleAdd} disabled={!form.name.trim()}>添加分类</Button></div>
        </div>
      </SettingSection>
    </>
  );
}

export function NetworkSettingsSection({ activeAnchor }: SectionProps) {
  const settings = useAppStore((s) => s.settings);
  const updateSetting = useAppStore((s) => s.updateSetting);
  if (!settings) return <LoadingPlaceholder />;
  const isCustom = settings.proxyServer !== "Off" && settings.proxyServer !== "Auto";
  return (
    <SettingSection title="网络与代理">
      <SelectSettingRow
        title="代理模式"
        value={isCustom ? "Custom" : settings.proxyServer || "Auto"}
        options={[{ value: "Off", label: "关闭代理" }, { value: "Auto", label: "自动检测系统代理" }, { value: "Custom", label: "自定义代理服务器" }]}
        onChange={(v) => updateSetting("proxyServer", v === "Custom" ? settings.recentCustomProxy || "http://127.0.0.1:7890" : v)}
        activeAnchor={activeAnchor}
      />
      {isCustom && (
        <TextSettingRow
          title="代理地址"
          subtitle="支持 http://、https://、socks5://"
          value={settings.proxyServer}
          placeholder="http://127.0.0.1:7890"
          onCommit={(v) => { updateSetting("recentCustomProxy", v); updateSetting("proxyServer", v || "Off"); }}
          activeAnchor={activeAnchor}
        />
      )}
      <FieldList fields={NETWORK_SWITCH_FIELDS} settings={settings} update={updateSetting} activeAnchor={activeAnchor} />
    </SettingSection>
  );
}

interface IdentityPreset {
  name?: string; clientProfile?: string; userAgent?: string; hosts?: string[]; isEnabled?: boolean;
}
interface UpstreamRuntime {
  id: string; name: string; title?: string; description?: string;
  canInstall?: boolean; isInstalled?: boolean; hasUpdate?: boolean;
  isBusy?: boolean; isInstalling?: boolean; progress?: number;
  version?: string; detail?: string; latestVersion?: string; error?: { message?: string; params?: Record<string, unknown> } | null;
}
interface Aria2ListenState { status?: string; port?: number; error?: { message?: string; params?: Record<string, unknown> } | null }

export function IdentitySettingsSection({ activeAnchor }: SectionProps) {
  const settings = useAppStore((s) => s.settings);
  const showSnackbar = useAppStore((s) => s.showSnackbar);
  const [families, setFamilies] = useState<Array<{ family: string; versions?: string[] }>>([]);
  useEffect(() => {
    bridge.query<Array<{ family: string; versions?: string[] }>>("clientProfiles")
      .then((r) => Array.isArray(r) && setFamilies(r)).catch(() => {});
  }, []);

  if (!settings) return <LoadingPlaceholder />;
  const presets = Array.isArray(settings.identityPresets) ? (settings.identityPresets as IdentityPreset[]) : [];

  return (
    <>
      <SettingSection title="身份模拟与请求头预设" description="按域名匹配客户端指纹与 User-Agent，避免部分站点限速或 403 拒绝">
        {presets.length === 0 ? (
          <SettingRowBase title="暂无自定义身份预设" subtitle="当前使用引擎默认浏览器指纹" activeAnchor={activeAnchor} />
        ) : presets.map((p, idx) => (
          <SettingRowBase
            key={`${p.name || "preset"}-${idx}`}
            title={p.name || `预设 #${idx + 1}`}
            subtitle={[p.clientProfile || "raw", p.hosts?.length ? p.hosts.join(", ") : "", p.userAgent || ""].filter(Boolean).join(" / ")}
            activeAnchor={activeAnchor}
            trailing={
              idx === 0
                ? <span className="text-xs font-medium text-[var(--md-sys-color-primary)]">{p.isEnabled === false ? "已禁用" : "优先"}</span>
                : <Button size="sm" variant="tonal" onClick={() => bridge.invoke("setIdentityOrder", idx, 0).then(() => showSnackbar("已设为优先")).catch((e) => showSnackbar(String(e)))}>置顶</Button>
            }
          />
        ))}
      </SettingSection>
      {families.length > 0 && (
        <SettingSection title="内置客户端指纹族" description="引擎支持模拟的 TLS / 浏览器指纹族列表">
          {families.map((f) => (
            <SettingRowBase
              key={f.family}
              title={f.family}
              subtitle={f.versions?.length ? `${f.versions.length} 个可用版本 (${f.versions.slice(0, 3).join(", ")}${f.versions.length > 3 ? "…" : ""})` : "默认版本"}
            />
          ))}
        </SettingSection>
      )}
    </>
  );
}

export function RuntimesSettingsSection({ activeAnchor }: SectionProps) {
  const language = useAppStore((s) => s.language);
  const showSnackbar = useAppStore((s) => s.showSnackbar);
  const [runtimes, setRuntimes] = useState<UpstreamRuntime[]>([]);
  const [loading, setLoading] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      const res = await bridge.query<UpstreamRuntime[]>("runtimes");
      if (Array.isArray(res)) setRuntimes(res);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load().catch(() => {});
    return bridge.observe<UpstreamRuntime[]>("runtimes", (list) => Array.isArray(list) && setRuntimes(list));
  }, []);

  return (
    <SettingSection title="外部运行时" description="管理 FFmpeg、yt-dlp、N_m3u8DL-RE 等辅助下载组件">
      <SettingRowBase
        title="检查运行时状态"
        subtitle="重新扫描 NAS 环境中的可用二进制工具"
        activeAnchor={activeAnchor}
        trailing={<Button size="sm" variant="tonal" disabled={loading} icon={<Icon name="refresh" size={16} />} onClick={() => bridge.invoke("refreshRuntimes").then(load)}>刷新</Button>}
      />
      {runtimes.map((rt) => {
        const title = rt.title || rt.name;
        const subtitle = rt.isInstalling
          ? `正在安装${rt.progress != null ? ` ${Math.round(rt.progress)}%` : "…"}`
          : rt.error?.message
            ? `错误：${formatTaskError(rt.error)}`
            : rt.isInstalled
              ? `已安装 ${rt.version || ""}${rt.hasUpdate && rt.latestVersion ? ` (可更新至 ${rt.latestVersion})` : ""}${rt.detail ? `，${rt.detail}` : ""}`
              : rt.detail || rt.description || "未安装";
        const trailing = rt.isInstalling || rt.isBusy
          ? <span className="text-xs text-[var(--md-sys-color-on-surface-variant)]">{translate(language, "runtimeInstalling")}</span>
          : (!rt.isInstalled || rt.hasUpdate) && rt.canInstall !== false
            ? <Button size="sm" variant={rt.hasUpdate ? "tonal" : "filled"} onClick={() => bridge.invoke("installRuntime", rt.id).then(() => showSnackbar(`开始${rt.hasUpdate ? "更新" : "安装"} ${title}`)).catch((e) => showSnackbar(String(e)))}>{translate(language, rt.hasUpdate ? "runtimeUpdate" : "runtimeInstall")}</Button>
            : rt.isInstalled
              ? <span className="text-xs font-medium text-[var(--md-sys-color-primary)]">{translate(language, "runtimeReady")}</span>
              : <span className="text-xs text-[var(--md-sys-color-on-surface-variant)]">{translate(language, "runtimeManual")}</span>;
        return <SettingRowBase key={rt.id} title={title} subtitle={subtitle} leading={<Icon name="terminal" size={20} />} trailing={trailing} />;
      })}
    </SettingSection>
  );
}

export function ServiceSettingsSection({ activeAnchor }: SectionProps) {
  const platform = useAppStore((s) => s.platform);
  const language = useAppStore((s) => s.language);
  const settings = useAppStore((s) => s.settings);
  const peerLink = useAppStore((s) => s.peerLink);
  const updateSetting = useAppStore((s) => s.updateSetting);
  const showSnackbar = useAppStore((s) => s.showSnackbar);
  const [aria2State, setAria2State] = useState<Aria2ListenState | null>(null);
  const [showPeerToken, setShowPeerToken] = useState(false);

  useEffect(() => bridge.observe<Aria2ListenState>("aria2Rpc", (s) => s && setAria2State(s)), []);

  if (!settings) return <LoadingPlaceholder />;

  const aria2Status = aria2State?.status?.toLowerCase();
  const aria2Sub = aria2Status === "listening" || aria2Status === "on" || aria2Status === "running"
    ? `${translate(language, "serviceListening")}，端口 ${aria2State?.port || settings.aria2RpcPort || 16800}`
    : aria2Status === "failed"
      ? `${translate(language, "serviceFailed")}${aria2State?.error?.message ? `：${formatTaskError(aria2State.error)}` : ""}`
      : translate(language, "serviceIdle");

  const peerEnabled = Boolean(settings.isPeerLinkEnabled ?? peerLink?.enabled ?? true);
  const peerPort = settings.peerLinkPort ?? peerLink?.port ?? 14371;
  const peerToken = peerLink?.token || settings.peerLinkToken || "";
  const connectedPeers = peerLink?.connectedPeers ?? [];

  return (
    <>
      <SettingSection
        title={platform === "docker" ? "PC 桌面端互联 (NAS 功能包)" : "PC 桌面端互联 (fnOS 功能包)"}
        description={platform === "docker" ? "使用桌面端 Ghost Downloader NAS 互联功能包连接此容器，一键推送任务并实时同步进度" : "配合桌面端 Ghost Downloader fnOS 功能包，局域网一键推送任务到 NAS 并实时同步进度"}
      >
        <SwitchSettingRow
          title="启用 PC 互联服务"
          subtitle={peerEnabled ? `监听端口 ${peerPort}，${connectedPeers.length > 0 ? `已连接 ${connectedPeers.length} 台设备` : "等待桌面端连接"}` : "已关闭"}
          checked={peerEnabled}
          onCheckedChange={(v) => updateSetting("isPeerLinkEnabled", v)}
          activeAnchor={activeAnchor}
        />
        <NumberSettingRow
          title="互联监听端口"
          value={peerPort}
          min={1024}
          max={65535}
          onCommit={(v) => updateSetting("peerLinkPort", v)}
          activeAnchor={activeAnchor}
        />
        <SettingRowBase
          title="互联配对 Token"
          subtitle={peerToken ? (showPeerToken ? peerToken : "************************") : "开启后自动生成配对令牌"}
          activeAnchor={activeAnchor}
          trailing={
            <div className="flex items-center gap-1.5">
              {peerToken && (
                <>
                  <Button size="sm" variant="text" onClick={() => setShowPeerToken((v) => !v)}>{showPeerToken ? "隐藏" : "显示"}</Button>
                  <Button size="sm" variant="tonal" onClick={async () => (await copyToClipboard(peerToken)) && showSnackbar("互联 Token 已复制")}>复制</Button>
                </>
              )}
              <Button size="sm" variant="outlined" onClick={() => bridge.invoke("regeneratePeerLinkToken").then(() => showSnackbar("已重置互联配对 Token")).catch((e) => showSnackbar(String(e)))}>重置</Button>
            </div>
          }
        />
        {connectedPeers.length === 0 ? (
          <SettingRowBase title="已连接的 PC 客户端" subtitle="暂无已连接设备，可在桌面端 NAS 设置中扫描配对" />
        ) : connectedPeers.map((peer) => (
          <SettingRowBase
            key={peer.id}
            title={peer.clientName || "PC 客户端"}
            subtitle={peer.address || "局域网设备"}
            leading={<Icon name="network" size={20} />}
            trailing={<span className="text-xs font-medium text-[var(--md-sys-color-primary)]">在线</span>}
          />
        ))}
      </SettingSection>
      <SettingSection title="Aria2 RPC 兼容服务" description="允许 Motrix/AriaNg 等客户端通过 JSON-RPC 远程推送下载任务">
        <SettingRowBase title={translate(language, "serviceStatus")} subtitle={aria2Sub} activeAnchor={activeAnchor} />
        <FieldList fields={ARIA2_FIELDS} settings={settings} update={updateSetting} activeAnchor={activeAnchor} />
      </SettingSection>
    </>
  );
}

export function PackSettingsSection({ activeAnchor }: SectionProps) {
  const settings = useAppStore((s) => s.settings);
  const packs = useAppStore((s) => s.packs);
  const updateSetting = useAppStore((s) => s.updateSetting);
  const [selectedPackId, setSelectedPackId] = useState("bt");

  const packList = Object.keys(packs).length > 0
    ? Object.entries(packs).map(([id, p]) => ({ ...p, packId: p?.packId || id }))
    : Object.values(BUILTIN_PACKS).map((p) => ({ packId: p.packId, name: p.title, configClass: undefined }));
  const current = packList.find((p) => p.packId === selectedPackId) ?? packList[0];
  const builtin = current ? getPackUi(current.packId) : undefined;
  const prefix = current?.configClass ? `pack_${current.configClass}_` : `pack_${current?.packId}_`;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2">
        {packList.map((p) => (
          <button
            key={p.packId}
            type="button"
            onClick={() => setSelectedPackId(p.packId)}
            className={`px-3.5 py-2 rounded-full text-xs font-medium transition-colors cursor-pointer ${
              current?.packId === p.packId
                ? "bg-[var(--md-sys-color-secondary-container)] text-[var(--md-sys-color-on-secondary-container)]"
                : "bg-[var(--md-sys-color-surface-container-low)] text-[var(--md-sys-color-on-surface-variant)] hover:bg-[var(--md-sys-color-surface-container)]"
            }`}
          >
            {formatPackDisplayName(p.packId, p.name)}
          </button>
        ))}
      </div>
      {current && settings && builtin?.settingsContent ? (
        builtin.settingsContent({ config: settings, prefix, set: (k, v) => updateSetting(k, v), send: (action, ...args) => bridge.query("requestPack", current.packId, action, ...args) })
      ) : current && settings ? (
        <SchemaPackSettings pack={current} config={settings} set={(k, v) => updateSetting(k, v)} />
      ) : (
        <div className="text-sm text-[var(--md-sys-color-on-surface-variant)] p-4">{activeAnchor ? "" : "连接引擎后将加载已安装的功能包配置。"}</div>
      )}
    </div>
  );
}

export function AppearanceSettingsSection() {
  const themeMode = useAppStore((s) => s.themeMode);
  const setThemeMode = useAppStore((s) => s.setThemeMode);
  const language = useAppStore((s) => s.language);
  const setLanguage = useAppStore((s) => s.setLanguage);
  const themes: Array<[ThemeMode, string]> = [["system", translate(language, "themeSystem")], ["light", translate(language, "themeLight")], ["dark", translate(language, "themeDark")]];
  const langs: Array<[LanguageCode, string]> = [["zh-CN", "简体中文"], ["zh-TW", "繁體中文"], ["en", "English"], ["ja", "日本語"]];

  return (
    <>
      <SettingSection title="主题模式" description="仅保存在当前浏览器本地，不影响其他设备">
        {themes.map(([mode, label]) => <RadioSettingRow key={mode} title={label} selected={themeMode === mode} onClick={() => setThemeMode(mode)} />)}
      </SettingSection>
      <SettingSection title="界面语言">
        {langs.map(([code, label]) => <RadioSettingRow key={code} title={label} selected={language === code} onClick={() => setLanguage(code)} />)}
      </SettingSection>
    </>
  );
}

const DEFAULT_DOCKER_UPGRADE_CMD = "docker compose pull && docker compose up -d";
const DEFAULT_RELEASE_URL = "https://github.com/SaKuraSamui/Ghost-Downloader-for-NAS/releases/latest";

export function AboutSettingsSection() {
  const platform = useAppStore((s) => s.platform);
  const connection = useAppStore((s) => s.connection);
  const update = useAppStore((s) => s.update);
  const showSnackbar = useAppStore((s) => s.showSnackbar);
  const [health, setHealth] = useState<{ version?: string; engineReady?: boolean } | null>(null);
  const [notesOpen, setNotesOpen] = useState(false);
  const [notesLoading, setNotesLoading] = useState(false);
  const [notes, setNotes] = useState<ReleaseNotes | null>(null);
  const [applying, setApplying] = useState(false);

  useEffect(() => {
    fetch(resolveApiUrl("api/health")).then((r) => r.json()).then((res) => setHealth(res?.data ?? res)).catch(() => {});
  }, []);

  const isDocker = platform === "docker";
  const state = (update?.state || "idle").toLowerCase();
  const currentVer = update?.currentVersion || health?.version || "4.7.1";
  const latestVer = update?.latestVersion || update?.version || "";
  const progress = Math.max(0, Math.min(100, Math.round(update?.progress ?? 0)));
  const errText = formatTaskError(update?.error);
  const releaseUrl = update?.releaseUrl || (latestVer ? `https://github.com/SaKuraSamui/Ghost-Downloader-for-NAS/releases/tag/v${latestVer.replace(/^v/i, "")}` : DEFAULT_RELEASE_URL);
  const upgradeCmd = update?.upgradeCommand || DEFAULT_DOCKER_UPGRADE_CMD;
  const offlineUrl = update?.offlineUrl || releaseUrl;
  const canSelfUpdate = Boolean(update?.canSelfUpdate);

  const updateSubtitle =
    state === "checking" ? "正在检查更新..."
    : state === "available" ? `发现新版本 v${latestVer.replace(/^v/i, "")}`
    : state === "downloading" ? `正在下载 v${latestVer.replace(/^v/i, "")} (${progress}%)`
    : state === "ready" ? `新版本 v${latestVer.replace(/^v/i, "")} 已就绪，重启后生效`
    : state === "up_to_date" || state === "uptodate" ? `当前已是最新版本 (v${currentVer.replace(/^v/i, "")})`
    : state === "failed" ? `更新失败${errText ? `，${errText}` : ""}`
    : `当前版本 v${currentVer.replace(/^v/i, "")}`;

  const handleCheck = () => {
    bridge.invoke("checkUpdate").catch((e) => showSnackbar(e instanceof Error ? e.message : String(e)));
  };

  const handleDownload = () => {
    bridge.invoke("downloadUpdate", "app").catch((e) => showSnackbar(e instanceof Error ? e.message : String(e)));
  };

  const handleApply = async () => {
    if (applying) return;
    setApplying(true);
    try {
      await bridge.invoke("applyUpdate");
      showSnackbar("正在重启并应用更新，请稍后刷新页面");
    } catch (e) {
      showSnackbar(e instanceof Error ? e.message : String(e));
      setApplying(false);
    }
  };

  const handleOpenNotes = async () => {
    const targetVer = latestVer || currentVer;
    setNotesOpen(true);
    setNotesLoading(true);
    try {
      const res = await bridge.query<ReleaseNotes>("releaseNotes", targetVer);
      setNotes(res || { version: targetVer, body: "", releaseUrl });
    } catch {
      setNotes({ version: targetVer, body: "", releaseUrl });
    } finally {
      setNotesLoading(false);
    }
  };

  return (
    <>
      <SettingSection title={isDocker ? "关于 Ghost Downloader (Docker NAS)" : "关于 Ghost Downloader for fnOS"}>
        <SettingRowBase title={isDocker ? "Ghost Downloader (Docker NAS 版)" : "Ghost Downloader (fnOS 原生版)"} subtitle="基于 Ghost-Downloader-3 核心引擎，Material Design 3 WebUI" leading={<Icon name="download" size={22} />} />
        <SettingRowBase title="引擎版本" subtitle={`v${currentVer.replace(/^v/i, "")}`} />
        <SettingRowBase title="连接状态" subtitle={connection === "connected" ? (isDocker ? "已连接至容器内下载引擎" : "已通过统一网关连接至后台引擎") : connection} />
      </SettingSection>

      <SettingSection title="软件更新">
        <SettingRowBase
          title="版本检查"
          subtitle={updateSubtitle}
          trailing={
            <div className="flex items-center gap-1.5">
              {(state === "available" || state === "ready") && (
                <Button size="sm" variant="text" onClick={() => void handleOpenNotes()}>查看更新日志</Button>
              )}
              {state === "checking" || state === "downloading" ? (
                <Button size="sm" variant="tonal" disabled>{state === "checking" ? "检查中..." : `${progress}%`}</Button>
              ) : state === "ready" ? (
                <Button size="sm" variant="filled" disabled={applying} onClick={() => void handleApply()}>
                  {applying ? "正在重启..." : "重启并应用更新"}
                </Button>
              ) : state === "available" && canSelfUpdate ? (
                <Button size="sm" variant="filled" onClick={handleDownload}>下载更新</Button>
              ) : state === "available" ? (
                <a href={releaseUrl} target="_blank" rel="noreferrer">
                  <Button size="sm" variant="tonal" icon={<Icon name="open_in_new" size={15} />}>前往 Release</Button>
                </a>
              ) : (
                <Button size="sm" variant="tonal" icon={<Icon name="refresh" size={16} />} onClick={handleCheck}>检查更新</Button>
              )}
            </div>
          }
        />

        {state === "downloading" && (
          <div className="px-4 py-3 bg-[var(--md-sys-color-surface-container-low)]">
            <div className="h-2 w-full rounded-full bg-[var(--md-sys-color-surface-container-highest)] overflow-hidden">
              <div
                className="h-full rounded-full bg-[var(--md-sys-color-primary)] transition-[width] duration-200"
                style={{ width: `${progress}%` }}
              />
            </div>
          </div>
        )}

        {state === "available" && !canSelfUpdate && (
          isDocker ? (
            <SettingRowBase
              title="Docker 升级指引"
              subtitle={upgradeCmd}
              trailing={
                <div className="flex items-center gap-1.5">
                  <Button size="sm" variant="tonal" onClick={async () => (await copyToClipboard(upgradeCmd)) && showSnackbar("升级命令已复制")}>复制命令</Button>
                  <a href={offlineUrl} target="_blank" rel="noreferrer">
                    <Button size="sm" variant="outlined">离线包</Button>
                  </a>
                </div>
              }
            />
          ) : (
            <SettingRowBase
              title="手动更新"
              subtitle="当前安装目录不可直接覆盖更新，请前往 GitHub Release 下载最新安装包"
              trailing={
                <a href={offlineUrl} target="_blank" rel="noreferrer">
                  <Button size="sm" variant="outlined" icon={<Icon name="open_in_new" size={15} />}>下载安装包</Button>
                </a>
              }
            />
          )
        )}
      </SettingSection>

      <Dialog
        open={notesOpen}
        onOpenChange={setNotesOpen}
        title={`更新日志 v${(notes?.version || latestVer || currentVer).replace(/^v/i, "")}`}
        maxWidthClass="max-w-[600px]"
        mobileBottomSheet
        footer={
          <>
            <a href={notes?.releaseUrl || releaseUrl} target="_blank" rel="noreferrer">
              <Button variant="text" icon={<Icon name="open_in_new" size={16} />}>在 GitHub 查看</Button>
            </a>
            <Button variant="tonal" onClick={() => setNotesOpen(false)}>关闭</Button>
          </>
        }
      >
        {notesLoading ? (
          <div className="py-8 text-center text-sm text-[var(--md-sys-color-on-surface-variant)]">正在加载更新日志...</div>
        ) : notes?.body ? (
          <div className="max-h-[55vh] overflow-y-auto whitespace-pre-wrap text-xs leading-relaxed text-[var(--md-sys-color-on-surface-variant)] rounded-[14px] bg-[var(--md-sys-color-surface-container-low)] p-4">
            {notes.body}
          </div>
        ) : (
          <div className="py-6 text-center text-sm text-[var(--md-sys-color-on-surface-variant)]">
            暂无在线更新说明，可点击下方按钮前往 GitHub Release 查看完整变更。
          </div>
        )}
      </Dialog>
    </>
  );
}
