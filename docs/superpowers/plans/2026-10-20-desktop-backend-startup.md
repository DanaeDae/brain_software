# Desktop Backend Startup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 登录页拉起打包后端，自动处理端口占用，验证服务身份后启用登录。

**Architecture:** 桌面后端持有单实例锁和实际监听 socket，通过原子状态文件发布实例及端口。
本地登录页通过 DragonDesk Utils 启动和发现服务，健康校验通过后导航到后端托管的同一登录页面。
业务接口使用同源 Cookie；浏览器开发模式保持现有代理。

**Tech Stack:** Python 3.12、FastAPI、Uvicorn、SQLite/Alembic、Vue 3、TypeScript、DragonDesk 109 CefClient、PyInstaller、pytest、Playwright。

**Spec:** `docs/superpowers/specs/2026-10-20-desktop-backend-startup-design.md`

## Global Constraints

- 仅绑定 127.0.0.1；优先 8000，仅地址占用时回退到操作系统分配端口。
- 默认数据库 `%ProgramData%\Aible\DigitalEEG\data\app.sqlite3`，EEG_DATA_DIR 优先。
- 启动总超时 30 秒；回调成功不等于服务就绪；禁止通过杀占用进程恢复。
- 原生接口统一在 frontend/src/platform；无需独立启动页。
- 不扩大业务 API 的 Origin 信任范围，不关闭浏览器同源安全策略。
- 正文和重试入口至少 14px，间距复用 Token；同步 UI 规范、样式及视觉契约。
- 不自动提交已有工作区改动；部署前备份被替换配置，业务数据库保持原位。

## Review Focus

- 中文/空格安装目录与从其他工作目录启动：资源、EXE 路径正确解析（任务 1、4）。
- 端口检查后被其他进程抢占：持有真实 socket，绝不连接错误服务（任务 1、2）。
- 状态文件残留或被部分写入：校验身份、协议和实例，失败可重试（任务 1、3）。
- 刷新、双窗口同时启动：只启动一个数据库服务，不产生任务风暴（任务 1、3）。
- 动态端口下 Cookie、Origin、下载地址和路由守卫：业务仍然同源（任务 2、4）。

## Files and Interfaces

- `backend/src/eeg_backend/runtime/desktop.py`：锁、socket 绑定、状态发布、桌面启动编排。
- `backend/src/eeg_backend/runtime/desktop_state.py`：协议模型及原子写入。
- `backend/src/eeg_backend/cli.py`：新增 `desktop-serve --runtime-file PATH --frontend-dir PATH --port 8000`。
- `backend/src/eeg_backend/main.py`：可选桌面启动上下文、健康身份和静态页面托管。
- `frontend/src/platform/backend.js`、`backend.d.ts`：无 Vue 依赖的连接状态机与桥接封装。
- `frontend/src/platform/useBackendConnection.ts`：Vue 状态订阅和生命周期适配。
- `frontend/src/views/LoginView.vue`、`frontend/src/app/router.ts`：登录门控、本地入口会话跳过。
- `scripts/deploy-desktop.mjs`：前端和后端部署、配置合并和备份。
- `backend/packaging/README.md`、根 README、UI 规范：运行及交付说明。

协议 v1 状态字段：`product="aible-digital-eeg"`、`protocol=1`、`instance_id`、`pid`、
`port`（未绑定时 null）、`status`（starting/ready/failed）、`error`（可空脱敏文字）。
健康接口保留 status 字段；桌面模式另返回 product/protocol/instance_id。
普通 serve 模式保持原有健康响应，避免开发测试协议被无意改变。

桌面配置节 `[EEG_BACKEND]`：`executable`、`runtime_file`、`frontend_dir`、
`startup_timeout_ms=30000`。路径均由部署脚本生成绝对路径；配置来自 APP/iShell.ini。
允许 shell_execute 的路径只能来自此配置，不从 URL、运行状态或用户输入读取命令。

前端接口 `createBackendConnection(options)` 返回 `connect(): Promise<void>`、
`retry(): Promise<void>`、`subscribe(listener)`、`getState()`、`dispose()`。
状态为 waitingBridge/starting/connecting/ready/failed，另含 message 和可选 baseUrl。
选项注入桥接、fetch、时钟和导航以便测试；默认实例由 Vue 适配共享。

