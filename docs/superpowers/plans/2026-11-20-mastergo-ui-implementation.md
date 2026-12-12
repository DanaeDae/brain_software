# MasterGo UI 还原实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 在 `dev-ui` 分支逐步将 MasterGo 界面视觉还原到现有前端系统，同时保留现有功能、接口、路由和状态行为。

**Architecture:** 先建立与 MasterGo 对齐的 Token 兼容层，再改造工作站公共外壳和公共组件，最后按登录、数据采集、数据管理、管理员后台和系统设置逐页还原。每个节点使用 MasterGo MCP 返回的数据作为结构依据，通过截图渲染、对比、修正完成验收。

**Tech Stack:** Vue 3、TypeScript、Element Plus、Vite、现有 CSS Token、Playwright 截图验证。

**Spec:** `docs/superpowers/specs/2026-11-20-login-page-ui-design.md`、`docs/mastergo/readback/2026-11-20/index.json`

## Global Constraints

- 只修改 UI、样式、Token、组件组合和视觉资源引用。
- 不修改认证接口、路由、状态管理、数据校验、设备通信和后端行为。
- 优先复用 Element Plus、现有公共组件和 `AppIcon`。
- Token 修改只编辑 `frontend/design-tokens.json`，随后运行 `npm run ui:sync`。
- 每个页面节点完成后生成目标尺寸截图和本地页面截图，保存到 `tmp/screenshot-to-html/`，提交验收前说明差异。
- 远程推送暂不可用时保留本地提交，不重复修改 Git 历史。

## Review Focus

- 登录错误、服务断开和密码切换仍使用原逻辑。验证归入登录页任务。
- 窄窗口和 1120×720 登录窗口都保持内容可达。验证归入登录页任务。
- 1920×1080 工作站表格不出现横向溢出和不可达操作。验证归入公共外壳与表格任务。
- 空状态、无搜索结果、删除确认和加载状态保持原有语义。验证归入数据采集状态任务。
- 设置页签、自动保存和设备状态不受样式调整影响。验证归入系统设置任务。

### Task 1: MasterGo Token 兼容层

**Files:**
- Modify: `frontend/design-tokens.json`
- Generated: `frontend/src/assets/tokens.css`
- Modify: `frontend/src/assets/element-theme.css`
- Test: `scripts/ui-tokens.test.mjs` and `npm run ui:check`

**Interfaces:**
- Produces brand、neutral、radius、control、spacing 和 shadow Token，供后续公共组件使用。
- 保留现有语义 Token，新增 MasterGo 对齐别名，避免一次性改变现有页面行为。

- [ ] 从已保存的 23 个 MCP 节点中确认重复使用的颜色、字号、间距、圆角和控件高度。
- [ ] 在 `frontend/design-tokens.json` 增加兼容 Token。
- [ ] 运行 `npm run ui:sync` 和 `npm run ui:check`。
- [ ] 生成 Token 对比记录，确认没有改动认证和业务代码。
- [ ] 提交 `feat: add mastergo ui token layer`。

### Task 2: 工作站公共外壳与公共组件

**Files:**
- Modify: `frontend/src/components/busi/workstation/WorkstationHeader.vue`
- Modify: `frontend/src/components/busi/admin/AdminNavigation.vue`
- Modify: `frontend/src/components/common/AppTable.vue`
- Modify: `frontend/src/assets/workstation.css`
- Modify: `frontend/src/assets/element-theme.css`
- Test: 现有 UI Token、前端构建和工作站相关 E2E

**Interfaces:**
- 保持现有路由、菜单事件、账号菜单事件、窗口控制事件和表格事件签名不变。
- 为表格增加视觉档位，不改变默认数据、分页和加载行为。

