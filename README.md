<div align="center">

<img src="fpk/ICON_256.PNG" alt="Ghost Downloader for NAS" width="112" height="112" />

# Ghost Downloader for NAS

为 **Docker 全 NAS**（群晖 / 威联通 / Unraid / TrueNAS / 绿联 / 飞牛）与 **飞牛 fnOS** 打造的高速下载器与桌面端多机互联套件

<p>
<a href="https://github.com/SaKuraSamui/Ghost-Downloader-for-NAS/stargazers"><img src="https://m3-markdown-badges.vercel.app/stars/1/2/SaKuraSamui/Ghost-Downloader-for-NAS" alt="GitHub Stars" height="30" /></a>
<a href="https://github.com/SaKuraSamui/Ghost-Downloader-for-NAS/issues"><img src="https://m3-markdown-badges.vercel.app/issues/1/2/SaKuraSamui/Ghost-Downloader-for-NAS" alt="GitHub Issues" height="30" /></a>
<a href="LICENSE"><img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/LicenceGPLv3/licencegplv32.svg" alt="GPLv3 License" height="30" /></a>
<img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/Docker/docker2.svg" alt="Docker" height="30" />
<img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/Python/python2.svg" alt="Python" height="30" />
<img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/React/react2.svg" alt="React" height="30" />
</p>

