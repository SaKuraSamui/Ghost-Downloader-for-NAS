# Ghost Downloader fnOS Bridge 协议契约

本文档定义 fnOS 版 Ghost Downloader 后端（`server/`）与前端（`web/`）之间的通信协议，严格保持与 `Ghost-Downloader-Android`（`Bridge.kt` / `BridgeFlows.kt` / `bridge.py`）的 **4+1 语义同构**：`query`、`invoke`、`observe`（State Push）、`observeEvent`（Event Push）。

---

## 1. 基础约定与网关适配

- **相对路径原则**：前端请求必须使用相对路径（`./api/...`、`./bridge`），以自动兼容 fnOS 统一网关前缀（如 `/app/com-xychr-ghostdownloader`）以及本地开发直连（`/`）。
- **网关前缀剥离**：后端通过环境变量 `GATEWAY_PREFIX` 或 `--gateway-prefix` 自动剥离路径前缀，业务路由始终以 `/api/...` 与 `/bridge` 匹配。
- **鉴权头（统一网关模式）**：
  - 生产环境通过 Unix Socket（`${TRIM_APPDEST}/app.sock`）接入 fnOS 统一网关，请求携带可信头 `X-Trim-Userid`、`X-Trim-Isadmin`。
  - 未携带 `X-Trim-Userid` 的请求在生产模式下返回 `401 Unauthorized`（`GET /api/health` 除外）。
  - 本地开发模式（`--dev-auth`）跳过鉴权头校验。
- **统一响应信封（HTTP JSON）**：
  - 成功（HTTP `200`）：
    ```json
    { "ok": true, "data": ... }
    ```
  - 失败（HTTP `400` / `401` / `403` / `404` / `500`）：
    ```json
    {
      "ok": false,
      "error": {
        "code": "ERROR_CODE",
        "message": "人类可读或 i18n 模板消息",
        "params": {}
      }
    }
    ```
  - 说明：所有原 `bridge.py` 返回 JSON 字符串的方法（如 `tasks()`、`settings()`），后端在写入信封 `data` 或 WS 帧时均已反序列化为标准 JSON 对象/数组，前端无需二次 `JSON.parse`。

---

## 2. HTTP Bridge RPC（`query` / `invoke`）

### `POST /api/bridge/{name}`

调用 `Bridge` 上暴露的同步或异步方法。

- **Request Body**（可选，缺省或空对象视为无参）：
  ```json
  { "args": [arg1, arg2, ...] }
  ```
- **Response（200）**：
  ```json
  { "ok": true, "data": <返回值，invoke 类方法为 null> }
  ```
- **常见错误码**：
  - `METHOD_NOT_FOUND`（404）：方法不存在或不允许外部调用（私有方法 `_xxx` 禁止调用）。
  - `INVALID_ARGS`（400）：参数个数或格式不合法。
  - `BRIDGE_ERROR`（500）：Engine 执行异常（若为 `TaskError`，`message` 与 `params` 透传 `error.toDict()`）。

---

## 3. WebSocket 实时通道（`observe` / `observeEvent` + 可选 RPC）

### `GET /bridge`（WebSocket Upgrade）

前端通过 `new WebSocket(resolveWsUrl('./bridge'))` 连接。

#### 3.1 服务端 -> 客户端帧

1. **State Push（`observe(key)`，幂等覆盖，`replay=1`）**
   连接建立后，服务端立即将当前缓存的全部 State key 逐条推送给新客户端，确保断线重连后全量状态自愈：
   ```json
   { "type": "state", "key": "tasks", "data": [ ... ] }
   ```

2. **Event Push（`observeEvent(key)`，一次性事件，不重放）**
   仅广播给当前在线客户端：
   ```json
   { "type": "event", "key": "notice", "data": { "kind": "taskCompleted", "taskId": "...", "name": "..." } }
   ```

3. **WS RPC 响应（对应客户端 `req` 帧）**
   ```json
   { "type": "res", "id": "req-1", "ok": true, "data": ... }
   ```
   失败时：
   ```json
   { "type": "res", "id": "req-1", "ok": false, "error": { "code": "...", "message": "...", "params": {} } }
   ```

4. **心跳响应**
   ```json
   { "type": "pong", "ts": 1735000000000 }
   ```

