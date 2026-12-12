# System Settings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 完成 5.8.3 设备设置的 UI、机构信息持久化和统一发布信息，其他设置导航仅占位。

**Architecture:** 工作站打开独立 SettingsDialog，复用 AppDialog 和现有紧凑绿色样式；FastAPI 提供鉴权的机构读写与系统信息接口。SQLite 新增单例机构表，发布清单通过构建资源分别进入前后端，操作系统功能不接入。

**Tech Stack:** Vue 3、TypeScript、Element Plus、Vite、FastAPI、SQLAlchemy、Alembic、SQLite、pytest、Playwright。

**Spec:** `docs/superpowers/specs/2026-10-16-system-settings-design.md`

## Global Constraints

- 仅实现 5.8.3；“事件标记”“导联设置”仅显示“暂未开放”。
- 弹窗目标约 800×500px，导航约 150px，保持现有紧凑绿色样式；验证 1280×720 和 1024px 宽窗口。
- 机构两项允许空值，去除首尾空格后最多 128 字符；单例 id=1。
- 系统能力仅 UI：禁用音量、亮度滑块，磁盘显示横线；无系统读写接口、无占位值存储。
- 产品初始 0.1.0、前后端组件初始 0.1.0、desktop.version=null、released_at=null；界面不展示组件版本。
- released_at 是带时区 ISO 8601 发布时间或 null；按北京时间展示，空值“未设置”，禁止用当前时间代替。
- 现有账号、密码、患者、检查与编号进度不重置；测试仅使用临时数据库。
- 无 Git 仓库，不初始化、不提交；所有编辑使用 apply_patch，保留现有品牌和布局改动。

## Review Focus

- 安装包离开源码目录后仍能读取正确清单：资源读取测试使用包资源并切换工作目录。
- 机构读取失败不能让空表单覆盖旧数据：浏览器模拟 GET 失败，保存禁用，重试恢复原值。
- 有草稿时 Esc、关闭按钮与导航切换：导航保留草稿，关闭统一确认，取消不丢输入。
- 保存失败或耗时时不误报成功：事务失败回滚；延迟 PUT 时禁止重复保存和关闭，失败保留草稿。
- 系统信息异常不能使机构保存或原有登录失败：损坏资源返回独立错误，界面独立重试且不显示伪造版本。

---

## 文件职责

- `release.json`：唯一手工维护的版本和发布时间。
- `scripts/release.mjs`：校验清单、校验包元数据、显式同步版本和生成后端资源副本。
- `scripts/release.test.mjs`：使用临时项目验证同步与不一致拒绝。
- `backend/hatch_build.py`：Python 打包时从根清单生成并校验包资源，不依赖手工复制。
- `backend/src/eeg_backend/runtime/release.py`：清单模型和资源读取，读取失败不阻断应用创建。
- `backend/src/eeg_backend/resources/release.json`：生成资源，不作为另一个维护入口。
- `backend/src/eeg_backend/infrastructure/persistence/migrations/versions/0003_institution.py`：单例表迁移、初始空记录。
- `backend/src/eeg_backend/infrastructure/persistence/models.py`：新增 InstitutionProfile ORM。
- `backend/src/eeg_backend/domain/settings.py`：机构输入输出模型。
- `backend/src/eeg_backend/application/settings.py`：读取、事务保存机构信息。
- `backend/src/eeg_backend/api/settings.py`：鉴权路由与服务错误转换。
- `backend/src/eeg_backend/main.py`：注册路由，不扩展原有业务。
- `backend/tests/test_release.py`、`backend/tests/test_settings.py`：后端和迁移验收。
- `frontend/src/types/settings.ts`、`frontend/src/api/settings.ts`：类型和请求封装。
- `frontend/src/components/settings/SettingsDialog.vue`：导航、加载、草稿、保存与关闭确认。
- `frontend/src/components/settings/SystemDevicePanel.vue`：设备页布局、禁用系统控件和版本信息区。
- `frontend/src/components/settings/settings.css`：仅设置弹窗生效的紧凑样式。
- `frontend/src/components/WorkstationHeader.vue`、`frontend/src/views/WorkstationView.vue`：入口事件和弹窗挂载。
- `frontend/src/layouts/LoginLayout.vue`、`frontend/vite.config.ts`：构建注入产品版本，移除登录页硬编码。
- 根与前端 `package.json`、`backend/pyproject.toml`、锁文件：版本校验与构建接线，按需同步元数据。
- `frontend/tests/settings.spec.ts`：设置闭环与布局回归。
- `README.md`：配置、版本同步、发布时间含义和 UI 占位边界。

