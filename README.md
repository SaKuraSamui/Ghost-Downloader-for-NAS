<div align="center">

<img src="fpk/ICON_256.PNG" alt="Ghost Downloader for fnOS" width="112" height="112" />

# Ghost Downloader for fnOS

飞牛 fnOS 原生高速下载器与 Ghost Downloader 3 桌面端互联套件

<p>
<a href="https://github.com/SaKuraSamui/Ghost-Downloader-for-fnOS/stargazers"><img src="https://m3-markdown-badges.vercel.app/stars/1/2/SaKuraSamui/Ghost-Downloader-for-fnOS" alt="GitHub Stars" height="30" /></a>
<a href="https://github.com/SaKuraSamui/Ghost-Downloader-for-fnOS/issues"><img src="https://m3-markdown-badges.vercel.app/issues/1/2/SaKuraSamui/Ghost-Downloader-for-fnOS" alt="GitHub Issues" height="30" /></a>
<a href="LICENSE"><img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/LicenceGPLv3/licencegplv32.svg" alt="GPLv3 License" height="30" /></a>
<img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/Debian/debian2.svg" alt="Debian / fnOS" height="30" />
<img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/Python/python2.svg" alt="Python" height="30" />
<img src="https://ziadoua.github.io/m3-Markdown-Badges/badges/React/react2.svg" alt="React" height="30" />
</p>

[下载发布版](https://github.com/SaKuraSamui/Ghost-Downloader-for-fnOS/releases) · [反馈问题](https://github.com/SaKuraSamui/Ghost-Downloader-for-fnOS/issues) · [上游项目](https://github.com/XiaoYouChR/Ghost-Downloader-3)

<br />

<img src="docs/images/desktop-tasks.png" alt="Ghost Downloader for fnOS 任务列表" width="100%" />

</div>

## 特性

* **原生 fnOS 应用**：基于 [Ghost Downloader 3](https://github.com/XiaoYouChR/Ghost-Downloader-3) 核心引擎，接入飞牛统一网关与共享目录授权，开箱即用。
* **全协议支持**：支持 HTTP、BitTorrent/磁力、FTP、M3U8/DASH、eD2k，以及 Bilibili、YouTube、GitHub、HuggingFace 等 13 个功能包与 Aria2 RPC。
* **Material Design 3 WebUI**：自适应桌面端与移动端，支持画质/音轨/弹幕/字幕/片段裁切、共享目录浏览、在线播放与 PotPlayer 一键串流。
* **桌面端零侵入互联（`fnos_pack`）**：添加任务窗口一键切换 PC / NAS，任务列表实时混排同步，侧边栏原生「NAS 设置」支持局域网发现、一键配对、PC 设置自动同步与远程组件管理。

## 界面预览

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/images/desktop-draft.png" alt="添加任务 PC / NAS 一键切换" />
      <br /><sub><b>添加任务 · PC / NAS 一键切换与视频解析</b></sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/images/desktop-settings.png" alt="原生 NAS 设置与一键配对" />
      <br /><sub><b>原生「NAS 设置」· 局域网发现与一键配对</b></sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/images/desktop-runtimes.png" alt="PC 设置同步与远程运行组件管理" />
      <br /><sub><b>PC 设置自动同步与远程运行组件管理</b></sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/images/fnos-webui.png" alt="飞牛 fnOS 原生 MD3 WebUI" />
      <br /><sub><b>飞牛 fnOS 原生 MD3 WebUI（桌面端 & 移动端）</b></sub>
    </td>
  </tr>
</table>

## 下载与安装

前往 [Releases](https://github.com/SaKuraSamui/Ghost-Downloader-for-fnOS/releases) 下载对应产物：

| 文件 | 适用场景 | 说明 |
| :--- | :--- | :--- |
| `com.xychr.ghostdownloader-4.7.1-online.fpk` | 飞牛 NAS（在线版） | 轻量安装包，按需在线安装 FFmpeg / yt-dlp / N_m3u8DL-RE / Kelpie |
| `com.xychr.ghostdownloader-4.7.1-offline.fpk` | 飞牛 NAS（离线版） | 内置全套 Linux x86_64 运行组件，无外网环境开箱即用 |
| `fnos_pack.zip` | PC 桌面端（可选） | 官方 Ghost Downloader 3 零侵入互联功能包 |

1. **安装 NAS 端**：在飞牛「应用中心 -> 手动安装」上传在线版或离线版 `.fpk`，按向导授权下载目录即可使用。
2. **一键安装桌面端功能包**（需官方 Ghost Downloader 3，安装后重启生效）：
   * **Windows (PowerShell)**：
     ```powershell
     irm https://raw.githubusercontent.com/SaKuraSamui/Ghost-Downloader-for-fnOS/main/scripts/install_fnos_pack.ps1 | iex
     ```
   * **macOS / Linux**：
     ```bash
     curl -fsSL https://raw.githubusercontent.com/SaKuraSamui/Ghost-Downloader-for-fnOS/main/scripts/install_fnos_pack.sh | bash
     ```
   * 便携版或手动安装：解压 `fnos_pack.zip` 至 `<数据目录>/features/fnos_pack/`（Windows 便携版为 `<安装目录>\GhostDownloader\features\fnos_pack\`）。
3. **配对连接**：打开侧边栏「NAS 设置」-> 扫描局域网 -> 一键发起配对（或在飞牛 WebUI 设置页复制 Token 填入，默认互联端口 `14371`）。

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