### Task 1: 桌面进程与端口协商

**Files:** Create desktop.py、desktop_state.py；Modify cli.py；Test backend/tests/test_desktop_runtime.py。

- [x] 写失败测试 `test_bind_falls_back_only_on_address_in_use`：占用 8000 后返回其他本机端口；权限错误直接失败。
- [x] 写失败测试 `test_bound_socket_is_retained_until_server_takes_over`：启动前其他进程不能占用已分配端口。
- [x] 写失败测试 `test_second_process_cannot_own_same_data_directory`：两个独立进程竞争锁，仅一个成为 owner；owner 结束后可重新获取。
- [x] 写失败测试 `test_state_is_atomic_and_owned_by_instance`、`test_failure_state_redacts_sensitive_details`：读取不到半写 JSON，旧实例不清除新状态，不泄露密码/堆栈。
- [x] 运行 `uv run --project backend pytest backend/tests/test_desktop_runtime.py -q`，确认因新功能缺失失败。
- [x] 实现 `DesktopState`、`acquire_instance_lock(data_dir: Path)`、`bind_loopback(preferred_port: int) -> socket.socket`、`write_state(path: Path, state: DesktopState) -> None`、`run_desktop(settings: Settings, runtime_file: Path, frontend_dir: Path, preferred_port: int) -> None`。
- [x] 使用 Windows 文件锁或互斥实现进程间排他；保留锁对象直到退出。锁键由规范化数据目录决定；失败不改用其他数据库。
- [x] run_desktop 将真实 socket 交给 Uvicorn，在 lifespan 初始化和迁移成功后写 ready，异常写 failed，finally 关闭 socket 并释放锁。
- [x] 为 cli.py 增加 desktop-serve 子命令，校验绝对路径和端口，不改变 serve 的现有参数。
- [x] 重跑任务测试及 backend/tests/test_cli.py，要求全部通过。

### Task 2: 身份健康检查与同源业务页面

**Files:** Modify main.py；Create backend/tests/test_desktop_api.py。

- [x] 写失败测试 `test_desktop_health_identifies_instance`：身份与状态文件一致；数据库异常返回 503。
- [x] 写失败测试 `test_only_health_accepts_local_bootstrap_probe`：无凭据健康 GET 可探测；null Origin 登录仍拒绝，任意 Origin 登录仍拒绝。
- [x] 写失败测试 `test_bound_origin_allows_login`：绑定的新端口 Origin 可登录，其他端口不因通配而被接受。
- [x] 写失败测试 `test_static_frontend_resolves_without_cwd_dependency`：带中文空格的目录可加载入口与 assets；未知 /api 路径保持 404，目录穿越不得读取外部文件。
- [x] 运行 `uv run --project backend pytest backend/tests/test_desktop_api.py -q`，确认预期失败。
- [x] 扩展 `create_app(settings=None, *, desktop_context=None, frontend_dir=None)`；上下文包含身份和实际端口，仅桌面模式增加实际自身 Origin。
- [x] 静态托管放在 API 路由之后；保留 API 的响应语义与认证限制，不将 API 错误回退成 HTML。
- [x] 为健康接口设置必要 CORS 响应，不对认证业务开放 null Origin；探测不携带 Cookie。
- [x] 重跑 desktop API 与现有 auth/settings 测试，要求通过。

### Task 3: 前端连接状态机与原生启动适配

**Files:** Create platform/backend.js、backend.d.ts、scripts/backend-startup.test.mjs；Modify package.json。