### Task 1: 统一发布信息与可部署资源

**Interfaces:**
- Produces: `read_release_info() -> ReleaseInfo`，位于 `runtime/release.py`；读取开发根清单或已安装 Python 包资源，校验失败抛 `ReleaseInfoError`。
- Produces: `ReleaseInfo` 字段为 `product_version: str`、`released_at: datetime | None`、`components` 下 frontend/backend/desktop 的 `{version: str | None}`；仅 desktop 允许空版本，产品和前后端不允许。
- Produces: `node scripts/release.mjs check|sync|prepare`；check 只读校验，sync 显式同步元数据与资源，prepare 校验后生成资源。测试可传临时根目录，避免写真实源码。
- Produces: Vite 常量 `__PRODUCT_VERSION__: string`，来自校验后的根清单；不需要未登录调用系统接口。

- [x] **Step 1: 先编写清单与同步失败测试。** `test_release.py` 断言 null 客户端和时间合法、错误版本和无时区日期非法、资源损坏抛明确信息、变更工作目录后可读取包资源；脚本测试断言三个包版本分别对应各自清单字段，不一致时 check 非零退出且不改文件。
- [x] **Step 2: 验证 RED。** 运行 `uv run --project backend pytest backend/tests/test_release.py -v` 和 `node --test scripts/release.test.mjs`，确认因缺少清单功能而失败。
- [x] **Step 3: 实现资源读取和构建入口。** 写入设计中的初始清单；版本采用 SemVer 校验，时区日期必须有效；实现三个脚本模式和 hatch 自定义构建钩子，Vite 使用同源清单注入登录版本。构建钩子校验后端元数据后打包资源，已安装读取不依赖仓库/CWD。
- [x] **Step 4: 验证 GREEN 和产物。** 重跑上述测试及 `npm run build`；用 `uv build --project backend --out-dir <临时目录>` 检查 wheel 含发布资源，并从临时隔离安装位置读取资源。非法资源不导致 FastAPI 创建失败。
- [x] **Step 5: 记录交付。** 更新执行记录，列出生成资源及元数据变更；无 Git 不执行提交。

### Task 2: 机构单例迁移与设置接口

**Interfaces:**
- Consumes: Task 1 `read_release_info() -> ReleaseInfo`。
- Produces: `InstitutionInput(institution_name: str, department_name: str)`，严格字符串、trim 后最大128、禁止额外字段；`InstitutionInfo` 加 `updated_at: int | None`、`updated_by: int | None`。
- Produces: `get_institution(db: Session) -> InstitutionInfo`、`save_institution(db: Session, values: InstitutionInput, user_id: int) -> InstitutionInfo`。
- Produces: GET/PUT `/api/settings/institution` 和 GET `/api/system/info`，全部复用 `api.auth.require_user`；写入复用现有来源保护。

- [x] **Step 1: 编写接口和迁移测试。** 临时库模拟迁移前数据，升级两次后账号哈希、患者、检查和序号不变，机构仅一行且 id=2 被拒；验证未登录401、来源非法403、两个字段保存/重读、空中文空格128边界、129字符/非字符串/额外修改人时间422、修改人来自会话、数据库错误503且前值不变、系统资源损坏仅系统接口503。
- [x] **Step 2: 验证 RED。** 运行 `uv run --project backend pytest backend/tests/test_settings.py -v`，确认新接口或迁移不存在导致失败。
- [x] **Step 3: 实现迁移、模型、服务和路由。** 表字段和约束严格使用设计；两项机构字段与修改元数据一次提交，失败回滚；只转换预期数据库/资源异常，不掩盖编程错误。所有读取均鉴权，不新增系统控制接口。
- [x] **Step 4: 验证 GREEN。** 运行 `npm run test:backend` 与 `npm run lint:backend`，确认原有认证和患者测试也通过。
- [x] **Step 5: 记录交付。** 记录临时库迁移结果；不直接更新真实患者库，不修改账号密码。

