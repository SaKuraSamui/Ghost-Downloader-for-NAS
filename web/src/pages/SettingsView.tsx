import { useEffect, useMemo, useState, type ComponentType } from "react";
import { useAppStore } from "../bridge/store";
import { useMediaQuery } from "../hooks/useMediaQuery";
import { translate, type I18nKey } from "../i18n";
import { Icon, type IconName } from "../components/md3/Icon";
import { IconButton } from "../components/md3/Button";
import { ActionSettingRow, SettingSection } from "../components/md3/SegmentedList";
import {
  AboutSettingsSection, AppearanceSettingsSection, CategorySettingsSection, DownloadSettingsSection,
  IdentitySettingsSection, NetworkSettingsSection, PackSettingsSection, RuntimesSettingsSection, ServiceSettingsSection,
} from "../components/settings/SettingsSections";

type SectionId = "download" | "category" | "network" | "identity" | "runtimes" | "service" | "packs" | "appearance" | "about";
type NavGroup = "download" | "features" | "packs" | "app";

const NAV_CONFIG: Array<{ id: SectionId; labelKey: I18nKey; subtitle: string; group: NavGroup; icon: IconName; keywords: string[] }> = [
  { id: "download", labelKey: "settingsDownload", subtitle: "任务并发、预分配线程、下载路径与限速", group: "download", icon: "download", keywords: ["最大任务数", "预分配线程数", "自动提速", "下载路径", "下载限速", "同名文件处理"] },
  { id: "category", labelKey: "settingsCategory", subtitle: "按扩展名自动分类至指定 NAS 子目录", group: "download", icon: "folder", keywords: ["启用下载分类", "分类", "扩展名", "目录"] },
  { id: "network", labelKey: "settingsNetwork", subtitle: "代理服务器、SSL 验证与系统 DNS", group: "download", icon: "network", keywords: ["代理模式", "代理地址", "验证 SSL 证书", "使用系统 DNS", "Proxy"] },
  { id: "identity", labelKey: "settingsIdentity", subtitle: "浏览器指纹与自定义请求头预设", group: "download", icon: "identity", keywords: ["身份", "User-Agent", "请求头", "指纹", "Headers"] },
  { id: "runtimes", labelKey: "settingsRuntimes", subtitle: "FFmpeg、yt-dlp 等辅助二进制组件", group: "features", icon: "terminal", keywords: ["外部运行时", "FFmpeg", "yt-dlp", "N_m3u8DL-RE"] },
  { id: "service", labelKey: "settingsService", subtitle: "PC 桌面端互联与 Aria2 RPC 服务", group: "features", icon: "extension", keywords: ["PC 互联", "Peer Link", "fnOS 功能包", "互联监听端口", "互联配对 Token", "Aria2 RPC", "监听状态", "RPC 监听端口", "配对 Token"] },
  { id: "packs", labelKey: "settingsPacks", subtitle: "BitTorrent、ED2K、M3U8、Bilibili、HTTP/FTP/ZIP", group: "packs", icon: "widgets", keywords: ["BitTorrent", "DHT", "ED2K", "M3U8", "Bilibili", "GitHub", "HuggingFace", "arXiv", "HTTP", "FTP", "ZIP"] },
  { id: "appearance", labelKey: "settingsAppearance", subtitle: "跟随飞牛深浅色主题与界面语言", group: "app", icon: "palette", keywords: ["主题模式", "深色", "浅色", "界面语言", "English", "中文"] },
  { id: "about", labelKey: "settingsAbout", subtitle: "引擎版本、软件更新与连接状态", group: "app", icon: "info", keywords: ["关于", "版本", "引擎版本", "软件更新", "检查更新"] },
];

const MOBILE_GROUPS: Array<[NavGroup, string]> = [["download", "下载"], ["features", "功能"], ["packs", "功能包"], ["app", "应用"]];

const SECTION_MAP: Record<SectionId, ComponentType<{ activeAnchor: string | null }>> = {
  download: DownloadSettingsSection, category: CategorySettingsSection, network: NetworkSettingsSection,
  identity: IdentitySettingsSection, runtimes: RuntimesSettingsSection, service: ServiceSettingsSection,
  packs: PackSettingsSection, appearance: AppearanceSettingsSection, about: AboutSettingsSection,
};

