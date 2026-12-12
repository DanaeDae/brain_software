# Event Markers UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 在系统设置中提供仅前端的事件标记表格编辑、新增和批量删除。

**Architecture:** 新建专用业务面板管理窗口内草稿，SettingsDialog 保持该面板挂载。直接复用 AppTable 的事件透传、Element Plus 输入框、复选框、颜色选择器及 AppDialog 删除确认，不修改公共组件。

**Tech Stack:** Vue 3、TypeScript、Element Plus、Playwright。

**Spec:** `docs/superpowers/specs/2026-11-04-event-markers-ui-design.md`

## Global Constraints

- 仅前端，不调用事件后台接口，不修改采集行为和 release.json。
- 复用 AppTable 及现有 Tokens，不修改公共组件，不覆盖其他未提交改动。
- 切换设置分类保留草稿，关闭设置窗口重置。

## Review Focus

- 双击表头、颜色控件、滚动条或数据行不能误新增。
- Esc 取消编辑不得连带关闭系统设置。
- 空白、重复编码、长文本保持可编辑且错误就近显示。
- 删除确认取消后保留草稿与选择，全部删除后仍可新增。
- 窄屏、隐藏后重新显示、键盘操作及颜色浮层可达。

### Task 1: 事件面板与回归验证

**Files:**
- Create: `frontend/src/components/settings/SystemEventsPanel.vue`
- Modify: `frontend/src/components/settings/SettingsDialog.vue`
- Modify: `frontend/tests/settings.spec.ts`
- Create: `frontend/tests/event-markers.spec.ts`
- Modify: `docs/UI/ui-tokens.md`（仅规范说明）

**Interfaces:**
- Consumes: `AppTable` 的 `data`、`row-key`、`row-class-name` 和透传的 `cell-dblclick`、`selection-change` 事件；Element Plus 标准控件。
- Produces: `SystemEventsPanel` 接收 `blocked: boolean`，内部维护草稿，无事件 API；SettingsDialog 传入已有忙碌锁状态。

- [x] 写浏览器用例：打开设置并切至事件标记，断言三条预置事件及新增按钮；验证双击编辑、Enter/失焦确认、Esc 还原和键盘进入编辑。
- [x] 写用例覆盖两个新增入口、空白/重复编码校验、颜色修改、批量删除确认及取消、空表新增、分类切换保留及关闭重置；检查无事件写接口调用。
- [x] 写窄屏和长文本用例，检查表格局部滚动及颜色浮层；保存默认、编辑、颜色、确认删除和窄屏真实截图。
- [x] 运行 `npm run test:e2e --workspace frontend -- event-markers.spec.ts`，确认因面板尚未实现失败。
- [x] 实现业务面板与 SettingsDialog 接入，仅替换事件占位；名称/编码双击或键盘编辑，颜色直接操作，空白区新增，选择删除。默认新增名称“新事件”，编码使用递增唯一的 `EVENT_n`。
- [x] 更新原设置测试的事件占位断言，导联占位保持原样；在 UI 规范补充事件表格交互说明，不改 Tokens 数值。
- [x] 运行 `npm run ui:check`、`npm run build --workspace frontend`、`npm run test:e2e --workspace frontend -- event-markers.spec.ts settings.spec.ts element-plus-standardization.spec.ts ui-design.spec.ts`，要求全部通过。
- [x] 查看真实截图，检查键盘焦点、颜色浮层和窄屏；对变更文件运行 Impeccable detector；审查本次 diff，交付验证结果及未执行的桌面实机验证。

不自动提交或推送；用户工作区已有大量修改，保持原分支原工作区。

## 验证结果

2026-11-04：UI 检查及前端构建通过；使用本机 Chrome 运行事件标记、设置、组件标准化与 UI 规范相关测试，31/31 通过；桌面脚本测试 16/16 通过。独立审查发现的辅助技术按钮激活问题已补充失败测试并修复，最终组合测试全部通过。已查看默认、编辑、颜色浮层、删除确认及窄屏真实截图，截图保存在当前会话的 event-markers 可视化目录。未进行 Electron / Windows 实机验证。

后续调整（2026-11-04）：删除与退出登录等危险操作统一为 Element Plus Danger 配色；事件名称唯一，事件编码唯一且仅接受含大写字母的字母、数字、下划线组合，新增默认值自动避重。补齐 SystemEventsPanel 组件工作台示例。最终全量前端 E2E 145/145、桌面脚本 16/16、UI Token 测试 5/5、UI 检查及前端构建通过；未进行 Electron / Windows 实机验证。