- [x] 按现有 scripts/windows.test.mjs 模式编写失败测试：正常复用时 shell_execute 调用 0 次，启动时传配置内绝对路径和显示模式 0。
- [x] 测试桥接迟到、缺失、错误回调、无回调超时、base64/JSON 损坏、陈旧实例、非本机主机和非法端口被拒绝。
- [x] 测试 connect 并发共用一个 Promise；重试先重新检查状态；dispose 后不再导航或发布。
- [x] 测试健康身份、协议或 instance_id 不匹配时不能 ready，不能导航；30 秒超时变为 failed。
- [x] 运行 `node --test scripts/backend-startup.test.mjs`，确认缺失接口导致失败。
- [x] 实现约定 createBackendConnection 接口；原生调用每次清理 callback 和 timer，健康请求使用独立短超时。
- [x] 本地 file 模式进入桌面启动；普通 HTTP 模式仅检查同源健康接口，不调用 shell_execute。
- [x] 校验成功后仅导航到 `http://127.0.0.1:<port>/#/login`，不带用户名、密码、会话或任意返回 URL。
- [x] 增加 npm 测试入口并重跑状态机测试及现有窗口桥接测试，全部通过。

### Task 4: 登录门控与桌面部署

**Files:** Create useBackendConnection.ts、scripts/deploy-desktop.mjs、frontend/tests/backend-startup.spec.ts；Modify LoginView.vue、router.ts、相关样式、frontend/tests/login.spec.ts、frontend/tests/ui-design.spec.ts、UI 规范、platform/README.md。

- [x] 编写浏览器失败测试：服务连接前按钮及 Enter 均不能发送登录请求；HTTP 就绪后可登录。
- [x] 编写失败测试：连接失败显示原因和重试，重试后恢复；服务失联后重新禁用；窄视口与长错误信息不遮挡重试入口。
- [x] 本地入口通过独立浏览器上下文/桥接夹具测试，避免路由守卫先请求会话造成启动阻塞；HTTP 页面保留会话恢复。
- [x] 先运行新增 Playwright 用例确认失败，再实现 Vue 订阅与门控。连接检查生命周期由共享平台适配管理，组件不直接调原生。
- [x] 同步 UI 规范正文和视觉契约，使用已有字号与间距 Token，不手改生成区。
- [x] 部署脚本合并 iShell.ini，保留编码和无关配置，备份旧配置；将 main url_page 指向本地 frontend/index.html#/login。
- [x] 部署脚本只复制前端产物及已验证后端目录，不复制数据库；支持明确 target 参数并检查路径范围。
- [x] 新增部署脚本测试：中文/空格路径、原有配置保留、重复部署和失败不破坏旧配置。
- [x] 运行 `npm run ui:check`、`npm run build`、`npm run test:e2e` 和新增 Node 测试，全部通过才交付；如有既有失败，先定位并记录边界。

### Task 5: 打包、真实客户端验证与交付

**Files:** Modify backend/packaging/eeg-backend.spec（按需）、backend/packaging/README.md、README.md；部署至用户指定 DragonDesk 目录。

- [x] 运行 `uv run --project backend pytest backend/tests -q` 和后端 ruff，检查所有相关行为。
- [x] PyInstaller 重新构建，先在临时目录用临时数据库启动 desktop-serve，PATH 中不依赖 Python；验证身份、登录、页面资源及端口回退。
- [x] 使用临时进程占用首选端口，检查运行状态记录其他实际端口，并验证同源登录。
- [x] 用两个 EXE 实例验证同一数据目录只有一个服务；用陈旧状态模拟崩溃恢复。
- [x] 实测 DragonDesk 的 file_read/base64、key_read、shell_execute 回调与本地入口。若 SDK 行为不符，先修正规范再改实现。
- [x] 停止要替换的旧实例，备份目标目录配置，部署 frontend 与 backend；不迁移或重置现有数据库。
- [x] 验证真实客户端首次连接、刷新、端口冲突、重试、登录和退出登录；检查业务 Cookie 与动态端口。
- [x] 用 verification-before-completion 技能核对证据并报告产物路径、启动方式、通过的测试及未能验证项。

## Plan Self-Review

已逐项覆盖设计：启动/地址发现对应任务 1–4，状态和异常对应任务 1、3、4，
真实 EXE 和交付对应任务 5。协议字段、CLI 参数、配置节与前端接口在本计划内统一定义。
已将五项 Review Focus 分配到具体测试；实施前先验证 SDK 路径和回调约定。
实施与部署已完成；验证结果见同目录 2026-10-20-desktop-backend-startup-verification.md。
