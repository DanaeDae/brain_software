# Electron 桌面接口与前端封装

本文记录当前项目已实现、正在使用的 Electron 桌面能力，基于 `client/main.cjs`、`client/preload.cjs`、`frontend/src/platform/`。前端通过 HTTPS/WSS 访问 Python 业务接口。Electron 提供窗口、系统信息及后端进程管理。

## 结构与边界

```text
业务组件 → frontend/src/platform 封装 → preload 暴露的受限接口 → IPC → Electron 主进程
业务 API → frontend/src/api 封装 → 本地 Python HTTPS / WSS
```

`BrowserWindow` 当前配置 `contextIsolation: true`、`sandbox: true`、`nodeIntegration: false`。`preload.cjs` 通过 `contextBridge` 暴露 `window.eegSystem` 和兼容桥 `window.CefClient`；主进程通过 `ipcMain.handle` 接收调用并检查来源。业务组件应使用 `platform/` 封装，避免直接调用宿主桥。

Python 在每台设备上启动时生成仅用于 `127.0.0.1` 的自签名证书。Electron 通过启动的子进程标准输出接收证书 SHA-256 指纹、实际端口和实例 ID，并使用当前 Electron 会话校验证书和健康检查。证书随 Python 进程重启而更换，无须向系统导入证书。身份或证书校验失败时，客户端拒绝连接。

