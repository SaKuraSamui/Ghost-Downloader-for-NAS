#!/usr/bin/env python3
"""
Ghost Downloader fnOS 原生 .fpk 构建流水线

功能：
1. 调用 scripts/sync_engine.py 同步 Ghost-Downloader-3 核心引擎与 13 个无 Qt Pack；
2. 组装干净的 staging 目录（fpk/ 骨架 + server/ + web/dist/ -> app/ui/www/ + Python 3.13 运行时 -> app/runtime/）；
3. 严格校验 fnOS 原生包规范（cmd/* 必须 LF、gatewayPrefix 严禁含 '.'、manifest 版本号 X.Y.Z、必需图标与配置）；
4. 调用 .tools/fnpack.exe build 生成 .fpk 安装包并输出到 dist/。
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
FPK_SRC_DIR = REPO_ROOT / "fpk"
SERVER_SRC_DIR = REPO_ROOT / "server"
WEB_DIR = REPO_ROOT / "web"
WEB_DIST_DIR = WEB_DIR / "dist"
SYNC_SCRIPT = REPO_ROOT / "scripts" / "sync_engine.py"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "dist"
DEFAULT_STAGE_DIR = REPO_ROOT / "build" / "fpk_stage"
DEFAULT_OFFLINE_RUNTIMES_DIR = REPO_ROOT / "build" / "offline_runtimes"
WHEEL_CACHE_DIR = REPO_ROOT / "build" / "wheels_linux_py313"
REQUIREMENTS_NAS_FILE = REPO_ROOT / "requirements-nas.txt"
PREBUILT_UPDATER_BIN = REPO_ROOT / "tools" / "updater" / "bin" / "updater"
OFFLINE_RUNTIME_SPECS: dict[str, tuple[str, ...]] = {
    "FFmpeg": ("ffmpeg", "ffprobe"),
    "kelpie": ("kelpie",),
    "M3U8DL": ("N_m3u8DL-RE",),
    "YtDlp": ("qjs", "yt_dlp"),
}

FALLBACK_TOOLS_DIRS = [
    REPO_ROOT / ".tools",
    REPO_ROOT.parent / "Ghost-Downloader-fnOS" / ".tools",
]

IGNORE_PATTERNS = shutil.ignore_patterns(
    "__pycache__",
    "*.pyc",
    "*.pyo",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".DS_Store",
    "Thumbs.db",
)


def log(msg: str) -> None:
    print(f"[build_fpk] {msg}", flush=True)


def fail(msg: str) -> None:
    print(f"[build_fpk] ERROR: {msg}", file=sys.stderr, flush=True)
    sys.exit(1)


def find_tools_dir(explicit: str | None) -> Path:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser().resolve())
    candidates.extend(FALLBACK_TOOLS_DIRS)

    for candidate in candidates:
        if (candidate / "fnpack.exe").is_file() or (candidate / "fnpack").is_file():
            return candidate

    searched = ", ".join(str(p) for p in candidates)
    fail(f"未找到 fnpack 工具，已搜索: {searched}。请使用 --tools-dir 指定包含 fnpack.exe 的目录。")
    raise AssertionError("unreachable")


def find_fnpack_binary(tools_dir: Path) -> Path:
    for name in ("fnpack.exe", "fnpack"):
        path = tools_dir / name
        if path.is_file():
            return path
    fail(f"在 {tools_dir} 中未找到 fnpack.exe 或 fnpack")
    raise AssertionError("unreachable")


def parse_manifest(manifest_path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    for raw_line in manifest_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        data[k.strip()] = v.strip()
    return data


def update_manifest_version(manifest_path: Path, version: str) -> None:
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        fail(f"版本号 '{version}' 不符合 fnOS X.Y.Z 规范")
    lines = manifest_path.read_text(encoding="utf-8").splitlines()
    new_lines: list[str] = []
    replaced = False
    for line in lines:
        if re.match(r"^\s*version\s*=", line):
            new_lines.append(f"version                    = {version}")
            replaced = True
        else:
            new_lines.append(line)
    if not replaced:
        new_lines.insert(1, f"version                    = {version}")
    manifest_path.write_bytes(("\n".join(new_lines) + "\n").encode("utf-8"))


def validate_fpk_skeleton(stage_dir: Path) -> dict[str, str]:
    log("校验 fpk 规范与元信息...")

    required_files = [
        "manifest",
        "ICON.PNG",
        "ICON_256.PNG",
        "LICENSE",
        "config/privilege",
        "config/resource",
        "app/ui/config",
        "cmd/main",
        "cmd/install_init",
        "cmd/install_callback",
        "cmd/upgrade_init",
        "cmd/upgrade_callback",
        "cmd/uninstall_init",
        "cmd/uninstall_callback",
        "cmd/config_init",
        "cmd/config_callback",
        "wizard/install",
        "wizard/config",
        "wizard/uninstall",
    ]
    missing = [rel for rel in required_files if not (stage_dir / rel).is_file()]
    if missing:
        fail(f"fpk 骨架缺少必需文件: {', '.join(missing)}")

    # 1. 校验 manifest
    manifest = parse_manifest(stage_dir / "manifest")
    appname = manifest.get("appname", "")
    version = manifest.get("version", "")
    if not appname:
        fail("manifest 缺少 appname")
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        fail(f"manifest version '{version}' 不符合 X.Y.Z 规范")

    # 2. 校验 app/ui/config 中的 gatewayPrefix 严禁含 '.'
    ui_cfg_path = stage_dir / "app" / "ui" / "config"
    try:
        ui_cfg = json.loads(ui_cfg_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        fail(f"app/ui/config JSON 解析失败: {exc}")

    url_map = ui_cfg.get(".url", {})
    if not isinstance(url_map, dict) or not url_map:
        fail("app/ui/config 缺少有效的 .url 配置")

    for launch_name, entry in url_map.items():
        prefix = entry.get("gatewayPrefix", "")
        if not prefix.startswith("/app/"):
            fail(f"app/ui/config[{launch_name}].gatewayPrefix 必须以 '/app/' 开头，当前: {prefix!r}")
        if "." in prefix:
            fail(f"app/ui/config[{launch_name}].gatewayPrefix 严禁包含点号 '.'，当前: {prefix!r}")
        if entry.get("gatewaySocket") != "app.sock":
            fail(f"app/ui/config[{launch_name}].gatewaySocket 必须为 'app.sock'，当前: {entry.get('gatewaySocket')!r}")

    # 3. 校验 config/privilege 与 config/resource JSON 合法性
    for cfg_rel in ("config/privilege", "config/resource", "wizard/install", "wizard/config", "wizard/uninstall"):
        cfg_path = stage_dir / cfg_rel
        try:
            json.loads(cfg_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            fail(f"{cfg_rel} JSON 解析失败: {exc}")

    # 4. 严格校验 cmd/* 均为 LF 换行符（严禁 CRLF）
    cmd_dir = stage_dir / "cmd"
    crlf_files: list[str] = []
    for script in sorted(cmd_dir.iterdir()):
        if not script.is_file():
            continue
        raw = script.read_bytes()
        if b"\r" in raw:
            crlf_files.append(script.name)
    if crlf_files:
        fail(f"cmd/ 下存在非 LF (含 CR/CRLF) 换行符的脚本: {', '.join(crlf_files)}")

    log(f"校验通过: appname={appname}, version={version}, cmd 脚本全部为 LF")
    return manifest


def run_sync_engine() -> None:
    if not SYNC_SCRIPT.is_file():
        log(f"提示: 未找到 {SYNC_SCRIPT}，跳过引擎同步。")
        return
    log(f"执行引擎同步: {SYNC_SCRIPT}")
    res = subprocess.run([sys.executable, str(SYNC_SCRIPT)], cwd=str(REPO_ROOT))
    if res.returncode != 0:
        fail(f"sync_engine.py 执行失败（退出码 {res.returncode}）")


def build_web_frontend() -> None:
    if not (WEB_DIR / "package.json").is_file():
        fail(f"未找到前端工程 {WEB_DIR / 'package.json'}")
    npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
    log("构建 WebUI 前端 (npm run build)...")
    res = subprocess.run([npm_cmd, "run", "build"], cwd=str(WEB_DIR))
    if res.returncode != 0:
        fail(f"前端构建失败（退出码 {res.returncode}）")


def stage_runtime(stage_app_dir: Path, tools_dir: Path, runtime_source: str | None) -> None:
    target_runtime = stage_app_dir / "runtime"
    if target_runtime.exists():
        shutil.rmtree(target_runtime)

    if runtime_source:
        src = Path(runtime_source).expanduser().resolve()
    else:
        preinstalled = tools_dir / "runtime" / "python"
        tarball = tools_dir / "py313.tar.gz"
        if preinstalled.is_dir():
            src = preinstalled
        elif tarball.is_file():
            src = tarball
        else:
            fail(f"未在 {tools_dir} 中找到 runtime/python 或 py313.tar.gz，请指定 --runtime-source 或使用 --skip-runtime。")
            raise AssertionError("unreachable")

    if src.is_dir():
        log(f"复制内置 Python 3.13 运行时目录: {src} -> {target_runtime}")
        shutil.copytree(src, target_runtime, symlinks=True, ignore=IGNORE_PATTERNS)
    elif src.is_file():
        log(f"解压内置 Python 3.13 运行时包: {src} -> {target_runtime}")
        target_runtime.mkdir(parents=True, exist_ok=True)
        with tarfile.open(src, "r:*") as tf:
            members = tf.getmembers()
            # 自动剥离顶层 python/ 目录前缀，使 runtime/bin/python3.13 直接就位
            strip_prefix = "python/" if members and all(
                m.name == "python" or m.name.startswith("python/") for m in members
            ) else ""

            for member in members:
                rel_name = member.name
                if strip_prefix:
                    if rel_name == "python":
                        continue
                    rel_name = rel_name[len(strip_prefix):]
                if not rel_name or rel_name.startswith("/") or ".." in Path(rel_name).parts:
                    continue
                member.name = rel_name
                if member.issym() or member.islnk():
                    # Windows 非管理员环境解压软链接可能失败，尝试安全回退
                    try:
                        tf.extract(member, path=target_runtime, filter="data")
                    except OSError:
                        pass
                else:
                    tf.extract(member, path=target_runtime, filter="data")
    else:
        fail(f"指定的运行时路径不存在: {src}")

    py_bin = target_runtime / "bin" / "python3.13"
    if not py_bin.is_file():
        fail(f"运行时目录异常，缺少 {py_bin}")

    site_pkgs = target_runtime / "lib" / "python3.13" / "site-packages"
    if site_pkgs.is_dir():
        missing_specs = find_missing_linux_specs(site_pkgs)
        if missing_specs:
            install_linux_wheels(site_pkgs, missing_specs)

    # 清理运行时无需且含大量跨目录软链接的目录（避免 Windows 反斜杠软链接导致 fnOS acl_get_file 10234 失败）
    for trim_rel in ("share/terminfo", "share/man"):
        trim_dir = target_runtime / trim_rel
        if trim_dir.exists():
            shutil.rmtree(trim_dir, ignore_errors=True)

    sanitize_app_symlinks(stage_app_dir)


def sanitize_app_symlinks(stage_app_dir: Path) -> None:
    """清理 stage/app 下的悬空软链接，并将含 Windows 反斜杠的跨目录软链接转为实体文件。"""
    removed_dangling = 0
    materialized = 0
    for root, dirs, files in os.walk(stage_app_dir):
        root_path = Path(root)
        for name in list(dirs) + list(files):
            p = root_path / name
            if not p.is_symlink():
                continue
            target_raw = os.readlink(p)
            resolved = p.resolve()
            if not resolved.exists():
                p.unlink()
                removed_dangling += 1
                continue
            if "\\" in target_raw or "/" in target_raw:
                p.unlink()
                if resolved.is_dir():
                    shutil.copytree(resolved, p, symlinks=False, ignore=IGNORE_PATTERNS)
                else:
                    shutil.copy2(resolved, p)
                materialized += 1
    if removed_dangling or materialized:
        log(f"软链接清理完成: 移除悬空链接 {removed_dangling} 个，实体化跨目录链接 {materialized} 个")


def verify_fpk_symlinks(fpk_path: Path) -> None:
    """严格断言 app.tgz 内零反斜杠软链接、零悬空软链接（防御 fnOS 10234 acl_get_file 错误）。"""
    with tarfile.open(fpk_path, "r:*") as tf:
        app_tgz_member = tf.extractfile("app.tgz")
        if app_tgz_member is None:
            fail("生成的 .fpk 缺少 app.tgz")
        app_tgz_bytes = app_tgz_member.read()

    with tarfile.open(fileobj=io.BytesIO(app_tgz_bytes), mode="r:gz") as atf:
        members = atf.getmembers()
        all_names = {m.name.lstrip("./") for m in members}
        bad_backslash: list[str] = []
        dangling: list[str] = []
        for m in members:
            if not m.issym():
                continue
            name = m.name.lstrip("./")
            link = m.linkname
            if "\\" in link:
                bad_backslash.append(f"{name} -> {link}")
                continue
            if link.startswith("/"):
                continue
            resolved = posixpath.normpath(posixpath.join(posixpath.dirname(name), link))
            if resolved not in all_names:
                dangling.append(f"{name} -> {link} (resolved: {resolved})")

        if bad_backslash:
            fail(f"app.tgz 存在含 Windows 反斜杠的软链接 ({len(bad_backslash)} 个): {bad_backslash[:5]}")
        if dangling:
            fail(f"app.tgz 存在悬空软链接 ({len(dangling)} 个): {dangling[:5]}")
        log("校验通过: app.tgz 零反斜杠软链接、零悬空软链接")


def parse_requirements_nas() -> list[tuple[str, str]]:
    """解析 requirements-nas.txt，返回 [(import_name, pip_spec_without_marker), ...]。"""
    if not REQUIREMENTS_NAS_FILE.is_file():
        fail(f"未找到单一事实来源依赖清单: {REQUIREMENTS_NAS_FILE}")
    specs: list[tuple[str, str]] = []
    for raw in REQUIREMENTS_NAS_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        spec = line.split(";", 1)[0].strip()
        pkg_name = re.split(r"[<>=!~;\[\s]", spec, maxsplit=1)[0].strip().lower()
        if pkg_name:
            specs.append((pkg_name, spec))
    return specs


def find_missing_linux_specs(site_pkgs: Path) -> list[str]:
    installed = {p.name.lower() for p in site_pkgs.iterdir()}
    missing: list[str] = []
    for pkg_name, spec in parse_requirements_nas():
        if pkg_name not in installed:
            missing.append(spec)
    return missing


def install_linux_wheels(site_pkgs: Path, packages: list[str]) -> None:
    """下载（或复用缓存）requirements-nas.txt 中缺失的 Linux x86_64 manylinux_2_28 cp313 轮子并解压。"""
    WHEEL_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cached_whls = sorted(WHEEL_CACHE_DIR.glob("*.whl"))
    cached_prefixes = {w.name.split("-", 1)[0].lower() for w in cached_whls}
    need_download = [
        spec
        for spec in packages
        if re.split(r"[<>=!~;\[\s]", spec, maxsplit=1)[0].strip().lower() not in cached_prefixes
    ]
    if need_download:
        log(f"按 {REQUIREMENTS_NAS_FILE.name} 下载 Linux x86_64 (cp313 / manylinux_2_28) 轮子: {', '.join(need_download)} ...")
        cmd = [
            sys.executable,
            "-m",
            "pip",
            "download",
            *need_download,
            "--dest",
            str(WHEEL_CACHE_DIR),
            "--platform",
            "manylinux_2_28_x86_64",
            "--platform",
            "manylinux_2_17_x86_64",
            "--platform",
            "manylinux2014_x86_64",
            "--platform",
            "any",
            "--python-version",
            "313",
            "--implementation",
            "cp",
            "--abi",
            "cp313",
            "--only-binary=:all:",
        ]
        res = subprocess.run(cmd, cwd=str(REPO_ROOT))
        if res.returncode != 0:
            fail(f"下载 Linux Python 3.13 轮子失败（退出码 {res.returncode}）")
        cached_whls = sorted(WHEEL_CACHE_DIR.glob("*.whl"))

    log(f"安装 {len(cached_whls)} 个 Linux x86_64 轮子到 {site_pkgs} ...")
    for whl in cached_whls:
        with zipfile.ZipFile(whl, "r") as zf:
            for member in zf.infolist():
                if member.filename.startswith("/") or ".." in Path(member.filename).parts:
                    continue
                zf.extract(member, path=site_pkgs)

    still_missing = find_missing_linux_specs(site_pkgs)
    if still_missing:
        fail(f"轮子解压后仍缺少依赖: {', '.join(still_missing)}，请检查 {REQUIREMENTS_NAS_FILE.name} 与 wheel 缓存。")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def stage_offline_runtimes(stage_app_dir: Path, offline_dir: Path) -> None:
    if not offline_dir.is_dir():
        fail(f"未找到离线运行组件目录: {offline_dir}。请先提取 FFmpeg/kelpie/M3U8DL/YtDlp 或使用 --variant online。")

    target_bundled = stage_app_dir / "bundled_runtimes"
    if target_bundled.exists():
        shutil.rmtree(target_bundled)
    target_bundled.mkdir(parents=True, exist_ok=True)

    for subdir, required_entries in OFFLINE_RUNTIME_SPECS.items():
        src = offline_dir / subdir
        if not src.is_dir():
            fail(f"离线运行组件缺少子目录: {src}")
        for entry in required_entries:
            if not (src / entry).exists():
                fail(f"离线运行组件 {subdir} 缺少必需文件/目录: {src / entry}")
        dst = target_bundled / subdir
        log(f"打包离线运行组件: {src} -> {dst}")
        shutil.copytree(src, dst, symlinks=True, ignore=IGNORE_PATTERNS)

    sanitize_app_symlinks(stage_app_dir)


def run_fnpack(
    fnpack_bin: Path,
    stage_dir: Path,
    output_dir: Path,
    appname: str,
    version: str,
    variant: str,
) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    log(f"调用 {fnpack_bin.name} build ({variant}) -d {stage_dir} ...")

    # 在临时输出目录执行 fnpack build，避免产物散落到仓库根目录
    build_out_tmp = stage_dir.parent / f"fnpack_out_{variant}"
    if build_out_tmp.exists():
        shutil.rmtree(build_out_tmp)
    build_out_tmp.mkdir(parents=True, exist_ok=True)

    res = subprocess.run(
        [str(fnpack_bin), "build", "-d", str(stage_dir)],
        cwd=str(build_out_tmp),
        capture_output=True,
        text=True,
    )
    if res.stdout.strip():
        print(res.stdout.strip())
    if res.stderr.strip():
        print(res.stderr.strip(), file=sys.stderr)
    if res.returncode != 0:
        fail(f"fnpack build ({variant}) 失败（退出码 {res.returncode}）")

    fpk_candidates = list(build_out_tmp.glob("*.fpk")) + list(stage_dir.glob("*.fpk"))
    if not fpk_candidates:
        fail(f"fnpack build ({variant}) 未生成 .fpk 文件（已检查 {build_out_tmp} 与 {stage_dir}）")

    produced = fpk_candidates[0]
    final_path = output_dir / f"{appname}-{version}-{variant}.fpk"
    shutil.move(str(produced), str(final_path))
    shutil.rmtree(build_out_tmp, ignore_errors=True)
    return final_path


def main() -> None:
    parser = argparse.ArgumentParser(description="构建 Ghost Downloader fnOS 原生 .fpk 安装包（支持 online/offline/both）")
    parser.add_argument(
        "--variant",
        choices=("online", "offline", "both"),
        default="both",
        help="构建变体：online（在线精简版）、offline（内置离线运行组件版）、both（同时构建两者，默认）",
    )
    parser.add_argument(
        "--offline-runtimes-dir",
        default=str(DEFAULT_OFFLINE_RUNTIMES_DIR),
        help="离线运行组件根目录（默认 build/offline_runtimes，含 FFmpeg/kelpie/M3U8DL/YtDlp）",
    )
    parser.add_argument("--skip-sync", action="store_true", help="跳过 scripts/sync_engine.py 引擎同步")
    parser.add_argument("--skip-web", action="store_true", help="跳过复制前端静态产物 web/dist/")
    parser.add_argument("--build-web", action="store_true", help="打包前先执行 web/ 的 npm run build")
    parser.add_argument("--skip-runtime", action="store_true", help="跳过打包内置 Python 3.13 运行时（开发期快速打包）")
    parser.add_argument("--tools-dir", default=None, help="包含 fnpack.exe 与 py313.tar.gz 的 .tools 目录路径")
    parser.add_argument("--runtime-source", default=None, help="自定义内置 Python 运行时目录或 .tar.gz 路径")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR), help="输出 .fpk 的目录（默认 dist/）")
    parser.add_argument("--version", default=None, help="覆盖 manifest 中的版本号（X.Y.Z）")
    parser.add_argument("--keep-stage", action="store_true", help="保留 build/fpk_stage 目录用于调试排查")
    args = parser.parse_args()

    if not FPK_SRC_DIR.is_dir():
        fail(f"未找到 fpk 源码目录: {FPK_SRC_DIR}")

    tools_dir = find_tools_dir(args.tools_dir)
    fnpack_bin = find_fnpack_binary(tools_dir)
    log(f"使用工具目录: {tools_dir}")

    # 1. 同步 GD3 核心与 13 个 Pack
    if not args.skip_sync:
        run_sync_engine()
    else:
        log("跳过引擎同步 (--skip-sync)")

    # 2. 按需构建前端
    if args.build_web and not args.skip_web:
        build_web_frontend()

    # 3. 准备 staging 目录
    stage_dir = DEFAULT_STAGE_DIR
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(FPK_SRC_DIR, stage_dir, ignore=IGNORE_PATTERNS)

    if args.version:
        update_manifest_version(stage_dir / "manifest", args.version)

    # 4. 校验 fpk 骨架规范（含 cmd/* LF 校验与 gatewayPrefix 校验）
    manifest = validate_fpk_skeleton(stage_dir)
    appname = manifest["appname"]
    version = manifest["version"]

    stage_app_dir = stage_dir / "app"
    stage_app_dir.mkdir(parents=True, exist_ok=True)

    # 5. 复制后端 server/
    if SERVER_SRC_DIR.is_dir():
        target_server = stage_app_dir / "server"
        log(f"复制后端服务: {SERVER_SRC_DIR} -> {target_server}")
        shutil.copytree(SERVER_SRC_DIR, target_server, ignore=IGNORE_PATTERNS)
    else:
        log(f"WARNING: 未找到 {SERVER_SRC_DIR}，将仅打包 fpk 骨架（适用于骨架验证）。")

    # 6. 复制前端 web/dist/ -> app/ui/www/
    target_www = stage_app_dir / "ui" / "www"
    if args.skip_web:
        log("跳过前端静态产物 (--skip-web)")
    elif WEB_DIST_DIR.is_dir():
        log(f"复制前端产物: {WEB_DIST_DIR} -> {target_www}")
        shutil.copytree(WEB_DIST_DIR, target_www, ignore=IGNORE_PATTERNS)
    else:
        log(f"WARNING: 未找到前端构建目录 {WEB_DIST_DIR}（可传 --build-web 自动构建或 --skip-web 跳过）。")

    # 7. 复制/解压内置 Python 3.13 运行时 -> app/runtime/
    if args.skip_runtime:
        log("跳过内置 Python 3.13 运行时 (--skip-runtime)")
    else:
        stage_runtime(stage_app_dir, tools_dir, args.runtime_source)

    # 7.5 若存在预编译 Linux x86_64 updater，则打入 app/updater（安装后即 target/updater）并赋 0755
    if PREBUILT_UPDATER_BIN.is_file():
        target_updater = stage_app_dir / "updater"
        shutil.copy2(PREBUILT_UPDATER_BIN, target_updater)
        try:
            os.chmod(target_updater, 0o755)
        except OSError:
            pass
        log(f"打包预编译 updater: {PREBUILT_UPDATER_BIN} -> {target_updater}")

    output_dir = Path(args.output_dir).expanduser().resolve()
    offline_dir = Path(args.offline_runtimes_dir).expanduser().resolve()
    variants = ["online", "offline"] if args.variant == "both" else [args.variant]

    for variant in variants:
        bundled_dir = stage_app_dir / "bundled_runtimes"
        if variant == "online":
            if bundled_dir.exists():
                shutil.rmtree(bundled_dir)
        else:
            stage_offline_runtimes(stage_app_dir, offline_dir)

        final_fpk = run_fnpack(fnpack_bin, stage_dir, output_dir, appname, version, variant)
        verify_fpk_symlinks(final_fpk)

        size_mb = final_fpk.stat().st_size / (1024 * 1024)
        digest = sha256_file(final_fpk)
        log(f"构建成功 [{variant}]: {final_fpk} ({size_mb:.2f} MB)")
        log(f"SHA256 [{variant}]:   {digest}")

    if not args.keep_stage:
        shutil.rmtree(stage_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
