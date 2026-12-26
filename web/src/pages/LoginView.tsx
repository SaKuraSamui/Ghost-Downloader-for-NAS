import { useState, type FormEvent } from "react";
import logoUrl from "../assets/logo.png";
import backdropLight from "../assets/backdrop-light.jpg";
import backdropDark from "../assets/backdrop-dark.jpg";
import { useAppStore } from "../bridge/store";
import type { ThemeMode } from "../types/bridge";
import type { ResolvedTheme } from "../utils/fnosTheme";
import { Button, IconButton } from "../components/md3/Button";
import { Icon, type IconName } from "../components/md3/Icon";
import { TextField } from "../components/md3/TextField";

const NEXT_THEME: Record<ThemeMode, ThemeMode> = { system: "light", light: "dark", dark: "system" };
const THEME_ICON: Record<ThemeMode, IconName> = { system: "contrast", light: "light_mode", dark: "dark_mode" };

export function LoginView({ resolvedTheme = "dark" }: { resolvedTheme?: ResolvedTheme }) {
  const { login, themeMode, setThemeMode } = useAppStore();
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!password || submitting) return;
    setSubmitting(true);
    setError("");
    try {
      await login(username.trim() || "admin", password);
    } catch (err) {
      setError(err instanceof Error ? err.message : "用户名或密码错误");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="relative flex items-center justify-center min-h-full w-full p-4 overflow-hidden text-[var(--md-sys-color-on-surface)]">
      <div
        aria-hidden="true"
        style={{ backgroundImage: `url(${backdropLight})` }}
        className={`pointer-events-none absolute inset-0 bg-cover bg-center bg-no-repeat transition-opacity duration-300 ${resolvedTheme === "light" ? "opacity-100" : "opacity-0"}`}
      />
      <div
        aria-hidden="true"
        style={{ backgroundImage: `url(${backdropDark})` }}
        className={`pointer-events-none absolute inset-0 bg-cover bg-center bg-no-repeat transition-opacity duration-300 ${resolvedTheme === "dark" ? "opacity-100" : "opacity-0"}`}
      />
      <div className="absolute top-4 right-4 z-10">
        <IconButton
          label="切换主题"
          onClick={() => setThemeMode(NEXT_THEME[themeMode])}
          className="!bg-[var(--md-sys-color-surface-container-low)]/80 backdrop-blur-md"
        >
          <Icon name={THEME_ICON[themeMode]} size={20} />
        </IconButton>
      </div>

      <form
        onSubmit={handleSubmit}
        className={`relative z-10 w-full max-w-[380px] rounded-[28px] bg-[var(--md-sys-color-surface-container-low)]/92 backdrop-blur-md p-7 space-y-5 ${
          resolvedTheme === "dark"
            ? "ring-1 ring-white/12 shadow-[0_24px_64px_rgba(0,0,0,0.58),0_6px_20px_rgba(0,0,0,0.38)]"
            : "ring-1 ring-black/8 shadow-[0_24px_64px_rgba(15,23,42,0.18),0_6px_20px_rgba(15,23,42,0.10)]"
        }`}
      >
        <div className="flex flex-col items-center text-center gap-2.5">
          <img src={logoUrl} alt="Ghost Downloader" className="w-14 h-14 rounded-[18px] object-contain shadow-sm" />
          <div>
            <h1 className="text-xl font-semibold tracking-tight">Ghost Downloader</h1>
            <p className="text-xs text-[var(--md-sys-color-on-surface-variant)] mt-0.5">Docker NAS 管理控制台</p>
          </div>
        </div>

        <div className="space-y-3">
          <TextField label="用户名" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" />
          <TextField
            label="密码"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="请输入访问密码"
            autoComplete="current-password"
            autoFocus
          />
        </div>

        {error && (
          <div className="rounded-[12px] bg-[var(--md-sys-color-error-container)] text-[var(--md-sys-color-on-error-container)] px-3 py-2 text-xs">
            {error}
          </div>
        )}

        <Button type="submit" variant="filled" className="w-full h-11" disabled={submitting || !password}>
          {submitting ? "正在登录…" : "登录"}
        </Button>
      </form>
    </div>
  );
}
