<div align="center">

<img src="docs/images/readme-icon.png" alt="Ghost Downloader for NAS" width="112" height="112" />

# Ghost Downloader for NAS

适用于 **Docker NAS**（群晖 / 威联通 / Unraid / TrueNAS / 绿联 / 飞牛）与 **飞牛 fnOS** 的下载器及桌面端互联功能包

<p>
<a href="https://github.com/SaKuraSamui/Ghost-Downloader-for-NAS/stargazers"><img src="https://m3-markdown-badges.vercel.app/stars/1/2/SaKuraSamui/Ghost-Downloader-for-NAS" alt="GitHub Stars" height="30" /></a>
<a href="https://github.com/SaKuraSamui/Ghost-Downloader-for-NAS/issues"><img src="https://m3-markdown-badges.vercel.app/issues/1/2/SaKuraSamui/Ghost-Downloader-for-NAS" alt="GitHub Issues" height="30" /></a>
<a href="LICENSE"><img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/LicenceGPLv3/licencegplv32.svg" alt="GPLv3 License" height="30" /></a>
<img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/Docker/docker2.svg" alt="Docker" height="30" />
<img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/Python/python2.svg" alt="Python" height="30" />
<img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/React/react2.svg" alt="React" height="30" />
</p>

[下载发布版](https://github.com/SaKuraSamui/Ghost-Downloader-for-NAS/releases) | [功能包市场](https://github.com/XiaoYouChR/Ghost-Downloader-Market) | [反馈问题](https://github.com/SaKuraSamui/Ghost-Downloader-for-NAS/issues) | [上游项目](https://github.com/XiaoYouChR/Ghost-Downloader-3)

<br />

<img src="docs/images/desktop-tasks.png" alt="Ghost Downloader for NAS 多机任务列表" width="100%" />

</div>

## 功能

* **Docker 与 fnOS 双版本**：支持多架构 Docker（`amd64` / `arm64`，`PUID` / `PGID` 权限映射，可选登录密码）和飞牛 fnOS 原生 `.fpk`（在线版 / 离线版），复用 [Ghost Downloader 3](https://github.com/XiaoYouChR/Ghost-Downloader-3) 的 13 个协议与站点功能包。
* **桌面与移动端 WebUI**：采用 Material Design 3 界面，Docker 版提供居中悬浮窗口、可折叠侧栏、登录页与视频在线播放，fnOS 内嵌模式自动跟随系统深浅色。
* **桌面端多机互联（`fnos_pack`）**：一台电脑可同时连接多台 NAS，在新建任务窗口直接切换本机或不同 NAS，同步选择视频画质和裁剪片段，任务列表按服务器徽章区分。
* **局域网与异地连接**：支持局域网、Tailscale、EasyTier 自动发现，兼容 HTTPS/WSS 反向代理、IPv6、子路径、EasyTier `--no-tun` SOCKS5 代理、单端口复用与短时播放令牌。
* **视频播放与设置同步**：已下载视频可在网页端直接播放，或在桌面端调用 PotPlayer / VLC / mpv 播放；支持同步本机下载和画质选项，也可远程安装或更新 NAS 外部运行时（FFmpeg / yt-dlp / N_m3u8DL-RE / Kelpie）。

## 界面预览

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/images/docker-webui.png" alt="Docker 网页端界面" />
      <br /><sub><b>Docker 网页端界面与视频在线播放</b></sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/images/desktop-draft.png" alt="桌面端新建任务与片段裁剪" />
      <br /><sub><b>桌面端新建任务，切换多台 NAS 与裁剪片段</b></sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/images/desktop-settings.png" alt="多服务器管理与自动发现" />
      <br /><sub><b>多服务器管理，支持局域网、Tailscale 与 EasyTier 发现</b></sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/images/fnos-webui.png" alt="飞牛 fnOS 桌面与移动端界面" />
      <br /><sub><b>飞牛 fnOS 桌面端与移动端界面</b></sub>
    </td>
  </tr>
</table>

## 下载与部署

### 1. Docker 部署（通用 NAS 推荐）

提供 **在线拉取** 与 **离线镜像导入** 两种安装方式，适用于群晖、威联通、Unraid、TrueNAS、绿联、飞牛等 Docker 主机：

#### 方式一：在线拉取（推荐）

下载 [`docker-compose.yml`](docker-compose.yml)，按需修改目录挂载与可选登录凭据（`GD_USERNAME` / `GD_PASSWORD`）后启动：

```bash
docker compose up -d
```

也可以使用单行 `docker run` 启动：

```bash
docker run -d --name ghost-downloader --restart unless-stopped \
  -p 8080:8080 -p 14371:14371 -p 6800:6800 \
  -e PUID=1000 -e PGID=1000 -e TZ=Asia/Shanghai \
  -v ./config:/config -v ./downloads:/downloads \
  ghcr.io/sakurasamui/ghost-downloader-nas:latest
```

#### 方式二：离线镜像导入（适合无法直连 GHCR 的网络环境）

前往 [Releases](https://github.com/SaKuraSamui/Ghost-Downloader-for-NAS/releases) 下载对应架构的离线镜像包（`amd64` / `arm64`）和 `docker-compose.yml`，导入后直接启动（镜像标签与 `docker-compose.yml` 一致）：

```bash
# x86_64 架构（ARM64 请替换为 linux-arm64.tar.gz）
docker load -i ghost-downloader-nas-4.7.1.1-linux-amd64.tar.gz
docker compose up -d
```

> 也可以在群晖、威联通、飞牛、绿联的 Docker 管理界面中选择本地导入镜像，直接导入该 `.tar.gz` 文件。

* 默认端口：`8080`（WebUI 界面，支持单端口复用桌面端连接）、`14371`（桌面端直连）、`6800`（可选 Aria2 RPC）。
* 卷挂载：`./config:/config`（配置、任务记录与外部运行时）、`./downloads:/downloads`（下载目录，可在 `GD_DOWNLOAD_ROOTS` 中配置多个目录）。

### 2. 飞牛 fnOS 原生安装

前往 [Releases](https://github.com/SaKuraSamui/Ghost-Downloader-for-NAS/releases) 下载对应 `.fpk`，在飞牛应用中心手动安装并授权下载目录：

| 文件 | 适用场景 | 说明 |
| :--- | :--- | :--- |
| `com.xychr.ghostdownloader-4.7.1-online.fpk` | 飞牛 NAS（在线版） | 体积更小，按需在线安装 FFmpeg / yt-dlp / N_m3u8DL-RE / Kelpie |
| `com.xychr.ghostdownloader-4.7.1-offline.fpk` | 飞牛 NAS（离线版） | 内置全套 Linux x86_64 外部运行时，无外网可直接用 |

### 3. 桌面端互联功能包（`fnos_pack`）

需要官方 Ghost Downloader 3（`v4.6.0+`），已并入官方社区功能包市场 [Ghost Downloader Market](https://github.com/XiaoYouChR/Ghost-Downloader-Market)：

#### 方式一：插件市场一键安装与自动更新（推荐）

在 Ghost Downloader 桌面端左侧导航栏打开 **功能包**，搜索 **飞牛 NAS 互联**（`fnos_pack`）点击安装即可；后续版本更新由插件市场统一自动同步，无需额外更新工具。

#### 方式二：手动命令行安装（旧版本或离线环境）

* **Windows (PowerShell)**：
  ```powershell
  irm https://raw.githubusercontent.com/SaKuraSamui/Ghost-Downloader-for-NAS/main/scripts/install_fnos_pack.ps1 | iex
  ```
* **macOS / Linux**：
  ```bash
  curl -fsSL https://raw.githubusercontent.com/SaKuraSamui/Ghost-Downloader-for-NAS/main/scripts/install_fnos_pack.sh | bash
  ```

* **使用方式**：安装并重启后打开左侧栏 "NAS 设置"，添加服务器并扫描局域网 / Tailscale / EasyTier（或直接填写 `https://...` 反代地址），一键配对或填入配对令牌即可管理多台 NAS。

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