[下载发布版](https://github.com/SaKuraSamui/Ghost-Downloader-for-NAS/releases) · [反馈问题](https://github.com/SaKuraSamui/Ghost-Downloader-for-NAS/issues) · [上游项目](https://github.com/XiaoYouChR/Ghost-Downloader-3)

<br />

<img src="docs/images/desktop-tasks.png" alt="Ghost Downloader for NAS 多机混排任务列表" width="100%" />

</div>

## 特性

* **Docker 全 NAS + fnOS 原生双形态**：同一套代码同时支持多架构 Docker（`amd64`/`arm64`、`PUID`/`PGID` 降权、可选登录鉴权）与飞牛 fnOS 原生 `.fpk`（在线版 / 离线版），完整继承 [Ghost Downloader 3](https://github.com/XiaoYouChR/Ghost-Downloader-3) 全 13 个协议与站点功能包。
* **MD3 Expressive 双端 WebUI**：Docker 全屏自适应可折叠侧栏 + 登录页 + 内置视频在线播放，移动端专属布局，fnOS 内嵌模式自动跟随系统深浅主题。
* **桌面端零侵入多机互联（`fnos_pack`）**：单台 PC **同时连接多台 NAS**，添加任务窗口一键切换 PC / 各 NAS 并同步视频画质与片段裁切，任务列表实时混排且自带服务器名徽章。
* **全场景组网与安全**：内置 **LAN / Tailscale / EasyTier** 自动发现，支持 `https/wss` 反代、IPv6、子路径、EasyTier `--no-tun` SOCKS5 代理、单端口复用与短时播放令牌。
* **便捷媒体与设置同步**：已完成视频一键在线播放或直连 PotPlayer / VLC / mpv，支持默认同步 PC 画质与线程选项，以及远程一键安装/更新 NAS 运行组件（FFmpeg / yt-dlp / N_m3u8DL-RE / Kelpie）。

## 界面预览

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/images/docker-webui.png" alt="Docker 全屏 MD3 WebUI" />
      <br /><sub><b>Docker 全屏 WebUI · 可折叠侧栏与视频在线播放</b></sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/images/desktop-draft.png" alt="多机添加任务与裁切预览" />
      <br /><sub><b>添加任务 · PC / 多 NAS 一键切换与片段裁切</b></sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/images/desktop-settings.png" alt="多机管理与 Tailscale / EasyTier 自动发现" />
      <br /><sub><b>多服务器管理 · LAN / Tailscale / EasyTier 自动发现</b></sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/images/fnos-webui.png" alt="飞牛 fnOS 桌面与移动端 MD3 WebUI" />
      <br /><sub><b>飞牛 fnOS 原生 MD3 WebUI（桌面端 & 移动端）</b></sub>
    </td>
  </tr>
</table>

## 下载与部署

### 1. Docker 部署（全 NAS 推荐）

支持 **在线拉取** 与 **离线镜像包导入** 两种部署方式，适配群晖 / 威联通 / Unraid / TrueNAS / 绿联 / 飞牛等任意 Docker 主机：

#### 方式一：在线拉取（推荐）

下载 [`docker-compose.yml`](docker-compose.yml)，按需修改挂载目录与可选登录凭据（`GD_USERNAME` / `GD_PASSWORD`）后直接启动：

```bash
docker compose up -d
```

或使用单行 `docker run` 快速启动：

```bash
docker run -d --name ghost-downloader --restart unless-stopped \
  -p 8080:8080 -p 14371:14371 -p 6800:6800 \
  -e PUID=1000 -e PGID=1000 -e TZ=Asia/Shanghai \
  -v ./config:/config -v ./downloads:/downloads \
  ghcr.io/sakurasamui/ghost-downloader-nas:latest
```

#### 方式二：离线镜像包导入（适合无法直连 GHCR 的网络环境）

前往 [Releases](https://github.com/SaKuraSamui/Ghost-Downloader-for-NAS/releases) 下载对应架构的离线镜像包（`amd64` / `arm64`）与 `docker-compose.yml`，导入后直接启动即可（镜像标签与 `docker-compose.yml` 完全一致）：

```bash
# x86_64 架构（ARM64 请替换为 linux-arm64.tar.gz）
docker load -i ghost-downloader-nas-4.7.1-linux-amd64.tar.gz
docker compose up -d
```

> 也可在群晖 / 威联通 / 飞牛 / 绿联的 Docker 图形界面中选择「本地导入镜像」直接导入该 `.tar.gz` 文件。

* 默认端口：`8080`（WebUI 管理界面，支持单端口复用 Peer Link）、`14371`（桌面端直连）、`6800`（可选 Aria2 RPC）。
* 核心卷挂载：`./config:/config`（配置、任务记录与运行组件）、`./downloads:/downloads`（下载目录，可在 `GD_DOWNLOAD_ROOTS` 中配置多目录）。

### 2. 飞牛 fnOS 原生安装

前往 [Releases](https://github.com/SaKuraSamui/Ghost-Downloader-for-NAS/releases) 下载对应 `.fpk`，在飞牛「应用中心 -> 手动安装」上传并授权下载目录即可：

| 文件 | 适用场景 | 说明 |
| :--- | :--- | :--- |
| `com.xychr.ghostdownloader-4.7.1-online.fpk` | 飞牛 NAS（在线版） | 轻量安装包，按需在线安装 FFmpeg / yt-dlp / N_m3u8DL-RE / Kelpie |
| `com.xychr.ghostdownloader-4.7.1-offline.fpk` | 飞牛 NAS（离线版） | 内置全套 Linux x86_64 运行组件，无外网环境开箱即用 |

### 3. 桌面端多机互联功能包（`fnos_pack`）

需官方 Ghost Downloader 3（`v4.6.0+`），运行一键命令后重启桌面端生效：

* **Windows (PowerShell)**：
  ```powershell
  irm https://raw.githubusercontent.com/SaKuraSamui/Ghost-Downloader-for-NAS/main/scripts/install_fnos_pack.ps1 | iex
  ```
* **macOS / Linux**：
  ```bash
  curl -fsSL https://raw.githubusercontent.com/SaKuraSamui/Ghost-Downloader-for-NAS/main/scripts/install_fnos_pack.sh | bash
  ```
* **快速上手**：重启后点击左侧栏「NAS 设置」-> 添加服务器并扫描局域网 / Tailscale / EasyTier（或粘贴 `https://...` 反代地址）-> 一键配对或填入 Token 即可同时管理多台 NAS。

## 源码构建

```bash
python scripts/sync_engine.py
cd web && bun install && bun run build && cd ..
python scripts/build_fpk.py --variant both
python scripts/build_desktop_pack.py
pytest -v
```

## 开源协议与致谢

基于 [GNU GPL v3.0](LICENSE) 开源。核心下载引擎与功能包架构来自上游 [XiaoYouChR/Ghost-Downloader-3](https://github.com/XiaoYouChR/Ghost-Downloader-3)。
