<!-- PROJECT HEADER -->
<div align="center">

<img src="fpk/ICON_256.PNG" alt="Ghost Downloader for fnOS" width="128" height="128" />

# Ghost Downloader for fnOS

### 为飞牛 fnOS 打造的原生高速下载器与桌面端互联套件

<p>
  <a href="https://github.com/SaKuraSamui/Ghost-Downloader-for-fnOS">
    <img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/Github/github2.svg" alt="GitHub" />
  </a>
  <a href="https://www.python.org/">
    <img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/Python/python2.svg" alt="Python" />
  </a>
  <a href="https://react.dev/">
    <img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/React/react2.svg" alt="React" />
  </a>
  <a href="https://www.typescriptlang.org/">
    <img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/TypeScript/typescript2.svg" alt="TypeScript" />
  </a>
  <a href="https://tailwindcss.com/">
    <img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/TailwindCSS/tailwindcss2.svg" alt="Tailwind CSS" />
  </a>
  <a href="https://www.kernel.org/">
    <img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/Linux/linux2.svg" alt="Linux" />
  </a>
  <a href="https://www.qt.io/">
    <img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/Qt/qt2.svg" alt="Qt / PySide6" />
  </a>
  <a href="LICENSE">
    <img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/LicenceGPLv3/licencegplv32.svg" alt="GPLv3 License" />
  </a>
</p>

##### [下载安装](#下载与安装) · [桌面端互联](#桌面端功能包fnos_pack) · [从源码构建](#从源码构建) · [反馈问题](https://github.com/SaKuraSamui/Ghost-Downloader-for-fnOS/issues) · [上游项目](https://github.com/XiaoYouChR/Ghost-Downloader-3)

</div>

---

## 核心特性