### Task 3: 工作站设置弹窗闭环

**Interfaces:**
- Consumes: Task 2 三个接口；Task 1 注入的登录版本。
- Produces: `InstitutionInfo` 与 `ReleaseInfo` 对应 TS 类型；`getInstitution(): Promise<InstitutionInfo>`、`saveInstitution(values: InstitutionInput): Promise<InstitutionInfo>`、`getSystemInfo(): Promise<ReleaseInfo>`，复用现有 request。
- Produces: `SettingsDialog` 发出 `close`；WorkstationHeader 发出 `settings`；工作站单个布尔状态控制挂载。
- Produces: `SystemDevicePanel` 接收机构草稿、加载/错误状态、版本状态；发出双字段更新与各自 retry；不直接调用 API。

- [x] **Step 1: 先写浏览器验收。** 新文件验证设置按钮位于切换账号前、默认设备页、两项占位导航、修改跨导航保留、真实 PUT 后刷新再打开仍存在、保存按钮仅有效更改可用、关闭/Esc 放弃确认可取消、系统信息不显示组件版本、禁用滑块和磁盘横线；记录请求确保无音量/亮度/磁盘调用。
- [x] **Step 2: 验证 RED。** 运行 `npm run test:e2e --workspace frontend -- settings.spec.ts`，确认缺少设置入口导致失败；不并发启动多个固定端口测试套件。
- [x] **Step 3: 实现弹窗与样式。** 复用 AppDialog；ElSlider 在设备组件内按需导入及覆盖；左右布局和底栏固定，内容内部滚动，其他弹窗不变。两种请求独立处理和重试，未挂载忽略迟到响应，草稿只存内存；401 清理会话并回登录。
- [x] **Step 4: 添加异常测试并验证 RED→GREEN。** GET 机构失败禁止保存且重试恢复；版本失败不影响机构保存；PUT 延迟时禁用关闭和重复提交，失败显示内联错误并保留草稿；清除会话后保存返回登录。测试关闭 X、底栏关闭和 Esc 均走统一确认；无变更直接关闭。
- [x] **Step 5: 验证布局与回归。** 分别在1280×720和1024×720截图，确认弹窗不出视口、导航与按钮可达、字号紧凑；运行全部浏览器测试，检查原有登录、表格、日期和患者功能。
- [x] **Step 6: 记录交付。** 保存截图路径和失败重试证据，不宣称验证了 Windows 或 CEF。

### Task 4: 全量验收、文档与独立审查

**Interfaces:** Consumes Tasks 1–3 的构建资源、接口、UI 和测试；不新增产品功能。

- [x] **Step 1: 更新 README。** 记录机构单例存储、5.8.1/5.8.2 占位、系统控件未接入，以及先编辑 release.json 再显式同步/校验的流程；说明正式发布时间不是安装时间。
- [x] **Step 2: 完整验证。** 顺序运行脚本测试、`npm test`、`npm run lint:backend`、发布清单 check 和 wheel 资源验证；保存本次结果，不以旧测试输出代替。
- [x] **Step 3: 独立审查。** 让全新上下文审查已改文件与设计，重点检查鉴权、迁移不丢数据、版本来源、失败保存和样式隔离；可用时使用独立审查工具，不擅自指定用户未要求的模型。
- [x] **Step 4: 修复并重测。** 对有证据的问题补失败测试、修复、重跑相关及全量测试；记录未解决限制。
- [x] **Step 5: 交付。** 提供入口、已实现范围与验证数字；明确 Windows 系统控制/磁盘/CEF 未实现。仅在有必要升级正在运行的本地服务时说明重启需求，不终止其他任务的进程。