#### 3.2 客户端 -> 服务端帧

1. **心跳（推荐每 25s 发送，防止 fnOS 统一网关空闲断连）**
   ```json
   { "type": "ping", "ts": 1735000000000 }
   ```

2. **可选：通过 WS 调用 Bridge RPC**
   ```json
   { "type": "req", "id": "req-1", "name": "pause", "args": ["task_id_123"] }
   ```

3. **可选：请求重放指定 State key**
   ```json
   { "type": "sub", "keys": ["tasks", "settings"] }
   ```

---

## 4. State Push (`observe`) 与 Event Push (`observeEvent`) 键清单

### 4.1 静态 State Keys
| Key | 数据类型 | 说明 |
|---|---|---|
| `tasks` | `TaskItem[]` | 全量任务列表（含 `id`, `packId`, `name`, `url`, `status`, `fileSize`, `progress`, `speed`, `received`, `queueOrder`, `fileCount`, `selectedFileCount`, `canPause`, `canSeed`, `isSeeding`, `canEdit`, `categoryId`, `outputPath`, `outputFolder`, `hasOutputFile`, `isOutputFolder`, `isFileMissing`, `createdAt`, `completedAt`, `error`, `checksums`, `checksumProgress` 及 Pack 扩展字段） |
| `taskProgress` | `Record<taskId, TaskItem>` | 活跃任务（RUNNING / seeding / checksum）实时进度字典，后端节流合并推送 |
| `draftState` | `{ items: DraftItem[], outputFolder: string, subworkerCount: number }` | 任务草稿状态 |
| `settings` | `Record<string, any>` | 全量 Engine 与 Pack 配置项（含 `pack_{ConfigClass}_{attr}`） |
| `categoryState` | `{ isEnabled: boolean, defaultFolder: string, categories: Category[] }` | 分类规则与默认目录 |
| `runtimes` | `RuntimeItem[]` | 外部二进制运行时状态（ffmpeg / yt-dlp / kelpie 等） |
| `nameConflict` | `NameConflict \| null` | 当前待决重名冲突（多客户端共享，任一端处理后推送 `null` 关闭弹窗） |
| `browserExtension` | `{ status, error, token, installType, extensionVersion, chromeWebstore, edgeAddons, firefoxAddons }` | 浏览器扩展监听与连接状态 |
| `aria2Rpc` | `{ status: "off"\|"starting"\|"listening"\|"failed", port: number, error: ErrorDict\|null }` | Aria2 RPC 监听状态 |
| `pairRequest` | `PairRequest \| null` | 待决浏览器配对请求（任一端批准/拒绝后推送 `null`） |
| `keepAlive` | `{ reason: ""\|"downloading"\|"seeding"\|"serving", count?: number, progress?: number, speed?: number }` | 全局活跃摘要（可用于顶栏/状态栏总览） |

### 4.2 动态 Pack State Keys
- 格式：`pack:{packId}:{name}`（例如 `pack:bilibili:accountState`、`pack:bilibili:qrState`）。

### 4.3 Event Keys
| Key | `data` 结构 | 说明 |
|---|---|---|
| `notice` | `{ kind: string, ...fields }` | 一次性通知事件，`kind` 取值：`taskCompleted`、`taskFailed`、`diskSpace`、`overwriteFailed`、`parseFailed`、`draftTaken`、`extensionUpdated`、`restartRequired`、`checksumCompleted`、`checksumFailed` |

---

## 5. Bridge 方法目录（`POST /api/bridge/{name}`）

