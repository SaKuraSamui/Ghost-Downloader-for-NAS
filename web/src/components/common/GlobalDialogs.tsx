import { useState } from "react";
import { useShallow } from "zustand/react/shallow";
import { bridge } from "../../bridge/client";
import { useAppStore } from "../../bridge/store";
import { translate } from "../../i18n";
import { formatSize, formatTimestamp } from "../../utils/format";
import { Dialog } from "../md3/Dialog";
import { Button } from "../md3/Button";
import { Icon } from "../md3/Icon";

export function ReconnectBanner() {
  const connection = useAppStore((s) => s.connection);
  const language = useAppStore((s) => s.language);
  if (connection === "connected" || connection === "connecting") return null;

  return (
    <div role="alert" className="flex items-center justify-between gap-3 px-4 py-2 bg-[var(--md-sys-color-error-container)] text-[var(--md-sys-color-on-error-container)] text-xs sm:text-sm shrink-0">
      <div className="flex items-center gap-2 min-w-0">
        <Icon name="wifi_off" size={18} />
        <span className="truncate">{translate(language, connection === "reconnecting" ? "reconnectingBanner" : "disconnectedBanner")}</span>
      </div>
      <Button size="sm" variant="tonal" onClick={() => bridge.reconnectNow()} className="shrink-0">
        {translate(language, "reconnectNow")}
      </Button>
    </div>
  );
}

export function GlobalDialogs() {
  const { platform, language, peerPairRequest, resolvePeerPair, nameConflict, resolveNameConflict } = useAppStore(
    useShallow((s) => ({
      platform: s.platform,
      language: s.language,
      peerPairRequest: s.peerPairRequest,
      resolvePeerPair: s.resolvePeerPair,
      nameConflict: s.nameConflict,
      resolveNameConflict: s.resolveNameConflict,
    }))
  );
  const [applyToRest, setApplyToRest] = useState(false);

  return (
    <>
      <Dialog
        open={Boolean(peerPairRequest)}
        onOpenChange={(o) => !o && peerPairRequest && resolvePeerPair(peerPairRequest.id, false)}
        title="PC 桌面端配对请求"
        showCloseButton={false}
        footer={peerPairRequest && (
          <>
            <Button variant="text" onClick={() => resolvePeerPair(peerPairRequest.id, false)}>拒绝</Button>
            <Button variant="filled" onClick={() => resolvePeerPair(peerPairRequest.id, true)}>批准连接</Button>
          </>
        )}
      >
        {peerPairRequest && (
          <div className="text-sm text-[var(--md-sys-color-on-surface-variant)] space-y-2">
            <p>检测到桌面端 Ghost Downloader 请求与当前{platform === "docker" ? " Docker NAS " : "飞牛 NAS "}建立互联：</p>
            <div className="rounded-[12px] bg-[var(--md-sys-color-surface-container-low)] p-3 text-xs font-mono space-y-1">
              <div>设备名称: {peerPairRequest.clientName || "未知设备"}</div>
              {peerPairRequest.version && <div>插件版本: v{peerPairRequest.version}</div>}
              <div>来源 IP: {peerPairRequest.address || "未知"}</div>
            </div>
          </div>
        )}
      </Dialog>

      <Dialog
        open={Boolean(nameConflict)}
        onOpenChange={(o) => !o && nameConflict && resolveNameConflict(nameConflict.taskId, "", applyToRest)}
        title={translate(language, "conflictTitle")}
        showCloseButton={false}
        footer={nameConflict && (
          <div className="flex flex-wrap items-center justify-end gap-2 w-full">
            <Button variant="text" onClick={() => resolveNameConflict(nameConflict.taskId, "", applyToRest)}>{translate(language, "conflictSkip")}</Button>
            <Button variant="outlined" onClick={() => resolveNameConflict(nameConflict.taskId, "overwrite", applyToRest)}>{translate(language, "conflictOverwrite")}</Button>
            <Button variant="filled" onClick={() => resolveNameConflict(nameConflict.taskId, "keepBoth", applyToRest)}>{translate(language, "conflictKeepBoth")}</Button>
          </div>
        )}
      >
        {nameConflict && (
          <div className="space-y-3 text-sm">
            <p className="text-[var(--md-sys-color-on-surface-variant)]">
              目标目录中已存在同名{nameConflict.isFolder ? "文件夹" : "文件"}：
            </p>
            <div className="rounded-[12px] bg-[var(--md-sys-color-surface-container-low)] p-3 font-mono text-xs break-all space-y-1">
              <div className="font-semibold">{nameConflict.name}</div>
              {!nameConflict.isFolder && typeof nameConflict.existingSize === "number" && (
                <div className="text-[var(--md-sys-color-on-surface-variant)]">
                  已有大小: {formatSize(nameConflict.existingSize)}
                  {nameConflict.modifiedAt ? `，修改于 ${formatTimestamp(nameConflict.modifiedAt)}` : ""}
                </div>
              )}
              {typeof nameConflict.newSize === "number" && nameConflict.newSize > 0 && (
                <div className="text-[var(--md-sys-color-on-surface-variant)]">
                  新文件大小: {formatSize(nameConflict.newSize)}
                </div>
              )}
            </div>
            {(nameConflict.restCount ?? 0) > 0 && (
              <label className="flex items-center gap-2 text-xs text-[var(--md-sys-color-on-surface-variant)] cursor-pointer select-none">
                <input type="checkbox" checked={applyToRest} onChange={(e) => setApplyToRest(e.target.checked)} className="accent-[var(--md-sys-color-primary)] w-4 h-4" />
                {translate(language, "conflictApplyRest")}（其余 {nameConflict.restCount} 项）
              </label>
            )}
          </div>
        )}
      </Dialog>
    </>
  );
}
