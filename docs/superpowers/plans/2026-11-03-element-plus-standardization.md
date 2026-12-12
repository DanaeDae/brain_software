# Element Plus 全页面标准化实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox syntax for tracking.

**Goal:** 在保留当前行为与视觉的前提下，完成全部页面和公共组件的 Element Plus 标准化。

**Architecture:** 保留 Vue 页面、状态层与已有 AppDialog/AppTable/AppDateInput。原地替换通用控件，通过现有主题映射适配 Element Plus 2.14.7，不升级依赖或引入新公共组件。

**Tech Stack:** Vue 3、Element Plus 2.14.7、TypeScript、Playwright。

**Spec:** `docs/superpowers/specs/2026-11-03-element-plus-standardization-design.md`。用户已于本轮明确“继续”，授权执行该方案，采用当前聊天内原地执行。

## Global Constraints

- 保留当前蓝色 Token、业务逻辑、接口、受控选择、严格日期校验与专用脑电图形。
- 保留当前分支及全部既有未提交工作，不重置、不自动提交、不推送。
- 无新公共组件、无依赖升级；数值使用现有 Token。
- 无效日期阻止筛选/分页；ElTabs 保持草稿和面板挂载；历史步骤不标完成。
- ErrorDialog 唯一 alertdialog、关闭规则和焦点；Popover 键盘、外部关闭与重试保持。

## Review Focus

- 多层弹窗 Escape 与焦点返回，普通 ErrorDialog 首次即打开的语义适配。
- 连续切换工作台组件时的异步确认、加载竞态与源码冲突。
- 忙碌时的分类切换、窗口关闭及表单提交锁定。
- 360px 下的导航、步骤、日期/选择弹层、长路径和长文本。
- 日期原始文本无效但 model 保留旧值时不得请求历史记录。

### Task 1: 回归与公共基础

**Files:** `frontend/tests/element-plus-standardization.spec.ts`、`frontend/src/app/elementPlus.ts`、`components/AppTable.vue`、`components/ErrorDialog.vue`、`components/ServiceConnection*.vue`、`components/AccountMenu.vue`、`components/WorkstationHeader.vue`、`layouts/*.vue`、`assets/element-theme.css`。

**Interfaces:** 保留原 props/events；Element Plus 统一注册新增标准控件；ErrorDialog/Popover 仍由原父组件控制。

- [x] 先补菜单/标签语义、无效日期、浮层/错误焦点回归并确认旧实现失败。
- [x] 替换公共基础与窗口按钮，保持事件与焦点行为。
- [x] 运行共享控件与窗口相关浏览器测试，修复真实行为退化。

### Task 2: 工作站与数据管理

**Files:** `views/WorkstationView.vue`、`views/DataManagementView.vue`、`components/examinations/*.vue`、`components/patients/*.vue`、`assets/workstation.css` 及其现有测试。

**Interfaces:** 依赖 Task 1 的统一注册与现有 App 组件；原 store/API/事件签名不变。

- [x] 使用 Task 1 的失败菜单/步骤/日期回归与既有设备、患者、导出测试约束迁移。
- [x] 原地迁移导航、步骤、筛选、选择、设备表格、单选、进度、表单字段及详情/反馈。
- [x] 更新标准角色和真实选择操作的测试定位器，保留数据、请求和权限断言。
- [x] 运行工作站、患者、设备、数据与导出测试。

### Task 3: 设置、账号、登录与组件工作台

**Files:** `components/settings/*`、`views/LoginView.vue`、`ChangePasswordView.vue`、`AccountManagementView.vue`、`AcquisitionWindowView.vue`、`component-lab/*`、`app/App.vue` 和对应测试。

**Interfaces:** 设置保持原 active/draft/close；工作台源码 API 不变；原表单领域校验不变。

- [x] 先用标签方向键、草稿保存和工作台确认行为回归约束实现。
- [x] 标准化设置标签、表单项、结构化详情、消息与基础控件。
- [x] 工作台确认改异步并保护选择/保存竞态，修正已观察到的动态目录基线问题。
- [x] 运行设置/系统控制、登录/账号、工作台及采集/子窗口测试。

### Task 4: 整体验证与文档闭环

**Files:** 相关视觉契约测试、`docs/UI/ui-tokens.md`、迁移设计与 `docs/superpowers/element-plus-migration.md`。

**Interfaces:** 无新增产品 API；交付真实截图和验证结果。

- [x] `npm run ui:check`、`npm run build`、`npm run test:desktop` 和全量前端 E2E。
- [x] 使用本机 Chrome 环境变量，保留完整测试日志；检查实际宽窄页面和弹层截图。
- [x] 扫描残余原生通用控件与一次 Impeccable detector，处理确认的本轮问题。
- [x] 独立整体代码审查，修复重要问题并做针对性回归。
- [x] 更新实际完成项、验证与未执行实机项。
