# Ghost Downloader NAS — 多阶段多架构 Docker 镜像（支持 linux/amd64 与 linux/arm64）
#
# 构建示例：
#   docker build -t ghost-downloader-nas:latest .
#   docker build --build-arg INCLUDE_FFMPEG=false -t ghost-downloader-nas:slim .
#   docker build --build-arg GD3_REF=main -t ghost-downloader-nas:latest .

# ==============================================================================
# Stage 1: 使用 Bun 构建原生 MD3 WebUI 前端静态产物
# ==============================================================================
FROM oven/bun:1-slim AS web-builder

WORKDIR /src/web
COPY web/package.json web/bun.lock* ./
RUN bun install --frozen-lockfile || bun install

COPY web/ ./
RUN bun run build

# ==============================================================================
# Stage 2: 从上游 Ghost-Downloader-3 零分叉同步纯 Python 核心引擎与 13 个无 Qt Pack
# ==============================================================================
FROM python:3.13-slim-bookworm AS engine-sync

ARG GD3_REPO=https://github.com/XiaoYouChR/Ghost-Downloader-3.git
ARG GD3_REF=main

WORKDIR /sync
RUN apt-get update \
    && apt-get install -y --no-install-recommends git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY scripts/sync_engine.py /sync/scripts/sync_engine.py

RUN git clone --depth 1 --branch "${GD3_REF}" "${GD3_REPO}" /tmp/gd3 \
    || (git clone --depth 1 "${GD3_REPO}" /tmp/gd3 \
        && git -C /tmp/gd3 fetch --depth 1 origin "${GD3_REF}" \
        && git -C /tmp/gd3 checkout FETCH_HEAD) \
    && python3 /sync/scripts/sync_engine.py --source /tmp/gd3 --dest /out/vendor_engine \
    && rm -rf /tmp/gd3

# ==============================================================================
# Stage 3: 最终精简运行时镜像（零 PySide6/Qt，支持 PUID/PGID 降权）
# ==============================================================================
FROM python:3.13-slim-bookworm AS runtime

ARG INCLUDE_FFMPEG=true
ARG PIP_INDEX_URL=""

LABEL org.opencontainers.image.title="Ghost Downloader NAS" \
      org.opencontainers.image.description="Multi-protocol headless downloader with Material Design 3 WebUI and Desktop Peer Link" \
      org.opencontainers.image.source="https://github.com/SaKuraSamui/Ghost-Downloader-for-fnOS" \
      org.opencontainers.image.licenses="GPL-3.0-only"

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        gosu \
        tzdata \
        $( [ "${INCLUDE_FFMPEG}" = "true" ] && echo "ffmpeg" ) \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 从单一事实来源 requirements-nas.txt 安装无头 Python 依赖（严格 --only-binary=:all:，零 PySide6/Qt）
COPY requirements-nas.txt /app/requirements-nas.txt
RUN pip install --no-cache-dir --only-binary=:all: \
        $( [ -n "${PIP_INDEX_URL}" ] && echo "-i ${PIP_INDEX_URL}" ) \
        -r /app/requirements-nas.txt

COPY server/ /app/server/
COPY --from=engine-sync /out/vendor_engine /app/server/vendor_engine
COPY --from=web-builder /src/web/dist /app/web/dist
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh

ENV GD_PLATFORM=docker \
    GD_DATA_DIR=/config \
    GD_DOWNLOAD_ROOTS=/downloads \
    GD_WEB_PORT=8080 \
    PUID=1000 \
    PGID=1000 \
    UMASK=0002 \
    TZ=Asia/Shanghai \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

# 8080: WebUI | 14371: 桌面端互联 Peer Link | 6800: Aria2 RPC
EXPOSE 8080 14371 6800

VOLUME ["/config", "/downloads"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:${GD_WEB_PORT:-8080}/api/health" > /dev/null || exit 1

ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