- [ ] 对齐 MasterGo 的 232px 导航、64px 标题栏、导航项、面包屑和操作按钮视觉。
- [ ] 为 `AppTable` 增加 MasterGo 视觉档位，覆盖 48px 表头、56px 行高、表头背景和分页外观。
- [ ] 运行 1920×1080 截图验证和窄视口验证。
- [ ] 保存公共外壳截图供验收。
- [ ] 提交 `feat: align workstation shell with mastergo`。

### Task 3: 登录页还原

**Files:**
- Modify: `frontend/src/layouts/LoginLayout.vue`
- Modify: `frontend/src/assets/styles.css`
- Modify: `frontend/src/assets/element-theme.css`
- Keep behavior: `frontend/src/views/LoginView.vue`
- Test: 登录相关浏览器测试、前端构建和 1120×720 截图验证

**Interfaces:**
- 保留 `LoginView.vue` 的账号、密码、记住账号、服务连接、错误提示、密码显示和提交逻辑。
- 只调整布局结构中的视觉容器、样式和资源引用。

- [ ] 以 MasterGo 节点 `31:02028` 为依据还原 1120×720 登录画布。
- [ ] 对齐背景图层、标题、56px 输入框、99px 登录按钮、品牌区域和底部信息。
- [ ] 保留窗口拖动、隐藏窗口和窄视口降级。
- [ ] 生成 MasterGo 参考截图与本地页面截图，按结构、间距、颜色、字体和圆角逐轮比较。
- [ ] 运行登录浏览器测试并提交 `feat: align login page with mastergo`。

### Task 4: 数据采集与状态页面

**Files:**
- Modify: `frontend/src/views/WorkstationView.vue`
- Modify: `frontend/src/views/workstation/PatientTable.vue`
- Modify: `frontend/src/components/busi/acquisition/ImpedanceDialog.vue`
- Modify: `frontend/src/components/busi/patients/PatientFormDialog.vue`
- Modify: `frontend/src/assets/workstation.css`
- Test: 数据采集相关 E2E、空状态、无搜索结果、删除确认和窄视口截图

**Interfaces:**
- 保留患者查询、分页、建档、编辑、删除、采集参数校验、阻抗检测和开始采集行为。
- 仅调整页面布局、组件样式、状态视觉和资源引用。

- [ ] 对齐 `0:9975` 数据采集主页面。
- [ ] 依次对齐删除、采集中、空状态、无搜索结果、新建/编辑患者和阻抗检测状态。
- [ ] 每个状态独立保存截图和验收记录。
- [ ] 完成后提交 `feat: align acquisition views with mastergo`。

### Task 5: 数据管理、管理员后台和系统设置

**Files:**
- Modify: `frontend/src/views/DataManagementView.vue`
- Modify: `frontend/src/views/AccountManagementView.vue`
- Modify: `frontend/src/components/busi/settings/SettingsDialog.vue`
- Modify: `frontend/src/components/busi/records/RecordExportDialog.vue`
- Modify: `frontend/src/components/busi/records/RecordPlaybackDialog.vue`
- Modify: `frontend/src/components/busi/settings/settings.css`
- Test: 数据管理、管理员后台、设置页签和全量前端 UI 回归

**Interfaces:**
- 保留数据管理查询、回放、详情、导出、账号权限、设置自动保存和设备状态行为。
- 只改 UI 样式、公共组件组合和状态呈现。

- [ ] 对齐数据管理主页面、回放、详情和导出。
- [ ] 对齐管理员后台导航、账号列表和操作按钮。
- [ ] 对齐账号、系统、事件标记、屏幕校准和导联设置。
- [ ] 运行 `npm run ui:check`、前端构建和相关浏览器测试。
- [ ] 保存各页面最终截图并提交 `feat: align remaining views with mastergo`。

## Verification

每个任务结束时运行与改动范围对应的检查。最终运行：

```bash
npm run ui:check
npm run build
npm run test:e2e --workspace frontend
```

截图验证使用 `screenshot-to-html` 的 rendered-state loop，目标宽度为登录页 1120×720，工作站页面 1920×1080，并补充窄视口检查。