官方参考：[Context Isolation](https://www.electronjs.org/docs/latest/tutorial/context-isolation)、[ipcMain](https://www.electronjs.org/docs/latest/api/ipc-main)。这些是 Electron 框架参考，下面的方法和约束是本项目当前实现，不代表 Electron 原生提供同名业务 API。

## 系统信息与磁盘

前端推荐调用 `frontend/src/platform/systemInformation.ts`：

| 封装方法 | 结果 | 限制 / 回退 |
| --- | --- | --- |
| `readSystemInformation(): Promise<SystemInformation>` | `cpu`、`memory_bytes`、`resolution`、`operating_system`、`computer_name`、`networks`、`reason`、`installed_at` | 优先 Electron；不可用、读取失败或字段不完整时请求 `/api/system/controls/information`，可按字段补齐。两边均失败时保留已读到的字段并给出原因 |
| `readDiskInformation(): Promise<DiskInformation>` | `total_bytes`、`used_bytes`、`available_bytes` | 优先 Electron；结果无效或失败时请求 `/api/system/controls/disk` |

`networks` 每项为 `{name, addresses: string[], mac: string|null}`；无法读取的系统字段可以为 `null`。容量为字节，磁盘范围是**当前应用数据目录所在磁盘**，前端不能传入任意路径。Electron 调用超时按 3 秒处理后回退。

底层桥仅用于适配层：

| 暴露的方法 | IPC channel | 主进程实现 |
| --- | --- | --- |
| `window.eegSystem.information()` | `system-information` | Node 系统信息与 Electron `screen`；返回信息对象或调用失败 |
| `window.eegSystem.disk()` | `system-disk` | 对应用数据目录调用磁盘统计；成功返回容量对象，失败返回 `null` |

`installed_at` 为安装器记录的 UTC ISO 时间（精确到秒）。仅已打包的 Windows 客户端从可执行文件同目录的 `installation.json` 读取；浏览器、调试客户端、非 Windows 客户端以及记录缺失或损坏时为 `null`，界面显示「—」。此字段只信任 Electron 来源，不从 Python 回退补齐；其他系统字段回退时仍保留它。安装程序在本次安装末尾写入记录，再次安装/升级更新为本次时间，应用启动不写入；卸载时删除。旧版本没有记录时不推算历史安装时间。界面沿用北京时间 `YYYY-MM-DD HH:mm:ss` 展示。

两个 IPC 都要求发送方为本应用窗口、页面来自当前本地服务，且当前会话已登录并完成首次改密；认证失败时拒绝。实现见 `client/system-information.cjs`、`authorisedSystemSender()`。系统音量和亮度当前由 Python 系统控制接口提供，不属于上述 Electron 桥。

版本信息的“更新时间”与系统信息的“装机时间”共用上述 `installed_at`；复用同一次系统信息读取，不额外请求客户端。`release.json` 的 `released_at` 仅用于正式发布元数据及更新记录日期。

## 窗口适配接口

`frontend/src/platform/windows.js` 导出 `windows` 和 `createWindowControls()`，类型见 `windows.d.ts`。以下异步方法在不可用、忙碌或宿主调用失败时可能拒绝。`getState()` 返回 `{desktop, available, busy, topmost, maximized, minimized, error}`。`desktop` 表示检测到客户端窗口桥，用于控制窗口操作区的显示。`available` 表示窗口接口已连接，可以执行操作。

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

当前仅保留主窗口，已移除测试与实时采集子窗口、注册表和创建接口。关闭主窗口按钮通常隐藏到托盘。通过窗口桥调用 `close()` 时，页面先运行关闭守卫，Electron 再查询 `/api/acquisition/sessions/exit-status`，空闲时进入正常退出流程。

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
- 渲染层 `frontend/src/platform/backend.js` 提供 `createBackendConnection()`，其 `connect()`、`retry()`、`getState()`、`subscribe()`、`dispose()` 用于连接和状态管理。启动时通过 `/api/health` 确认数据库就绪。适配器保留内部连接接口。旧 `file:` 宿主使用同一接口校验启动身份。工作站运行期间依赖 Electron 的后端退出通知和实际业务请求的结果。
- `window.eegSystem.onBackendExited(listener)` 订阅 `backend-process-exited`，返回取消订阅函数。已确认就绪的 Python 子进程意外退出时，主进程只通知当前本地服务的主窗口。回调无参数。连接适配器记录退出状态并丢弃迟到的就绪响应。渲染层立即用红色 AppMessage 显示「本地服务异常，请重新打开工作站」。
- `window.eegSystem.reconnectBackend()` 仅接受当前本地服务主窗口的主框架请求。现有子进程仍运行时返回 `running`，渲染层重新确认就绪。子进程已退出时，主进程复用启动流程并验证服务身份和 TLS 证书，再加载原页面以重新检查会话。成功返回 `restarted`，连接失败返回 `failed`。
- 托盘「退出」由 Electron 主进程直接处理，通过所启动后端子进程的私有管道协调关闭。空闲时直接收尾。有进行中的采集、保存、阻抗、固件、导出或报告任务时，弹窗列出任务并提供「继续等待」和「直接退出」。继续等待会在任务完成后自动退出，等待中也可以从托盘重新选择。直接退出会终止本地服务并记录该操作。本地服务持续无响应时也提供这两个选项。后端进程结束后，主进程关闭工作站。
- Windows 上正常退出时，桌面后端最多等待 5 秒完成网络连接和请求的收尾，之后继续执行应用清理。Electron 提交退出后等待后端进程结束，超过 20 秒会提示「本地服务退出超时」。选择「继续等待」后仍可从托盘重新选择，后端自行退出时会自动关闭工作站。

## 代码位置

- Electron 主进程和预加载：`client/main.cjs`、`client/preload.cjs`。
- 系统信息实现：`client/system-information.cjs`；前端适配：`frontend/src/platform/systemInformation.ts`。
- 窗口和服务连接适配：`frontend/src/platform/windows.js`、`frontend/src/platform/backend.js`。
- 业务 HTTP 接口：同目录 `python-backend.md`。

### 保存诊断包

`window.eegSystem.saveDiagnosticsBundle({ from, to })` 由管理员在桌面系统日志页调用。全部日志页传入第二个参数 `'all'`，使用相同保存流程导出合并 ZIP。起止时间使用带时区的 ISO 8601 格式。客户端验证工作站主窗口和当前管理员会话，使用系统保存窗口选择 ZIP 位置。

返回 `{ status: 'saved', filename, missingSources }`、`{ status: 'cancelled' }` 或 `{ status: 'failed', code }`。失败码为 `session`、`forbidden`、`range`、`busy`、`generate` 或 `save`。成功状态表示文件已落盘，返回值不包含完整本地路径。合并 ZIP 中的行为日志可能缺失时，成功结果另带 `auditIncomplete: true`。

### 历史检查数据另存为

`window.eegSystem.saveRecording({ url, filename })` 经 `save-recording` IPC 保存 EDF、BDF 或 ZIP 检查文件。前端适配层在导出文件就绪后或每次下载已有文件时调用；每次调用均打开原生“另存为”窗口，允许选择目录及文件名，取消时不请求下载、不写文件。

`url` 仅接受当前本地后端同源的 `/api/exports/{job_id}/download` 和 `/api/patients/{patient_id}/records/{正整数 record_id}/download`，可传根相对 URL 或完整同源 URL；不接受查询参数、片段、其他地址或文件路径。`filename` 仅为建议的 EDF/BDF/ZIP 文件基本名，不接受目录或路径。实际保存位置只来自原生保存窗口，界面和返回值不暴露完整本地路径。

返回 `Promise<{ status: 'saved', filename: string } | { status: 'cancelled' } | { status: 'failed', code: string }>`。`saved` 表示完整流已写入并完成原子替换，`filename` 为用户最终选择的基本名。失败码为 `request`（参数无效）、`session`、`forbidden`、`busy`、`missing`、`unavailable`、`download` 或 `save`。客户端一次仅处理一个检查文件保存；失败或取消不自动退回浏览器下载。

主进程只信任当前工作站主窗口的主框架，要求已登录且完成首次改密，允许医生账号。保存窗口打开前、确认后及文件发布前均复核来源、Cookie 和用户身份。下载使用当前会话且拒绝重定向，以同目录独占临时文件接收有界内存流，校验响应及声明长度，通过后原子替换目标；HTTP、流或认证失败均清理临时文件并保留已有目标文件。标准导出沿用后端 2 GiB 上限，已有历史文件不额外套用诊断包大小限制。

原生接口参考：[dialog.showSaveDialog](https://www.electronjs.org/docs/latest/api/dialog#dialogshowsavedialogbrowserwindow-options)。

### 历史检查导出前选择文件

标准导出先打开一次原生“另存为”，确认目标后才创建导出任务。单条检查保存 EDF/BDF；多条检查由后端生成一个包含所选 EDF/BDF 的 ZIP，再保存一个 ZIP。可直接保存到“下载”根目录，文件名和位置以用户确认的原生窗口结果为准。

EDF/BDF/ZIP 打开系统窗口前仅检查建议文件名、来源窗口和本地会话 Cookie。用户确认目标后，主进程复核同一个 Cookie 并通过 `/api/auth/me` 校验用户身份，校验通过才返回保存授权。取消系统窗口直接结束选择。

- `window.eegSystem.chooseRecordingFile(filename)`：经 `choose-recording-file` IPC 接受安全 EDF/BDF/ZIP 建议基本名，打开原生“另存为”，按建议扩展名设置文件筛选并启用覆盖确认。返回 `{ status: 'selected', saveId: string }`、`{ status: 'cancelled' }` 或 `{ status: 'failed', code: string }`。取消时不创建任务、不下载、不写文件。
- `window.eegSystem.saveRecordingToFile({ saveId, url, filename })`：经 `save-recording-to-file` IPC 将生成好的单个文件保存到预选目标，返回与 `saveRecording` 相同的结果。只接受当前后端 `/api/exports/{job_id}/download` 和与选择时格式一致的安全 EDF/BDF/ZIP 基本名；拒绝额外路径字段，不再打开保存窗口。
- `window.eegSystem.releaseRecordingFile(saveId)`：经 `release-recording-file` IPC 释放预选授权，返回 `Promise<void>`。生成失败、取消以及批次结束后均释放；保存接口也在成功或失败后自动释放。

`saveId` 为主进程生成的不透明随机 UUID，绑定确切发送方、Electron Session、登录 Cookie 和用户。路径仅保存在主进程，不由渲染器提供，也不返回界面。每个授权最多保存一次；最多保留 8 个待保存授权，30 分钟后过期。其他窗口/会话不能使用或释放授权。Cookie 变化、窗口/渲染进程丢失、身份变化及主动释放立即使授权失效。单文件预选、保存与兼容接口共用检查保存互斥限制。

主进程复用已有的 2 GiB 有界流、响应类型与长度校验、同目录独占临时文件和原子替换机制。用户已确认的已有文件仅在下载完整、认证及目标复核通过后替换，不自动重命名；失败保留已有字节并清理临时文件。下载前及发布前检查父目录真实路径、文件系统身份和目标状态，拒绝被替换的目录、符号链接和选择后出现/变化的未确认文件。发布前再复核身份，并在同一事件循环中完成最终目标检查与原子替换。生成期间或写入期间身份变化均不能发布旧授权文件。每个预选授权独立持有 AbortController，主动释放、Cookie 变化或窗口/渲染进程丢失会立即终止正在等待响应的下载及正在写入的流，清理临时文件，并释放保存互斥状态；不等待远端流结束。

`saveRecording` 保留兼容用途，仍在调用时另存为。原先的文件夹选择接口已移除，标准导出使用上述文件预选接口。

原生接口参考：[dialog.showSaveDialog](https://www.electronjs.org/docs/latest/api/dialog#dialogshowsavedialogbrowserwindow-options)、[Cookies changed 事件](https://www.electronjs.org/docs/latest/api/cookies#event-changed)、[Windows 文件名约束](https://learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file)。

频谱报告使用同一套预选保存目标与同源下载。PDF 建议文件名通过 `chooseRecordingFile` 进入原生「另存为」。`saveRecordingToFile` 仅接受本机 `/api/spectral-reports/{report_id}/pdf/{artifact_id}/download` 的 PDF 附件，核对 MIME、声明长度和 16 MiB 上限，保存目标仍与窗口及登录会话绑定。取消选择直接返回，不下载。

## 独立打包工具

打包工具预加载在 `window.packager` 上暴露独立接口。项目和输出目录由主进程通过系统目录选择器授权。

- `state()` 返回当前平台、可选项目目录及其版本和版本说明、输出目录。项目包含当前分支及本地可用的分支选项。
- `chooseProject()` 和 `chooseOutput()` 打开本机目录选择器，取消时返回 `null`。
- `chooseBranch(projectDirectory, ref)` 接收已选项目列出的 Git 引用，空字符串选择当前工作区。返回所选源码的版本、版本说明及产品规格。
- `start(projectDirectory, ref, target, options)` 接收本次构建的 `productSpec` 和可选的 `artifactName`。主进程核对分支与选定提交，或重新读取当前工作区的发布清单。分支打包在临时工作树中准备依赖并构建。平台匹配时从源清单同步并校验生成的版本信息，再调用预定义的打包脚本。构建使用发布清单快照，所选规格仅应用于本次快照。平台不匹配时返回对应系统提示。
- `onUpdate(callback)` 接收构建日志 `log`、打包阶段 `stage` 和结束状态 `finished`、`success`、`message`，返回取消监听函数。分支打包先报告 `source`，随后依次报告 `prepare`、`build`、`frontend`、`backend`、`installer`、`verify`。历史项目若不主动报告细分阶段，构建期间只收到 `build`。
- `openOutput()` 在系统文件管理器打开已选输出目录。
