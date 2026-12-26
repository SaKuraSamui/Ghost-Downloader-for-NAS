import type { ReactNode } from "react";
import type { PackDiscoveryEntry, PackSchemaField } from "../types/bridge";
import { formatDuration, formatSize, formatSpeed } from "../utils/format";
import {
  NumberSettingRow,
  SelectSettingRow,
  SettingSection,
  SwitchSettingRow,
  TextSettingRow,
} from "../components/md3/SegmentedList";
import { MediaDraftExtra } from "./DraftPackControls";

export interface PackSettingsProps {
  config: Record<string, unknown>;
  prefix: string;
  set: (key: string, value: unknown) => void;
  send: (action: string, ...args: unknown[]) => Promise<unknown>;
}

export interface PackDraftExtraProps {
  packFields: Record<string, unknown>;
  url: string;
  send: (action: string, ...args: unknown[]) => Promise<void>;
}

export interface PackDetailContext {
  uploadSpeed?: number;
  packDetail?: Record<string, unknown>;
}

export interface WebPackUi {
  packId: string;
  title: string;
  searchKeywords?: string[];
  settingsContent?: (props: PackSettingsProps) => ReactNode;
  taskExtra?: (packFields: Record<string, unknown>) => ReactNode;
  detailExtra?: (packFields: Record<string, unknown>, ctx?: PackDetailContext) => ReactNode;
  draftExtra?: (props: PackDraftExtraProps) => ReactNode;
  editExtra?: (packFields: Record<string, unknown>) => ReactNode;
}

type FieldDef =
  | { kind: "switch"; key: string; title: string; subtitle?: string; def?: boolean }
  | { kind: "number"; key: string; title: string; def: number; min?: number; max?: number; unit?: string; scale?: number }
  | { kind: "text"; key: string; title: string; subtitle?: string; placeholder?: string; isSecret?: boolean }
  | { kind: "select"; key: string; title: string; def: string; asNumber?: boolean; options: Array<{ value: string; label: string }> };

const PackCaption = ({ children }: { children: ReactNode }) => (
  <span className="text-xs text-[var(--md-sys-color-on-surface-variant)]">{children}</span>
);

