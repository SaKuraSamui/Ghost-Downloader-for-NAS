import { useEffect, useState } from "react";
import { bridge } from "../../bridge/client";
import { useAppStore } from "../../bridge/store";
import { translate } from "../../i18n";
import { Dialog } from "../md3/Dialog";
import { Button } from "../md3/Button";
import { Switch } from "../md3/Switch";
import { TextField } from "../md3/TextField";

export function DeleteTasksDialog({ open, count, defaultDeleteFiles, onOpenChange, onConfirm }: {
  open: boolean; count: number; defaultDeleteFiles: boolean; onOpenChange: (o: boolean) => void; onConfirm: (del: boolean) => void;
}) {
  const language = useAppStore((s) => s.language);
  const [deleteFiles, setDeleteFiles] = useState(defaultDeleteFiles);
  useEffect(() => { if (open) setDeleteFiles(defaultDeleteFiles); }, [open, defaultDeleteFiles]);

  return (
    <Dialog
      open={open} onOpenChange={onOpenChange} title={translate(language, "deleteConfirmTitle")}
      footer={
        <>
          <Button variant="text" onClick={() => onOpenChange(false)}>{translate(language, "actionCancel")}</Button>
          <Button variant="danger" onClick={() => { onConfirm(deleteFiles); onOpenChange(false); }}>{translate(language, "actionDelete")}</Button>
        </>
      }
    >
      <div className="space-y-4 text-sm">
        <p className="text-[var(--md-sys-color-on-surface-variant)]">{translate(language, "deleteConfirmDesc", { n: count })}</p>
        <label className="flex items-center gap-2.5 cursor-pointer select-none">
          <input type="checkbox" checked={deleteFiles} onChange={(e) => setDeleteFiles(e.target.checked)} className="w-4 h-4 accent-[var(--md-sys-color-error)]" />
          <span>{translate(language, "deleteFilesAlso")}</span>
        </label>
      </div>
    </Dialog>
  );
}

export function SpeedLimitDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const language = useAppStore((s) => s.language);
  const settings = useAppStore((s) => s.settings);
  const updateSetting = useAppStore((s) => s.updateSetting);
  const [enabled, setEnabled] = useState(false);
  const [limitKb, setLimitKb] = useState("4096");

  useEffect(() => {
    if (open && settings) {
      setEnabled(Boolean(settings.isSpeedLimitEnabled));
      setLimitKb(String(Math.max(1, Math.round((settings.speedLimitation || 4194304) / 1024))));
    }
  }, [open, settings]);

  const handleSave = async () => {
    const kb = Math.min(102400, Math.max(1, Number(limitKb) || 1024));
    await updateSetting("speedLimitation", kb * 1024);
    await updateSetting("isSpeedLimitEnabled", enabled);
    onOpenChange(false);
  };

  return (
    <Dialog
      open={open} onOpenChange={onOpenChange} title={translate(language, "speedLimitTitle")} maxWidthClass="max-w-[420px]"
      footer={
        <>
          <Button variant="text" onClick={() => onOpenChange(false)}>{translate(language, "actionCancel")}</Button>
          <Button variant="filled" onClick={handleSave}>{translate(language, "actionSave")}</Button>
        </>
      }
    >
      <div className="space-y-4">
        <div className="flex items-center justify-between">
          <span className="text-sm">{translate(language, "speedLimitEnable")}</span>
          <Switch checked={enabled} onCheckedChange={setEnabled} />
        </div>
        <TextField type="number" label={translate(language, "speedLimitValue")} value={limitKb} onChange={(e) => setLimitKb(e.target.value)} disabled={!enabled} min={1} max={102400} />
      </div>
    </Dialog>
  );
}

const FALLBACK_ALGORITHMS = ["md5", "sha1", "sha256", "sha512"];

export function ChecksumDialog({ open, computed, onOpenChange, onSelectAlgorithm }: {
  open: boolean; computed: string[]; onOpenChange: (o: boolean) => void; onSelectAlgorithm: (alg: string) => void;
}) {
  const language = useAppStore((s) => s.language);
  const [algorithms, setAlgorithms] = useState<string[]>(FALLBACK_ALGORITHMS);

  useEffect(() => {
    if (!open) return;
    bridge.query<string[]>("checksumAlgorithms")
      .then((list) => Array.isArray(list) && list.length > 0 && setAlgorithms(list))
      .catch(() => {});
  }, [open]);

  return (
    <Dialog
      open={open} onOpenChange={onOpenChange} title={translate(language, "actionChecksum")} description="选择要计算的哈希校验算法" maxWidthClass="max-w-[380px]"
      footer={<Button variant="text" onClick={() => onOpenChange(false)}>{translate(language, "actionClose")}</Button>}
    >
      <div className="flex flex-col gap-1.5">
        {algorithms.map((alg) => (
          <button key={alg} type="button" onClick={() => { onSelectAlgorithm(alg); onOpenChange(false); }} className="flex items-center justify-between px-4 py-3 rounded-[14px] bg-[var(--md-sys-color-surface)] hover:bg-[var(--md-sys-color-surface-container)] transition-colors cursor-pointer text-sm">
            <span className="font-medium uppercase">{alg}</span>
            {computed.includes(alg) && <span className="text-xs text-[var(--md-sys-color-primary)]">已计算</span>}
          </button>
        ))}
      </div>
    </Dialog>
  );
}