export function SettingsView({ onMobileSubPageChange }: { onMobileSubPageChange?: (isSubPage: boolean) => void } = {}) {
  const platform = useAppStore((s) => s.platform);
  const language = useAppStore((s) => s.language);
  const isDesktop = useMediaQuery("(min-width: 768px)");
  const [section, setSection] = useState<SectionId>("download");
  const [mobileSubPage, setMobileSubPage] = useState<SectionId | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [activeAnchor, setActiveAnchor] = useState<string | null>(null);

  useEffect(() => {
    onMobileSubPageChange?.(!isDesktop && mobileSubPage !== null);
    return () => onMobileSubPageChange?.(false);
  }, [isDesktop, mobileSubPage, onMobileSubPageChange]);

  const navItems = useMemo(() => NAV_CONFIG.map((item) => {
    const isDocker = platform === "docker";
    const subtitle = item.id === "appearance" && isDocker ? "浅色 / 深色 / 跟随系统主题与界面语言" : item.subtitle;
    const keywords = item.id === "service" && isDocker
      ? item.keywords.map((k) => (k === "fnOS 功能包" ? "NAS 功能包" : k))
      : item.keywords;
    return { ...item, subtitle, keywords, label: translate(language, item.labelKey) };
  }), [language, platform]);

  const searchResults = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return [];
    const matches: Array<{ sectionId: SectionId; sectionLabel: string; keyword: string }> = [];
    for (const item of navItems) {
      for (const kw of item.keywords) {
        if (kw.toLowerCase().includes(q) || item.label.toLowerCase().includes(q)) {
          matches.push({ sectionId: item.id, sectionLabel: item.label, keyword: kw });
        }
      }
    }
    return matches.slice(0, 10);
  }, [searchQuery, navItems]);

  const jumpToResult = (sectionId: SectionId, keyword: string) => {
    setSection(sectionId);
    setMobileSubPage(sectionId);
    setSearchQuery("");
    setActiveAnchor(keyword);
    window.setTimeout(() => setActiveAnchor(null), 2000);
  };

  const ActiveDesktopSection = SECTION_MAP[section];
  const ActiveMobileSection = mobileSubPage ? SECTION_MAP[mobileSubPage] : null;
  const mobileActiveItem = navItems.find((i) => i.id === mobileSubPage);

  const searchBox = (
    <div className="relative w-full md:w-[300px]">
      <div className="flex items-center gap-2.5 h-12 md:h-11 px-4 rounded-full bg-[var(--md-sys-color-surface-container-high)]">
        <Icon name="search" size={20} className="text-[var(--md-sys-color-on-surface-variant)]" />
        <input
          type="text"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder={translate(language, "searchSettings")}
          className="flex-1 bg-transparent text-sm focus:outline-none placeholder:text-[var(--md-sys-color-on-surface-variant)]"
        />
        {searchQuery && (
          <button type="button" onClick={() => setSearchQuery("")} className="text-[var(--md-sys-color-on-surface-variant)] cursor-pointer"><Icon name="close" size={18} /></button>
        )}
      </div>
      {searchQuery.trim() && (
        <div className="absolute right-0 left-0 top-13 z-40 rounded-[16px] bg-[var(--md-sys-color-surface-container-high)] shadow-[var(--md-sys-elevation-3)] border border-[var(--md-sys-color-outline-variant)]/50 p-1.5 max-h-[300px] overflow-y-auto">
          {searchResults.length === 0 ? (
            <div className="px-3 py-4 text-xs text-center text-[var(--md-sys-color-on-surface-variant)]">未找到匹配的设置项</div>
          ) : searchResults.map((res, idx) => (
            <button key={`${res.sectionId}-${res.keyword}-${idx}`} type="button" onClick={() => jumpToResult(res.sectionId, res.keyword)} className="w-full flex items-center justify-between px-3 py-2.5 rounded-[10px] text-left hover:bg-[var(--md-sys-color-surface-container-highest)] cursor-pointer text-sm">
              <span>{res.keyword}</span>
              <span className="text-xs text-[var(--md-sys-color-on-surface-variant)]">{res.sectionLabel}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );

  return (
    <div className="flex flex-col h-full min-h-0">
      {!isDesktop ? (
        <div className="flex flex-col h-full min-h-0">
          {!ActiveMobileSection ? (
            <>
              <div className="px-4 pt-5 pb-3 space-y-3 shrink-0">
                <h1 className="text-[28px] font-medium tracking-tight leading-tight">{translate(language, "navSettings")}</h1>
                {searchBox}
              </div>
              <div className="flex-1 overflow-y-auto px-4 pb-16">
                {MOBILE_GROUPS.map(([group, title]) => (
                  <SettingSection key={group} title={title}>
                    {navItems.filter((i) => i.group === group).map((item) => (
                      <ActionSettingRow key={item.id} title={item.label} subtitle={item.subtitle} leading={<Icon name={item.icon} size={20} />} onClick={() => { setSection(item.id); setMobileSubPage(item.id); }} />
                    ))}
                  </SettingSection>
                ))}
              </div>
            </>
          ) : (
            <>
              <header className="flex items-center gap-3 px-3 min-h-[64px] shrink-0 bg-[var(--md-sys-color-surface)]">
                <IconButton variant="tonal" label="返回" onClick={() => setMobileSubPage(null)} className="!bg-[var(--md-sys-color-surface-container-low)] !text-[var(--md-sys-color-on-surface)]">
                  <Icon name="arrow_back" size={20} />
                </IconButton>
                <h2 className="text-[20px] font-medium truncate">{mobileActiveItem?.label ?? translate(language, "navSettings")}</h2>
              </header>
              <div className="flex-1 overflow-y-auto px-4 pt-1 pb-8" style={{ paddingBottom: "max(2rem, env(safe-area-inset-bottom))" }}>
                <ActiveMobileSection activeAnchor={activeAnchor} />
              </div>
            </>
          )}
        </div>
      ) : (
        <div className="flex flex-col h-full min-h-0">
          <div className="flex items-center justify-between gap-3 px-7 pt-5 pb-3 shrink-0">
            <h1 className="text-2xl font-medium tracking-tight">{translate(language, "navSettings")}</h1>
            {searchBox}
          </div>
          <div className="flex-1 min-h-0 flex gap-5 px-7 pb-6 overflow-hidden">
            <nav className="flex flex-col gap-1 overflow-y-auto w-[224px] shrink-0">
              {navItems.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setSection(item.id)}
                  className={`flex items-center gap-3 px-4 h-11 rounded-full text-sm whitespace-nowrap transition-colors cursor-pointer shrink-0 ${
                    section === item.id ? "bg-[var(--md-sys-color-secondary-container)] text-[var(--md-sys-color-on-secondary-container)] font-medium" : "text-[var(--md-sys-color-on-surface-variant)] hover:bg-[var(--md-sys-color-surface-container)]"
                  }`}
                >
                  <Icon name={item.icon} size={19} />
                  <span>{item.label}</span>
                </button>
              ))}
            </nav>
            <div className="flex-1 min-w-0 overflow-y-auto pr-1">
              <div className="max-w-[760px]"><ActiveDesktopSection activeAnchor={activeAnchor} /></div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
