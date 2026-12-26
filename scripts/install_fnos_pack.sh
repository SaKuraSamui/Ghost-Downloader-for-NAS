#!/usr/bin/env bash
set -euo pipefail

PACK_ID="fnos_pack"
DOWNLOAD_URL="https://github.com/SaKuraSamui/Ghost-Downloader-for-fnOS/releases/latest/download/fnos_pack.zip"
FEATURES_DIR=""
ZIP_PATH=""
UNINSTALL=0

while [ "$#" -gt 0 ]; do
  case "$1" in
    --features-dir)
      FEATURES_DIR="${2:-}"
      shift 2
      ;;
    --zip)
      ZIP_PATH="${2:-}"
      shift 2
      ;;
    --uninstall)
      UNINSTALL=1
      shift
      ;;
    -h|--help)
      echo "Usage: install_fnos_pack.sh [--features-dir DIR] [--zip FILE] [--uninstall]"
      exit 0
      ;;
    *)
      echo "[ERROR] Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

if [ -z "$FEATURES_DIR" ]; then
  OS_NAME="$(uname -s)"
  case "$OS_NAME" in
    Darwin)
      FEATURES_DIR="$HOME/Library/Application Support/GhostDownloader/features"
      ;;
    *)
      DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
      FEATURES_DIR="$DATA_HOME/GhostDownloader/features"
      ;;
  esac
fi

TARGET_DIR="$FEATURES_DIR/$PACK_ID"

is_gd_running() {
  if command -v pgrep >/dev/null 2>&1; then
    pgrep -fi "Ghost[-_ ]?Downloader" >/dev/null 2>&1 && return 0
  fi
  return 1
}

if [ "$UNINSTALL" -eq 1 ]; then
  if [ -e "$TARGET_DIR" ]; then
    rm -rf "$TARGET_DIR"
    echo "[OK] 已卸载 $PACK_ID ($TARGET_DIR)"
  else
    echo "[INFO] 未检测到已安装的 $PACK_ID ($TARGET_DIR)"
  fi
  if is_gd_running; then
    echo "[提示] 检测到 Ghost Downloader 3 正在运行，请重启 Ghost Downloader 3 生效。"
  else
    echo "[完成] 卸载完成。"
  fi
  exit 0
fi

TEMP_ROOT="$(mktemp -d)"
STAGE_DIR=""
cleanup() {
  rm -rf "$TEMP_ROOT"
  if [ -n "$STAGE_DIR" ] && [ -e "$STAGE_DIR" ]; then
    rm -rf "$STAGE_DIR"
  fi
}
trap cleanup EXIT

EXTRACT_DIR="$TEMP_ROOT/extract"
ZIP_FILE="$TEMP_ROOT/fnos_pack.zip"
mkdir -p "$EXTRACT_DIR"

if [ -n "$ZIP_PATH" ]; then
  if [ ! -f "$ZIP_PATH" ]; then
    echo "[ERROR] 指定的压缩包不存在: $ZIP_PATH" >&2
    exit 1
  fi
  ZIP_FILE="$ZIP_PATH"
  echo "[1/3] 使用本地压缩包: $ZIP_FILE"
else
  echo "[1/3] 正在下载 fnos_pack.zip ..."
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL "$DOWNLOAD_URL" -o "$ZIP_FILE"
  elif command -v wget >/dev/null 2>&1; then
    wget -qO "$ZIP_FILE" "$DOWNLOAD_URL"
  else
    echo "[ERROR] 未找到 curl 或 wget，请手动下载后使用 --zip 指定路径。" >&2
    exit 1
  fi
fi

echo "[2/3] 正在解压并校验功能包 ..."
if command -v unzip >/dev/null 2>&1; then
  unzip -q "$ZIP_FILE" -d "$EXTRACT_DIR"
elif command -v python3 >/dev/null 2>&1; then
  python3 -m zipfile -e "$ZIP_FILE" "$EXTRACT_DIR"
else
  echo "[ERROR] 未找到 unzip 或 python3，无法解压功能包。" >&2
  exit 1
fi

SOURCE_DIR="$EXTRACT_DIR"
if [ ! -f "$SOURCE_DIR/manifest.toml" ]; then
  if [ -f "$EXTRACT_DIR/$PACK_ID/manifest.toml" ]; then
    SOURCE_DIR="$EXTRACT_DIR/$PACK_ID"
  else
    echo "[ERROR] 功能包校验失败：未找到 manifest.toml" >&2
    exit 1
  fi
fi

echo "[3/3] 正在安装到 $TARGET_DIR ..."
mkdir -p "$FEATURES_DIR"
STAGE_DIR="$FEATURES_DIR/${PACK_ID}_staging_$$"
cp -R "$SOURCE_DIR" "$STAGE_DIR"
rm -rf "$TARGET_DIR"
mv "$STAGE_DIR" "$TARGET_DIR"
STAGE_DIR=""

echo "[OK] $PACK_ID 安装成功: $TARGET_DIR"
if is_gd_running; then
  echo "[提示] 检测到 Ghost Downloader 3 正在运行，请重启 Ghost Downloader 3 生效。"
else
  echo "[提示] 启动 Ghost Downloader 3 后即可在左侧栏看到「NAS 设置」。"
fi
