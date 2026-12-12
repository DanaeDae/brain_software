# Electron 桌面接口与前端封装

本文记录当前项目已实现、正在使用的 Electron 桌面能力，基于 `client/main.cjs`、`client/preload.cjs`、`frontend/src/platform/`。它们与 Python `/api` 是不同层次：业务数据仍由前端通过 HTTP/WebSocket 访问 Python，Electron 提供窗口、系统信息及后端进程管理。普通浏览器不一定具备下列宿主接口。

## 结构与边界

```text
业务组件 → frontend/src/platform 封装 → preload 暴露的受限接口 → IPC → Electron 主进程
业务 API → frontend/src/api 封装 → 本地 Python HTTP / WebSocket
```

`BrowserWindow` 当前配置 `contextIsolation: true`、`sandbox: true`、`nodeIntegration: false`。`preload.cjs` 通过 `contextBridge` 暴露 `window.eegSystem` 和兼容桥 `window.CefClient`；主进程通过 `ipcMain.handle` 接收调用并检查来源。业务组件应使用 `platform/` 封装，避免直接调用宿主桥。

官方参考：[Context Isolation](https://www.electronjs.org/docs/latest/tutorial/context-isolation)、[ipcMain](https://www.electronjs.org/docs/latest/api/ipc-main)。这些是 Electron 框架参考，下面的方法和约束是本项目当前实现，不代表 Electron 原生提供同名业务 API。

## 系统信息与磁盘

前端推荐调用 `frontend/src/platform/systemInformation.ts`：

| 封装方法 | 结果 | 限制 / 回退 |
| --- | --- | --- |
| `readSystemInformation(): Promise<SystemInformation>` | `cpu`、`memory_bytes`、`resolution`、`operating_system`、`computer_name`、`networks`、`reason` | 优先 Electron；不可用、读取失败或字段不完整时请求 `/api/system/controls/information`，可按字段补齐。两边均失败时保留已读到的字段并给出原因 |
| `readDiskInformation(): Promise<DiskInformation>` | `total_bytes`、`used_bytes`、`available_bytes` | 优先 Electron；结果无效或失败时请求 `/api/system/controls/disk` |

`networks` 每项为 `{name, addresses: string[], mac: string|null}`；无法读取的系统字段可以为 `null`。容量为字节，磁盘范围是**当前应用数据目录所在磁盘**，前端不能传入任意路径。Electron 调用超时按 3 秒处理后回退。

底层桥仅用于适配层：

| 暴露的方法 | IPC channel | 主进程实现 |
| --- | --- | --- |
| `window.eegSystem.information()` | `system-information` | Node 系统信息与 Electron `screen`；返回信息对象或调用失败 |
| `window.eegSystem.disk()` | `system-disk` | 对应用数据目录调用磁盘统计；成功返回容量对象，失败返回 `null` |

两个 IPC 都要求发送方为本应用窗口、页面来自当前本地服务，且当前会话已登录并完成首次改密；认证失败时拒绝。实现见 `client/system-information.cjs`、`authorisedSystemSender()`。系统音量和亮度当前由 Python 系统控制接口提供，不属于上述 Electron 桥。

## 窗口适配接口

`frontend/src/platform/windows.js` 导出 `windows` 和 `createWindowControls()`，类型见 `windows.d.ts`。以下异步方法在不可用、忙碌或宿主调用失败时可能拒绝；`getState()` 返回 `{available,busy,topmost,maximized,minimized,error}`。

| 前端方法 | 用途 |
| --- | --- |
| `connect()` | 连接宿主并绑定窗口事件，返回当前状态 |
| `getState()` / `subscribe(listener)` | 读取状态 / 订阅变化；订阅返回取消函数 |
| `minimize()` | 最小化 |
| `toggleMaximize()` | 最大化或还原 |
| `toggleTopmost()` | 切换窗口置顶 |
| `hide()` | 隐藏当前窗口 |
| `close()` | 经过关闭守卫后退出主程序 |
| `setCloseGuard(asyncGuard)` | 注册异步关闭判断；返回 `false` 时不继续关闭 |
| `setWorkspaceMode(workspace)` | 在登录/工作区之间切换窗口状态；工作区最大化，退出时恢复保存的登录尺寸并居中 |
| `drag(isActive?)` | 拖动前处理最大化还原；Electron 的底层 `drag` 分支不主动执行原生移动，窗口可拖区域由 `-webkit-app-region: drag` 实现 |
| `loadBootstrap(url)` | 遗留宿主本地引导页适配：只接受指向 `index.html#/login` 的 file URL；Electron 当前主进程仅允许本地服务同源 URL，因此不应视为 Electron 已支持任意 file URL 跳转 |
| `dispose()` | 取消等待、清理回调与订阅 |

当前仅保留主窗口，已移除测试与实时采集子窗口、注册表和创建接口。关闭主窗口按钮通常隐藏到托盘；通过受控退出流程关闭时，主进程会检查 `/api/acquisition/sessions/exit-status`，活动采集或状态无法确认时阻止退出。实际关闭路径还受前端注册的关闭守卫影响。

### 底层兼容桥和 IPC

`window.CefClient` 提供 `SetCallback(fn)`、`RemoveCallback(id)`、`Call(id, plugin, method, ...args)`，用于兼容现有窗口适配器；Electron 并未实现完整历史 SDK。桥接调用经 `host-call` IPC，普通结果为 `{code,data}`，主进程发出的 `host-event` 驱动窗口状态更新。页面代码不应依赖具体回调编号或直接调用该桥。

当前主进程 `host-call` 支持范围：

| plugin / method | 当前行为 |
| --- | --- |
| `Utils.key_read` | 只返回内置窗口配置中的 product、topmost、maximize 值；不是任意配置文件读取 |
| `Browser.bind_window` | 绑定窗口事件回调 |
| `Browser.bind_frame`、`Browser.send_msg` | 兼容入口，当前 Electron 实现直接返回，不实现完整消息总线 |
| `Browser.create` | 不再支持，调用返回失败 |
| `Browser.show`、`hide`、`close`、`minimize`、`maximize`、`restore`、`topmost`、`resize`、`grid_view` | 对已登记的对应窗口执行操作；`grid_view` 在当前实现中使窗口居中 |
| `Browser.load_url` | 只允许本地服务同源 URL |
| `Browser.drag` | 空操作；拖拽由 CSS 拖动区域实现 |

未知插件或方法返回失败；窗口不存在返回失败。不要假设 `Utils.file_read`、`Utils.shell_execute` 等旧宿主能力已经由 Electron 实现。

## 后端启动与服务连接

- Electron 主进程 `startBackend()` 启动 Python 后端子进程，传入数据目录、前端资源目录和状态文件，读取启动状态并请求 `/api/health`，校验产品、协议和实例标识；成功后加载本机地址的 `#/login`。启动失败时显示错误；进程退出时处理后端子进程。
- 渲染层 `frontend/src/platform/backend.js` 提供 `createBackendConnection()`，其 `connect()`、`retry()`、`verify()`、`getState()`、`subscribe()`、`dispose()` 用于连接和状态管理。它同时保留旧 `file:` 宿主适配；在 Electron 里页面由已启动的本地服务提供，不能把旧宿主的启动桥当作 Electron 已暴露接口。
- 系统托盘负责打开和触发退出；单实例锁与窗口创建属于 Electron 主进程生命周期行为，不是前端可随意调用的公共接口。

## 代码位置

- Electron 主进程和预加载：`client/main.cjs`、`client/preload.cjs`。
- 系统信息实现：`client/system-information.cjs`；前端适配：`frontend/src/platform/systemInformation.ts`。
- 窗口和服务连接适配：`frontend/src/platform/windows.js`、`frontend/src/platform/backend.js`。
- 业务 HTTP 接口：同目录 `python-backend.md`。
