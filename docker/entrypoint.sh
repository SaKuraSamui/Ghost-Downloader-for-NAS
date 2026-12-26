#!/bin/bash
# Ghost Downloader NAS Docker 入口脚本（标准 PUID/PGID/UMASK 降权模型）
# 兼容：Synology (PGID=100)、Unraid (PUID=99/PGID=100)、TrueNAS (--user)、
#       只读媒体挂载 (:ro)、NFS root_squash、PUID=0/PGID=0 显式 root 运行。
set -euo pipefail

log_warn() {
  echo "[entrypoint] WARNING: $*" >&2
}

PUID="${PUID:-1000}"
PGID="${PGID:-1000}"
UMASK="${UMASK:-0002}"
GD_DATA_DIR="${GD_DATA_DIR:-/config}"
GD_DOWNLOAD_ROOTS="${GD_DOWNLOAD_ROOTS:-/downloads}"
_NORMALIZED_ROOTS="${GD_DOWNLOAD_ROOTS//,/:}"
GD_WEB_PORT="${GD_WEB_PORT:-8080}"
TZ="${TZ:-Asia/Shanghai}"

# 1. 校验环境变量输入合法性，非法值安全回退默认值
if ! [[ "$PUID" =~ ^[0-9]+$ ]]; then
  log_warn "Invalid PUID='${PUID}', falling back to 1000"
  PUID=1000
fi
if ! [[ "$PGID" =~ ^[0-9]+$ ]]; then
  log_warn "Invalid PGID='${PGID}', falling back to 1000"
  PGID=1000
fi
if ! [[ "$UMASK" =~ ^0?[0-7]{3}$ ]]; then
  log_warn "Invalid UMASK='${UMASK}', falling back to 0002"
  UMASK=0002
fi

umask "$UMASK"

export HOME="$GD_DATA_DIR"
export XDG_CONFIG_HOME="${GD_DATA_DIR}/.config"
export XDG_CACHE_HOME="${GD_DATA_DIR}/.cache"

ensure_dirs() {
  if [ ! -d "$GD_DATA_DIR" ]; then
    mkdir -p "$GD_DATA_DIR" 2>/dev/null || log_warn "Cannot create GD_DATA_DIR=${GD_DATA_DIR}"
  fi
  mkdir -p "$XDG_CONFIG_HOME" "$XDG_CACHE_HOME" 2>/dev/null || true

  local -a roots=()
  local dir
  IFS=':' read -r -a roots <<< "$_NORMALIZED_ROOTS"
  for dir in "${roots[@]}"; do
    [ -n "$dir" ] || continue
    if [ ! -d "$dir" ]; then
      # 容错：只读挂载 (:ro) 或 NFS root_squash 目录创建失败不导致容器 CrashLoop
      mkdir -p "$dir" 2>/dev/null || log_warn "Cannot create download root '${dir}' (read-only or permission denied)"
    fi
  done
}

# 2. 已以非 root 用户启动（如 docker run --user 1000:100）时直接运行
if [ "$(id -u)" -ne 0 ]; then
  ensure_dirs
  exec python3 -m server.main \
    --host 0.0.0.0 \
    --port "$GD_WEB_PORT" \
    --static-dir /app/web/dist \
    "$@"
fi

# 3. 时区配置（容错只读根文件系统）
if [ -n "$TZ" ] && [ -f "/usr/share/zoneinfo/$TZ" ]; then
  ln -snf "/usr/share/zoneinfo/$TZ" /etc/localtime 2>/dev/null || true
  echo "$TZ" > /etc/timezone 2>/dev/null || true
fi

ensure_dirs

# 4. 显式指定 PUID=0 且 PGID=0 时直接以 root 运行，不调用 gosu
if [ "$PUID" -eq 0 ] && [ "$PGID" -eq 0 ]; then
  exec python3 -m server.main \
    --host 0.0.0.0 \
    --port "$GD_WEB_PORT" \
    --static-dir /app/web/dist \
    "$@"
fi

# 5. 按 PGID / PUID 动态创建或复用非 root 运行账户（兼容已存在 PGID=100 users 组等）
if ! getent group "$PGID" >/dev/null 2>&1; then
  groupadd -o -g "$PGID" gd 2>/dev/null || true
fi

if ! getent passwd "$PUID" >/dev/null 2>&1; then
  # -M 不复制 /etc/skel 污染 /config；-N 不额外建同名组；-o 允许非唯一 UID
  useradd -o -M -N -u "$PUID" -g "$PGID" -d "$GD_DATA_DIR" -s /bin/sh gd 2>/dev/null || true
fi

# 6. 修正配置目录属主（容错 NFS root_squash）；下载根目录仅非递归修正顶层挂载点，绝不 chown -R 海量媒体库
chown -R "${PUID}:${PGID}" "$GD_DATA_DIR" 2>/dev/null || log_warn "Partial/skipped chown on ${GD_DATA_DIR} (e.g. NFS root_squash)"

IFS=':' read -r -a _roots <<< "$_NORMALIZED_ROOTS"
for dir in "${_roots[@]}"; do
  [ -n "$dir" ] && [ -d "$dir" ] || continue
  # 仅在顶层挂载点当前归属 root 且可写时尝试非递归 chown，避免触碰 :ro / 非 root 共享卷
  chown "${PUID}:${PGID}" "$dir" 2>/dev/null || true
done

# 7. 经 gosu 降权启动并显式注入 HOME / XDG_*，避免 gosu 回退 /etc/passwd 默认家目录
exec gosu "${PUID}:${PGID}" env \
  HOME="$GD_DATA_DIR" \
  XDG_CONFIG_HOME="$XDG_CONFIG_HOME" \
  XDG_CACHE_HOME="$XDG_CACHE_HOME" \
  python3 -m server.main \
  --host 0.0.0.0 \
  --port "$GD_WEB_PORT" \
  --static-dir /app/web/dist \
  "$@"
