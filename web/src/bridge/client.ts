import type { ConnectionStatus, HealthInfo, NasFsListResponse, NasFsRootsResponse } from "../types/bridge";

type Listener = (key: string, data: unknown) => void;
type StatusListener = (status: ConnectionStatus) => void;
type ApiEnvelope<T> = {
  ok?: boolean; result?: T; data?: T;
  error?: string | { code?: string; message?: string; defaultRoot?: string; params?: { defaultRoot?: string } };
};

export class NasFsError extends Error {
  constructor(message: string, public code?: string, public defaultRoot?: string) {
    super(message);
    this.name = "NasFsError";
  }
}

function getAppBaseUrl(): string {
  const url = new URL(window.location.href);
  url.search = "";
  url.hash = "";
  if (!url.pathname.endsWith("/") && !/\.[^/]+$/.test(url.pathname)) url.pathname += "/";
  return url.toString();
}

export const resolveApiUrl = (p: string): string => new URL(p.replace(/^\/+/, ""), getAppBaseUrl()).toString();
export const resolveWsUrl = (p: string): string => {
  const u = new URL(p.replace(/^\/+/, ""), getAppBaseUrl());
  u.protocol = u.protocol === "https:" ? "wss:" : "ws:";
  return u.toString();
};

async function fetchJson<T>(path: string, init?: RequestInit, fallbackCode?: (status: number) => string | undefined): Promise<T> {
  const res = await fetch(resolveApiUrl(path), init);
  const payload = (await res.json().catch(() => ({}))) as ApiEnvelope<T>;
  if (!res.ok || payload.ok === false) {
    const err = payload.error;
    const msg = typeof err === "string" ? err : err?.message || `Request failed (${res.status})`;
    const code = (typeof err === "object" ? err?.code : undefined) ?? fallbackCode?.(res.status);
    const defaultRoot = typeof err === "object" ? (err?.defaultRoot ?? err?.params?.defaultRoot) : undefined;
    throw code || defaultRoot ? new NasFsError(msg, code, defaultRoot) : new Error(msg);
  }
  return (payload.result !== undefined ? payload.result : payload.data ?? payload) as T;
}

export class BridgeClient {
  private ws: WebSocket | null = null;
  private reconnectTimer: number | null = null;
  private heartbeatTimer: number | null = null;
  private attempt = 0;
  private closed = false;
  private stateListeners = new Map<string, Set<Listener>>();
  private eventListeners = new Map<string, Set<Listener>>();
  private statusListeners = new Set<StatusListener>();
  private stateCache = new Map<string, unknown>();
  private status: ConnectionStatus = "connecting";

  connect(): void {
    this.closed = false;
    if (this.ws && this.ws.readyState <= WebSocket.OPEN) return;
    this.setStatus(this.attempt === 0 ? "connecting" : "reconnecting");
    try {
      const ws = new WebSocket(resolveWsUrl("bridge"));
      this.ws = ws;
      ws.onopen = () => {
        this.attempt = 0;
        this.setStatus("connected");
        this.stopHeartbeat();
        this.heartbeatTimer = window.setInterval(() => {
          if (this.ws?.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify({ type: "ping" }));
        }, 25000);
      };
      ws.onmessage = (ev) => {
        try {
          const { type, key, data } = JSON.parse(ev.data as string) as { type?: string; key?: string; data?: unknown };
          if (!key) return;
          if (type === "state") {
            this.stateCache.set(key, data);
            this.dispatch(this.stateListeners, key, data);
          } else if (type === "event") {
            this.dispatch(this.eventListeners, key, data);
          }
        } catch { /* ignore malformed frames */ }
      };
      ws.onclose = () => {
        this.stopHeartbeat();
        this.ws = null;
        if (this.closed) return this.setStatus("disconnected");
        this.setStatus("reconnecting");
        const delay = Math.min(1000 * 1.6 ** this.attempt++, 15000);
        if (this.reconnectTimer !== null) window.clearTimeout(this.reconnectTimer);
        this.reconnectTimer = window.setTimeout(() => this.connect(), delay);
      };
    } catch {
      this.setStatus("reconnecting");
    }
  }