function PackDetailSection({ title, rows }: { title: string; rows: Array<[string, string]> }) {
  if (!rows.length) return null;
  return (
    <div className="space-y-2">
      <div className="text-xs font-semibold uppercase tracking-wider text-[var(--md-sys-color-primary)]">{title}</div>
      <div className="rounded-[16px] bg-[var(--md-sys-color-surface)] p-3 space-y-2 text-xs">
        {rows.map(([k, v]) => (
          <div key={k} className="flex items-center justify-between gap-2">
            <span className="text-[var(--md-sys-color-on-surface-variant)] shrink-0">{k}</span>
            <span className="font-medium text-[var(--md-sys-color-on-surface)] truncate text-right">{v}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

const makeSettings = (title: string, fields: FieldDef[]) => ({ config, prefix, set }: PackSettingsProps) => (
  <SettingSection title={title}>
    {fields.map((f) => {
      const k = `${prefix}${f.key}`;
      const val = config[k];
      if (f.kind === "switch") {
        return <SwitchSettingRow key={k} title={f.title} subtitle={f.subtitle} checked={Boolean(val ?? f.def ?? false)} onCheckedChange={(v) => set(k, v)} />;
      }
      if (f.kind === "number") {
        const scale = f.scale ?? 1;
        const displayVal = typeof val === "number" ? Math.round(val / scale) : f.def;
        return <NumberSettingRow key={k} title={f.title} value={displayVal} min={f.min} max={f.max} unit={f.unit} onCommit={(v) => set(k, v * scale)} />;
      }
      if (f.kind === "select") {
        return <SelectSettingRow key={k} title={f.title} value={String(val ?? f.def)} options={f.options} onChange={(v) => set(k, f.asNumber ? Number(v) : v)} />;
      }
      return <TextSettingRow key={k} title={f.title} subtitle={f.subtitle} value={String(val ?? "")} isSecret={f.isSecret} placeholder={f.placeholder} onCommit={(v) => set(k, v)} />;
    })}
  </SettingSection>
);

const mediaDraftExtra = (props: PackDraftExtraProps) => <MediaDraftExtra {...props} />;

const peerDetailRows = (pf: Record<string, unknown>, ctx: PackDetailContext | undefined, peerLabel: string): Array<[string, string]> => {
  const rows: Array<[string, string]> = [];
  const peers = pf.peers as { active?: number; total?: number } | undefined;
  const uploadSpeed = ctx?.uploadSpeed ?? (typeof pf.uploadSpeed === "number" ? pf.uploadSpeed : 0);
  if (peers) rows.push([peerLabel, `${peers.active ?? 0} / ${peers.total ?? 0}`]);
  if (uploadSpeed > 0) rows.push(["上传速度", formatSpeed(uploadSpeed)]);
  if (typeof pf.shareRatio === "number") rows.push(["分享率", `${pf.shareRatio.toFixed(1)}%`]);
  if (typeof pf.seedingSeconds === "number" && pf.seedingSeconds > 0) rows.push(["做种时长", formatDuration(pf.seedingSeconds)]);
  return rows;
};

const GITHUB_SITE_OPTIONS = [
  "https://gh-proxy.com",
  "https://gh-proxy.org",
  "https://cdn.gh-proxy.org",
  "https://edgeone.gh-proxy.org",
  "https://hk.gh-proxy.org",
  "https://ghfast.top",
].map((u) => ({ value: u, label: u.replace("https://", "") })).concat([{ value: "__custom__", label: "自定义镜像站" }]);

/** Built-in Pack UI registry aligned with Ghost-Downloader-3 v4.7.0 feature configs */
export const BUILTIN_PACKS: Record<string, WebPackUi> = {
  bt: {
    packId: "bt",
    title: "BitTorrent / 磁力链接",
    searchKeywords: ["DHT", "LSD", "UTP", "Tracker", "做种", "端口", "连接数", "顺序下载"],
    settingsContent: makeSettings("BitTorrent", [
      { kind: "switch", key: "enableDht", title: "启用 DHT 网络", subtitle: "无 Tracker 节点发现", def: true },
      { kind: "switch", key: "enableLsd", title: "启用本地节点发现 (LSD)", def: true },
      { kind: "switch", key: "enableUtp", title: "启用 uTP 传输协议", def: true },
      { kind: "switch", key: "enableSequentialDownload", title: "顺序下载", subtitle: "优先下载开头分片，适合边下边播" },
      { kind: "select", key: "encryptionMode", title: "协议加密", def: "enabled", options: [{ value: "enabled", label: "优先加密" }, { value: "forced", label: "强制加密" }, { value: "disabled", label: "关闭" }] },
      { kind: "number", key: "listenPort", title: "监听端口", def: 0, min: 0, max: 65535 },
      { kind: "number", key: "maxConnections", title: "最大连接数", def: 500, min: 20, max: 2000 },
      { kind: "number", key: "maxUploadSpeed", title: "最大上传限速", unit: "KB/s", def: 0, min: 0, max: 102400, scale: 1024 },
      { kind: "number", key: "seedingRatioLimit", title: "分享率上限", unit: "%", def: 0, min: 0, max: 10000 },
      { kind: "number", key: "seedingTimeLimit", title: "做种时长上限", unit: "分钟", def: 0, min: 0, max: 43200 },
    ]),
    taskExtra: (pf) => {
      const peers = pf.peers as { active?: number; total?: number } | undefined;
      return (
        <>
          {peers && <PackCaption>节点 {peers.active ?? 0}/{peers.total ?? 0}</PackCaption>}
          {typeof pf.shareRatio === "number" && <PackCaption>分享率 {pf.shareRatio.toFixed(1)}%</PackCaption>}
          {typeof pf.seedingSeconds === "number" && pf.seedingSeconds > 0 && <PackCaption>已做种 {formatDuration(pf.seedingSeconds)}</PackCaption>}
        </>
      );
    },
    detailExtra: (pf, ctx) => {
      const rows = peerDetailRows(pf, ctx, "连接节点");
      const d = ctx?.packDetail ?? pf;
      if (typeof d.infoHashV1 === "string" && d.infoHashV1) rows.push(["InfoHash v1", d.infoHashV1]);
      if (typeof d.infoHashV2 === "string" && d.infoHashV2) rows.push(["InfoHash v2", d.infoHashV2]);
      if (typeof d.pieceCount === "number" && d.pieceCount > 0) {
        rows.push(["分片信息", `${d.pieceCount} × ${typeof d.pieceSize === "number" && d.pieceSize > 0 ? formatSize(d.pieceSize) : "--"}`]);
      }
      if (typeof d.creator === "string" && d.creator) rows.push(["制作工具", d.creator]);
      if (typeof d.comment === "string" && d.comment) rows.push(["种子备注", d.comment]);
      if (d.isPrivate === true) rows.push(["种子类型", "私有种子"]);
      return <PackDetailSection title="BitTorrent 信息" rows={rows} />;
    },
  },
  ed2k: {
    packId: "ed2k",
    title: "ED2K / eMule",
    searchKeywords: ["KAD", "UPnP", "eD2k", "电驴", "做种"],
    settingsContent: makeSettings("ED2K", [
      { kind: "switch", key: "enableKad", title: "启用 KAD 网络", def: true },
      { kind: "switch", key: "enableUpnp", title: "启用 UPnP 端口映射", def: true },
      { kind: "number", key: "listenPort", title: "监听端口", def: 0, min: 0, max: 65535 },
      { kind: "number", key: "uploadRateLimit", title: "最大上传限速", unit: "KB/s", def: 0, min: 0, max: 102400, scale: 1024 },
      { kind: "number", key: "seedingRatioLimit", title: "分享率上限", unit: "%", def: 0, min: 0, max: 10000 },
      { kind: "number", key: "seedingTimeLimit", title: "做种时长上限", unit: "分钟", def: 0, min: 0, max: 43200 },
    ]),
    taskExtra: (pf) => {
      const peers = pf.peers as { active?: number; total?: number } | undefined;
      return peers ? <PackCaption>来源 {peers.active ?? 0}/{peers.total ?? 0}</PackCaption> : null;
    },
    detailExtra: (pf, ctx) => {
      const rows = peerDetailRows(pf, ctx, "来源节点");
      const d = ctx?.packDetail ?? pf;
      if (typeof d.hash === "string" && d.hash) rows.push(["ED2K Hash", d.hash]);
      if (typeof d.aichHash === "string" && d.aichHash) rows.push(["AICH Hash", d.aichHash]);
      if (typeof d.partCount === "number" && d.partCount > 0) rows.push(["分块数量", `${d.partCount} 块`]);
      return <PackDetailSection title="ED2K 信息" rows={rows} />;
    },
  },
  m3u8: {
    packId: "m3u8",
    title: "M3U8 / 直播录制",
    searchKeywords: ["M3U8", "HLS", "直播", "合并", "字幕"],
    settingsContent: makeSettings("M3U8 / 直播录制", [
      { kind: "select", key: "outputFormat", title: "输出封装格式", def: "mp4", options: [{ value: "mp4", label: "MP4" }, { value: "mkv", label: "MKV" }] },
      { kind: "select", key: "subtitleFormat", title: "字幕格式", def: "SRT", options: [{ value: "SRT", label: "SRT" }, { value: "VTT", label: "VTT" }] },
      { kind: "select", key: "defaultAudioSelection", title: "默认音轨选择", def: "all", options: [{ value: "all", label: "全部音轨" }, { value: "best", label: "最佳音轨" }] },
      { kind: "switch", key: "shouldConcurrentDownload", title: "音视频并发下载", def: true },
      { kind: "switch", key: "shouldCheckSegmentsCount", title: "校验分片完整性", def: true },
      { kind: "number", key: "threadCount", title: "下载线程数", def: 8, min: 1, max: 64 },
      { kind: "number", key: "retryCount", title: "分片重试次数", def: 3, min: 0, max: 20 },
      { kind: "text", key: "subtitleLanguages", title: "默认字幕语言", placeholder: "zh,en" },
      { kind: "text", key: "adKeyword", title: "广告分片过滤关键词", placeholder: "正则表达式" },
    ]),
    draftExtra: mediaDraftExtra,
    taskExtra: (pf) =>
      typeof pf.liveElapsed === "string" && pf.liveElapsed ? (
        <PackCaption>已录制 {pf.liveElapsed}{typeof pf.recordLimit === "string" && pf.recordLimit ? ` / ${pf.recordLimit}` : ""}</PackCaption>
      ) : null,
    detailExtra: (pf) => {
      const rows: Array<[string, string]> = [];
      if (typeof pf.liveElapsed === "string" && pf.liveElapsed) rows.push(["已录制时长", pf.liveElapsed]);
      if (typeof pf.recordLimit === "string" && pf.recordLimit) rows.push(["录制上限", pf.recordLimit]);
      return <PackDetailSection title="直播录制信息" rows={rows} />;
    },
  },
  bili: {
    packId: "bili",
    title: "Bilibili",
    searchKeywords: ["B站", "Bilibili", "Cookie", "画质", "音质", "弹幕", "登录"],
    settingsContent: makeSettings("Bilibili", [
      { kind: "text", key: "userCookie", title: "Cookie (SESSDATA)", subtitle: "用于解锁大会员 4K/杜比画质", isSecret: true, placeholder: "输入 SESSDATA 或完整 Cookie" },
      {
        kind: "select", key: "defaultQuality", title: "默认视频画质", def: "80", asNumber: true,
        options: [
          { value: "127", label: "8K 超高清" }, { value: "126", label: "杜比视界" }, { value: "125", label: "HDR 真彩" },
          { value: "120", label: "4K 超清" }, { value: "116", label: "1080P60" }, { value: "112", label: "1080P+" },
          { value: "80", label: "1080P 高清" }, { value: "74", label: "720P60" }, { value: "64", label: "720P" },
          { value: "32", label: "480P" }, { value: "16", label: "360P" },
        ],
      },
      {
        kind: "select", key: "defaultAudioQuality", title: "默认音质", def: "30280", asNumber: true,
        options: [
          { value: "30251", label: "Hi-Res 无损" }, { value: "30250", label: "杜比全景声" },
          { value: "30280", label: "192K" }, { value: "30232", label: "132K" }, { value: "30216", label: "64K" },
        ],
      },
      { kind: "select", key: "defaultDanmaku", title: "默认弹幕格式", def: "none", options: [{ value: "none", label: "不下载" }, { value: "ass", label: "ASS" }, { value: "xml", label: "XML" }] },
      { kind: "select", key: "alternativeQuality", title: "备选画质策略", def: "max", options: [{ value: "max", label: "优先最高可用" }, { value: "min", label: "优先次低画质" }] },
    ]),
    draftExtra: mediaDraftExtra,
  },
  ytdlp: {
    packId: "ytdlp",
    title: "yt-dlp (视频站点)",
    searchKeywords: ["YouTube", "yt-dlp", "编码", "元数据", "字幕", "Cookie"],
    settingsContent: makeSettings("yt-dlp", [
      { kind: "text", key: "userCookie", title: "Netscape Cookie", subtitle: "访问会员或年龄受限视频", isSecret: true, placeholder: "粘贴 Netscape 格式 Cookie" },
      {
        kind: "select", key: "defaultQuality", title: "默认视频画质", def: "0", asNumber: true,
        options: [
          { value: "0", label: "最高可用" }, { value: "2160", label: "4K (2160P)" }, { value: "1440", label: "2K (1440P)" },
          { value: "1080", label: "1080P" }, { value: "720", label: "720P" }, { value: "480", label: "480P" }, { value: "360", label: "360P" },
        ],
      },
      { kind: "select", key: "videoCodec", title: "视频编码偏好", def: "auto", options: [{ value: "auto", label: "自动" }, { value: "h264", label: "H.264（兼容优先）" }, { value: "vp9", label: "VP9" }, { value: "av1", label: "AV1" }] },
      {
        kind: "select", key: "defaultAudioQuality", title: "默认音质", def: "0", asNumber: true,
        options: [{ value: "0", label: "最高" }, { value: "256", label: "256K" }, { value: "160", label: "160K" }, { value: "128", label: "128K" }, { value: "64", label: "64K" }],
      },
      { kind: "switch", key: "shouldEmbedMetadata", title: "嵌入媒体元数据", def: true },
      { kind: "switch", key: "shouldEmbedChapters", title: "嵌入章节信息", def: true },
      { kind: "text", key: "subtitleLanguages", title: "字幕语言", placeholder: "en" },
    ]),
    draftExtra: mediaDraftExtra,
  },
  github: {
    packId: "github",
    title: "GitHub 加速",
    searchKeywords: ["GitHub", "镜像", "代理"],
    settingsContent: makeSettings("GitHub", [
      { kind: "switch", key: "enabled", title: "启用 GitHub 下载加速" },
      { kind: "select", key: "selectedSite", title: "镜像站点", def: "https://gh-proxy.com", options: GITHUB_SITE_OPTIONS },
      { kind: "text", key: "customSite", title: "自定义镜像站", placeholder: "https://ghfast.top" },
    ]),
  },
  huggingface: {
    packId: "huggingface",
    title: "HuggingFace",
    searchKeywords: ["HuggingFace", "Token", "镜像", "模型"],
    settingsContent: makeSettings("HuggingFace", [
      { kind: "switch", key: "isEnabled", title: "启用 HuggingFace 镜像", def: true },
      { kind: "select", key: "selectedSite", title: "镜像站点", def: "https://hf-mirror.com", options: [{ value: "https://hf-mirror.com", label: "hf-mirror.com" }, { value: "__custom__", label: "自定义镜像站" }] },
      { kind: "text", key: "customSite", title: "自定义镜像站", placeholder: "https://hf-mirror.com" },
      { kind: "text", key: "accessToken", title: "Access Token", subtitle: "访问受限仓库或私有模型", isSecret: true },
    ]),
  },
  arxiv: {
    packId: "arxiv",
    title: "arXiv 论文",
    searchKeywords: ["arXiv", "LaTeX", "BibTeX"],
    settingsContent: makeSettings("arXiv", [
      { kind: "switch", key: "isEnabled", title: "启用 arXiv 增强", def: true },
      { kind: "switch", key: "shouldDownloadSource", title: "默认下载 LaTeX 源码" },
      { kind: "switch", key: "shouldDownloadBibtex", title: "默认保存 BibTeX 引用" },
    ]),
  },
  ffmpeg: { packId: "ffmpeg", title: "FFmpeg", draftExtra: mediaDraftExtra },
};

/** Generic JSON Schema fallback renderer for third-party or newly discovered packs */
export function SchemaPackSettings({
  pack,
  config,
  set,
}: {
  pack: PackDiscoveryEntry;
  config: Record<string, unknown>;
  set: (key: string, value: unknown) => void;
}) {
  const fields: PackSchemaField[] = pack.schema ?? [];
  const prefix = pack.configClass ? `pack_${pack.configClass}_` : "";

  if (!fields.length) {
    const keys = prefix ? Object.keys(config).filter((k) => k.startsWith(prefix)) : [];
    if (!keys.length) return <div className="text-sm text-[var(--md-sys-color-on-surface-variant)] p-4">该功能包暂无可配置项。</div>;
    return (
      <SettingSection title={pack.name || pack.packId}>
        {keys.map((k) => {
          const val = config[k];
          const label = k.slice(prefix.length);
          if (typeof val === "boolean") return <SwitchSettingRow key={k} title={label} checked={val} onCheckedChange={(v) => set(k, v)} />;
          if (typeof val === "number") return <NumberSettingRow key={k} title={label} value={val} onCommit={(v) => set(k, v)} />;
          return <TextSettingRow key={k} title={label} value={String(val ?? "")} onCommit={(v) => set(k, v)} />;
        })}
      </SettingSection>
    );
  }

  return (
    <SettingSection title={pack.name || pack.packId} description={pack.description}>
      {fields.map((f) => {
        const k = `${prefix}${f.key}`;
        const val = config[k];
        if (f.type === "boolean") return <SwitchSettingRow key={k} title={f.label} subtitle={f.description} checked={Boolean(val)} onCheckedChange={(v) => set(k, v)} />;
        if (f.type === "number") return <NumberSettingRow key={k} title={f.label} subtitle={f.description} value={Number(val ?? 0)} min={f.min} max={f.max} unit={f.unit} onCommit={(v) => set(k, v)} />;
        if (f.type === "select" && f.options) return <SelectSettingRow key={k} title={f.label} subtitle={f.description} value={String(val ?? "")} options={f.options} onChange={(v) => set(k, v)} />;
        return <TextSettingRow key={k} title={f.label} subtitle={f.description} value={String(val ?? "")} isSecret={f.type === "secret"} onCommit={(v) => set(k, v)} />;
      })}
    </SettingSection>
  );
}

const PACK_DISPLAY_NAMES: Record<string, string> = {
  http: "HTTP", ftp: "FTP", zip: "ZIP", bt: "BitTorrent / 磁力链接", bittorrent: "BitTorrent / 磁力链接",
  ed2k: "ED2K / eMule", m3u8: "M3U8 / 直播录制", bili: "Bilibili", bilibili: "Bilibili",
  ytdlp: "yt-dlp (视频站点)", yt_dlp: "yt-dlp (视频站点)", github: "GitHub 加速",
  huggingface: "HuggingFace", arxiv: "arXiv 论文", ffmpeg: "FFmpeg", wrapped_link: "聚合链接",
};

const PACK_ID_ALIASES: Record<string, string> = {
  bilibili: "bili", bili_pack: "bili", yt_dlp: "ytdlp", yt_dlp_pack: "ytdlp",
  bittorrent: "bt", bittorrent_pack: "bt", ed2k_pack: "ed2k", m3u8_pack: "m3u8",
  arxiv_pack: "arxiv", ffmpeg_pack: "ffmpeg", github_pack: "github", huggingface_pack: "huggingface",
};

export function formatPackDisplayName(packId: string | undefined, fallbackName?: string): string {
  const safeId = typeof packId === "string" ? packId : "";
  const key = safeId.toLowerCase();
  if (key && PACK_DISPLAY_NAMES[key]) return PACK_DISPLAY_NAMES[key];
  if (safeId && BUILTIN_PACKS[safeId]?.title) return BUILTIN_PACKS[safeId].title;
  if (fallbackName) return PACK_DISPLAY_NAMES[fallbackName.toLowerCase()] || fallbackName;
  return safeId || "功能包";
}

export function getPackUi(packId: string): WebPackUi | undefined {
  if (!packId) return undefined;
  const lower = packId.toLowerCase();
  return BUILTIN_PACKS[packId] ?? BUILTIN_PACKS[PACK_ID_ALIASES[lower] ?? lower];
}