- **任务列表与控制**：`tasks()`, `taskProgress()`, `taskDetail(taskId)`, `pause(taskId)`, `resume(taskId)`, `pauseAll()`, `resumeAll()`, `startSeeding(taskId)`, `stopSeeding(taskId)`, `stopTask(taskId)`, `delete(taskIdsJson, shouldDeleteFiles)`, `redownload(taskId)`, `moveToFront(taskIdsJson)`
- **任务编辑与冲突**：`setTaskName(taskId, name)`, `applyTaskFileEdits(taskId, payloadJson)`, `taskOptions(taskId)`, `applyTaskEdit(taskId, valuesJson)`, `setTaskCategory(taskIdsJson, categoryId)`, `setNameConflictChoice(taskId, choice, isAppliedToRest)`
- **草稿与解析**：`parse(urlsText)`, `addIncoming(payloadJson)`, `draft()`, `setDraftOutputFolder(folder)`, `setDraft(url, action, *args)`, `probeDraft(url, kind)`, `draftPreview(url)`, `draftOptions(url)`, `applyDraftEdit(url, valuesJson)`, `setDraftSubworkerCount(count)`, `confirmDraft(autoStart=true)`, `clearDraft()`, `refreshDraft(url)`
- **设置与分类**：`settings()`, `setSetting(name, value)`, `settingRanges()`, `categoryState()`, `addCategory(categoryJson)`, `updateCategory(categoryJson)`, `removeCategory(categoryId)`, `reorderCategories(categoryIdsJson)`, `resetCategories()`
- **网络预设**：`clientProfiles()`, `defaultHeaders()`, `setIdentityOrder(index, target)`, `addIdentityPreset(presetJson)`, `updateIdentityPreset(index, presetJson)`, `removeIdentityPreset(index)`, `addHeadersPreset(presetJson)`, `updateHeadersPreset(index, presetJson)`, `removeHeadersPreset(index)`
- **校验与运行时**：`checksumAlgorithms()`, `startChecksum(taskId, algorithm)`, `cancelChecksum(taskId)`, `matchChecksum(taskId, expected)`, `runtimes()`, `refreshRuntimes()`, `installRuntime(runtimeId)`, `cancelRuntimeInstall(runtimeId)`
- **浏览器扩展 & Aria2**：`browserExtension()`, `regenerateBrowserToken()`, `setBrowserPairApproval(requestId, isApproved)`, `installBrowserExtension()`
- **Pack 与生命周期**：`packInfos()`, `packUis()`, `packState(packId, name)`, `requestPack(packId, action, *args)`, `keepAlive()`, `flush()`

> 兼容提示：对于原 Android 签名中接收 JSON 字符串的参数（如 `taskIdsJson`、`payloadJson`、`categoryJson`），后端同时兼容前端直接传数组/对象或 JSON 字符串。

---

## 6. NAS 平台扩展 API

### 6.1 健康检查
- `GET /api/health`
- Response：
  ```json
  {
    "ok": true,
    "data": {
      "status": "ok",
      "version": "4.5.1",
      "engineReady": true,
      "gatewayPrefix": ""
    }
  }
  ```

### 6.2 获取允许访问的根目录
- `GET /api/fs/roots`
- Response：
  ```json
  {
    "ok": true,
    "data": {
      "roots": [
        { "name": "downloads", "path": "/vol1/1000/GhostDownloader/downloads" }
      ],
      "defaultFolder": "/vol1/1000/GhostDownloader/downloads"
    }
  }
  ```

### 6.3 浏览 NAS 目录
- `GET /api/fs/list?path=<encodedPath>&dirsOnly=<true|false>`
  - `path` 为空时返回默认下载目录（或首个允许根目录）。
  - 严格校验 `realpath` 位于允许根目录内，越界返回 `403 FORBIDDEN`。
- Response：
  ```json
  {
    "ok": true,
    "data": {
      "path": "/vol1/1000/GhostDownloader/downloads",
      "parent": null,
      "roots": [{ "name": "downloads", "path": "/vol1/1000/GhostDownloader/downloads" }],
      "entries": [
        {
          "name": "Movies",
          "path": "/vol1/1000/GhostDownloader/downloads/Movies",
          "isDir": true,
          "size": 0,
          "modifiedAt": 1735000000
        }
      ]
    }
  }
  ```

### 6.4 创建目录
- `POST /api/fs/mkdir`
- Request Body：
  ```json
  { "path": "/vol1/1000/GhostDownloader/downloads", "name": "Anime" }
  ```
  （也兼容直接传 `{"path": "/vol1/1000/GhostDownloader/downloads/Anime"}`）
- Response：
  ```json
  { "ok": true, "data": { "path": "/vol1/1000/GhostDownloader/downloads/Anime" } }
  ```

### 6.5 下载已完成文件
- `GET /api/fs/download?path=<encodedFilePath>`
- 仅允许下载位于允许根目录内的常规文件（防符号链接逃逸与路径穿越），支持 HTTP `Range` 断点流式传输与 `Content-Disposition: attachment`。