* **原生 fnOS `.fpk` 与统一网关集成。** 基于 [Ghost Downloader 3](https://github.com/XiaoYouChR/Ghost-Downloader-3) 纯 Python 核心引擎（完整保留 13 个协议与站点功能包），通过飞牛统一网关 Unix Socket（`app.sock`）接入，以 `run-as: package` 最小权限运行，完整遵循飞牛共享目录授权白名单，无需额外配置反向代理即可随系统登录态直接打开。
* **全协议高速引擎。** 原生支持 `HTTP/HTTPS`、`BitTorrent / 磁力`、`FTP`、`M3U8 / HLS / DASH`、`eD2k` 以及 `Bilibili`、`YouTube`、`GitHub`、`HuggingFace`、`arXiv`、`ZIP 稀疏下载` 等全部上游能力，智能分块、浏览器 TLS 指纹模拟与 `Aria2 JSON-RPC` 兼容开箱即用。
* **原生 Material Design 3 Expressive WebUI。** 采用 React 18 + TypeScript + Tailwind CSS v4 构建，支持桌面端与移动端自适应布局、动态深浅色主题、多文件/分 P 树选择、视频画质/音轨/弹幕/字幕/封面与时间片段裁切、NAS 共享目录浏览与空间展示。
* **已完成视频在线播放与 PotPlayer 一键直连。** 支持在 WebUI 内直接调用 HTML5 播放器按 HTTP Range 流式播放已下载音视频，并提供 PotPlayer 一键串流直连。
* **桌面端 `fnos_pack` 零侵入互联。** 无需修改官方 Ghost Downloader 3 桌面端源码，放入功能包目录重启即可获得完整 PC ↔ NAS 双向互联：
  * **添加任务一键切换 PC / NAS**：在原生添加任务窗口标题栏切换下载目标，切至 NAS 自动调用远端引擎解析画质、音轨、弹幕、字幕、封面与片段裁切，并支持浏览 NAS 共享目录。
  * **任务列表统一管理**：PC 与 NAS 下载任务实时混排，NAS 任务文件名后附带清晰 NAS 图标标识，支持实时进度/速度同步以及暂停、继续、重新下载与删除（含远程删文件）。
  * **PC 设置自动同步与远程组件管理**：在侧边栏原生「NAS 设置」页支持局域网自动扫描发现、Token/一键审批配对、PC 通用与功能包设置自动同步到 NAS（安全排除目录与代理），以及远程一键安装/更新/卸载 NAS 端的 `FFmpeg`、`yt-dlp`、`N_m3u8DL-RE` 与 `Kelpie`。

---

## 下载与安装

前往本仓库的 [Releases 页面](https://github.com/SaKuraSamui/Ghost-Downloader-for-fnOS/releases) 获取以下产物：

| 产物文件名 | 适用场景 | 说明 |
| :--- | :--- | :--- |
| `com.xychr.ghostdownloader-4.7.0-online.fpk` | 飞牛 NAS（**在线版**，推荐常规环境） | 体积精简轻量，安装后按需在 WebUI 或 PC 端「NAS 设置」一键在线安装 FFmpeg / yt-dlp / N_m3u8DL-RE / Kelpie |
| `com.xychr.ghostdownloader-4.7.0-offline.fpk` | 飞牛 NAS（**离线版**，推荐无外网/受限网络） | 内置 `FFmpeg`、`yt-dlp + QuickJS`、`N_m3u8DL-RE` 与 `Kelpie` 全套 Linux x86_64 运行组件，首次启动自动释放，开箱即用 |
| `fnos_pack.zip` | PC 桌面端（Ghost Downloader 3 扩展包） | 零侵入桌面端功能包，提供 PC ↔ NAS 双向互联、远程解析与任务同步 |

### 1. 飞牛 NAS 端安装（`.fpk`）

1. 按网络环境下载 **在线版** 或 **离线版** `.fpk` 安装包。
2. 打开飞牛 fnOS 桌面 -> **应用中心** -> **手动安装**，上传 `.fpk` 并按安装向导完成配置与共享目录授权。
3. 安装完成后点击桌面图标即可通过统一网关打开 WebUI（默认保存至已授权的 `GhostDownloader/downloads` 共享目录）。

### 2. 桌面端功能包（`fnos_pack`）

1. 确保 PC 已安装官方 [Ghost Downloader 3](https://github.com/XiaoYouChR/Ghost-Downloader-3/releases)（`v4.6.0+`）。
2. 下载 `fnos_pack.zip` 并解压到 Ghost Downloader 3 的功能包目录：
   * **Windows 标准版**：`%LOCALAPPDATA%\GhostDownloader\features\fnos_pack\`
   * **Windows 便携版**：`<GhostDownloader 安装目录>\GhostDownloader\features\fnos_pack\`
   * 确保解压后 `fnos_pack` 目录内直接包含 `manifest.toml` 与 `pack.py`。
3. 重启 Ghost Downloader 3：
   * 在左侧边栏「设置」上方点击 **「NAS 设置」**；
   * 点击 **「扫描局域网」** 自动发现飞牛 NAS（或手动填写 NAS 局域网 IP，默认互联端口 `14371`）；
   * 点击 **「一键发起配对」** 并在飞牛 WebUI 弹出的审批提示中点击允许（或直接复制飞牛 WebUI 设置页中的配对 Token 粘贴连接）。

> [!NOTE]
> 飞牛端 Peer Link 互联服务默认监听 `14371` 端口，可在飞牛 WebUI 设置页随时开关、查看已连接的 PC 客户端或重置配对 Token；所有控制与解析请求均强制校验 `Bearer Token` 与 NAS 授权目录白名单。

---

## 从源码构建

### 环境要求

* Python `3.13+`（同步引擎、运行测试与打包脚本）
* Node.js `20+` 或 Bun（构建 `web/` 前端）
* 上游源码目录 `.upstream/Ghost-Downloader-3`（用于 `sync_engine.py` 同步纯 Python 引擎）
* 飞牛打包工具 `.tools/fnpack.exe` 与嵌入式 Linux Python 运行时 `.tools/py313.tar.gz`

### 构建步骤

```bash
# 1. 从上游 Ghost-Downloader-3 同步核心引擎与 13 个功能包
python scripts/sync_engine.py

# 2. 构建原生 MD3 WebUI 前端静态资源
cd web
bun install
bun run build
cd ..

# 3. 构建飞牛 NAS .fpk（支持 online / offline / both）
python scripts/build_fpk.py --variant online
python scripts/build_fpk.py --variant offline   # 需预先准备 build/offline_runtimes/
python scripts/build_fpk.py --variant both

# 4. 构建桌面端互联功能包 dist/fnos_pack.zip
python scripts/build_desktop_pack.py

# 5. 运行全套自动化测试
pytest -v
```

构建完成后，产物统一输出至 `dist/` 目录。

---

## 项目结构

```text
Ghost-Downloader-for-fnOS/
├── fpk/                    # 飞牛 fnOS 原生 .fpk 骨架（manifest / privilege / resource / wizard / cmd / ui）
├── server/                 # aiohttp 后端、Bridge 适配层、FlowHub 状态推流、Peer Link 与 NAS 文件系统 API
├── web/                    # React 18 + TypeScript + Vite + Tailwind CSS v4 原生 MD3 WebUI
├── desktop-pack/           # Ghost Downloader 3 桌面端零侵入功能包源码（fnos_pack）
├── scripts/                # 引擎同步（sync_engine.py）、.fpk 构建（build_fpk.py）与桌面包打包脚本
├── docs/                   # 架构与协议契约文档
└── tests/                  # 后端、Peer Link 与桌面端功能包无头 Qt 自动化测试
```

---

## 许可证

本项目遵循与上游一致的 **GNU General Public License v3.0（GPL v3.0）** 协议开源，详情请参阅 [LICENSE](LICENSE)。

---

## 致谢

* [XiaoYouChR/Ghost-Downloader-3](https://github.com/XiaoYouChR/Ghost-Downloader-3) — 提供强大而优雅的多协议下载核心引擎与功能包架构
* [PyQt-Fluent-Widgets](https://github.com/zhiyiYo/PyQt-Fluent-Widgets) — 为桌面端功能包提供与原生完全一致的 Fluent Design 控件体系
* [FFmpeg](https://ffmpeg.org/)、[yt-dlp](https://github.com/yt-dlp/yt-dlp)、[QuickJS-NG](https://github.com/quickjs-ng/quickjs)、[N_m3u8DL-RE](https://github.com/nilaoda/N_m3u8DL-RE)、[Kelpie](https://github.com/XiaoYouChR/Kelpie) — 驱动音视频合并、流媒体解析与多协议下载的优秀开源项目
* [m3-Markdown-Badges](https://github.com/ziadoua/m3-Markdown-Badges) — Material 3 风格 README 徽章