  disconnect(): void {
    this.closed = true;
    this.stopHeartbeat();
    if (this.reconnectTimer !== null) window.clearTimeout(this.reconnectTimer);
    this.reconnectTimer = null;
    this.ws?.close();
    this.ws = null;
    this.setStatus("disconnected");
  }

  reconnectNow(): void {
    if (this.reconnectTimer !== null) window.clearTimeout(this.reconnectTimer);
    this.reconnectTimer = null;
    this.attempt = 0;
    this.ws?.close();
    this.ws = null;
    this.connect();
  }

  private stopHeartbeat(): void {
    if (this.heartbeatTimer !== null) window.clearInterval(this.heartbeatTimer);
    this.heartbeatTimer = null;
  }

  private dispatch(map: Map<string, Set<Listener>>, key: string, data: unknown): void {
    map.get(key)?.forEach((fn) => fn(key, data));
    map.get("*")?.forEach((fn) => fn(key, data));
  }

  private setStatus(next: ConnectionStatus): void {
    if (this.status === next) return;
    this.status = next;
    this.statusListeners.forEach((fn) => fn(next));
  }

  getStatus = (): ConnectionStatus => this.status;

  onStatus(listener: StatusListener): () => void {
    this.statusListeners.add(listener);
    listener(this.status);
    return () => this.statusListeners.delete(listener);
  }

  private addListener<T>(map: Map<string, Set<Listener>>, key: string, fn: (data: T) => void): () => void {
    const wrapped: Listener = (_k, data) => fn(data as T);
    let set = map.get(key);
    if (!set) map.set(key, (set = new Set()));
    set.add(wrapped);
    return () => set?.delete(wrapped);
  }

  observe<T = unknown>(key: string, fn: (data: T) => void): () => void {
    const unsub = this.addListener(this.stateListeners, key, fn);
    if (this.stateCache.has(key)) fn(this.stateCache.get(key) as T);
    return unsub;
  }

  observeEvent<T = unknown>(key: string, fn: (data: T) => void): () => void {
    return this.addListener(this.eventListeners, key, fn);
  }

  query<T = unknown>(name: string, ...args: unknown[]): Promise<T> {
    return fetchJson<T>(`api/bridge/${encodeURIComponent(name)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ args }),
    });
  }

  async invoke(name: string, ...args: unknown[]): Promise<void> {
    await this.query(name, ...args);
  }

  getNasRoots(): Promise<NasFsRootsResponse> {
    return fetchJson<NasFsRootsResponse>("api/fs/roots");
  }

  listNasFs(path?: string, dirsOnly = true): Promise<NasFsListResponse> {
    const params = new URLSearchParams();
    if (path) params.set("path", path);
    if (dirsOnly) params.set("dirsOnly", "true");
    return fetchJson<NasFsListResponse>(
      `api/fs/list${params.toString() ? `?${params}` : ""}`,
      undefined,
      (s) => (s === 403 ? "PERMISSION_DENIED" : s === 404 ? "PATH_NOT_FOUND" : undefined)
    );
  }

  async mkdirNasFs(parentPath: string, name: string): Promise<string> {
    const data = await fetchJson<{ path?: string }>(
      "api/fs/mkdir",
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ path: parentPath, name }) },
      (s) => (s === 403 ? "READ_ONLY_DIR" : undefined)
    );
    return data?.path ?? `${parentPath.replace(/\/$/, "")}/${name}`;
  }

  getNasDownloadUrl(path: string): string {
    return resolveApiUrl(`api/fs/download?path=${encodeURIComponent(path)}`);
  }

  getTaskStreamUrl(taskId: string): string {
    return resolveApiUrl(`api/tasks/${encodeURIComponent(taskId)}/stream`);
  }

  fetchHealth(): Promise<HealthInfo> {
    return fetchJson<HealthInfo>("api/health");
  }

  async login(username: string, password: string): Promise<void> {
    await fetchJson("api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
  }

  async logout(): Promise<void> {
    await fetchJson("api/auth/logout", { method: "POST" });
  }
}

export const bridge = new BridgeClient();
