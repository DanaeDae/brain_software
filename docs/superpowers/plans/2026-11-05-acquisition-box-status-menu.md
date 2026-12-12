# 首页采集盒状态菜单 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 在首页增加采集盒状态菜单，并直接进入现有采集盒设置分类。

**Architecture:** 在现有状态栏组件内组合 Element Plus 下拉菜单、徽标及 AppIcon，不新增通用组件。通过可选属性和事件逐层传递首页入口与设置打开动作，真实连接未接入时使用空状态数据，不查询档案推断连接。

**Tech Stack:** Vue 3、TypeScript、Element Plus、Playwright。

**Spec:** `docs/superpowers/specs/2026-11-05-acquisition-box-status-menu-design.md`

## Global Constraints

- 本次只完成前端入口、菜单、状态展示规则和设置跳转。
- 真实设备连接及连接历史尚未接入，实际运行时设备列表保持为空。
- 不新增后端接口或本地伪造历史；不新增公共组件或 Token，不引入依赖。
- 仅首页显示入口；原有设置入口及草稿保护不变。
- 在当前 `codex/record-playback` 工作区增量修改，保留所有既有未提交更改；不提交混有他人更改的文件。

## Review Focus

- 从未连接、历史连接和当前连接三类设备不得混淆，生产默认空列表。
- 无设备时仍能打开菜单和采集盒设置，不显示空分隔线。
- 鼠标外部点击、重复点击、键盘打开与 Escape 关闭均保持焦点可达。
- 通过菜单进入采集盒分类后，原设置入口仍默认机构设置，未保存草稿仍受保护。
- 长设备名称和窄视口下菜单与设置入口均可达，其他页面不出现采集盒按钮。

### Task 1: 首页状态菜单与设置直达

**Files:**
- Modify: `frontend/src/components/AppIcon.vue` — 增加统一采集盒线性图标。
- Modify: `frontend/src/components/WorkstationStatus.vue` — 菜单、状态及过滤规则。
- Modify: `frontend/src/components/WorkstationHeader.vue` — 可选入口属性及事件透传。
- Modify: `frontend/src/views/WorkstationView.vue` — 首页启用入口，维护设置初始分类。
- Modify: `frontend/src/components/settings/SettingsDialog.vue` — 可选 `initialTab?: 'acquisition' | 'device'`，默认 `device`。
- Modify: `docs/UI/ui-tokens.md` — 在非生成区记录业务语义，复用既有 Token。
- Create: `frontend/tests/acquisition-box-menu.spec.ts` — 交互、状态和回归测试。

**Interfaces:**
- `WorkstationStatus`：可选 `showAcquisitionBox?: boolean`、`acquisitionDevices?: { id: number; name: string; connected: boolean; previouslyConnected: boolean }[]`（默认空数组）；发出 `acquisitionSettings` 事件。
- `WorkstationHeader`：可选 `showAcquisitionBox?: boolean`，透传 `acquisitionSettings` 事件。其他调用默认不显示入口。
- `SettingsDialog`：可选 `initialTab?: 'acquisition' | 'device'`，只决定初始分类，不重置已打开的草稿。

- [x] 编写浏览器测试：登录首页可见“采集盒”按钮；空菜单无设备条目和绿色点；点击“采集盒设置”选中对应 tab；关闭后由原设置入口打开默认机构分类。
- [x] 编写浏览器测试：重复点击和外部点击关闭、键盘打开及 Escape 关闭；采集盒设置修改后关闭仍触发放弃确认；窄视口操作可达；数据管理页不显示入口。
- [x] 通过测试专用挂载页为现有状态栏传入设备数据，断言当前设备高亮和绿色点、历史设备置灰、从未连接设备过滤，以及长名称换行。测试挂载仅存在于测试夹具，不进入产品运行路径。
- [x] 运行 `npm run test:e2e --workspace frontend -- tests/acquisition-box-menu.spec.ts`，确认因入口尚未实现而失败。
- [x] 在上述文件内实现接口和交互，复用 Element Plus Dropdown、Badge、Tooltip 及项目 Token；不扩展服务详情浮层。
- [x] 运行 `npm run ui:check`、`npm run build --workspace frontend` 及 `npm run test:e2e --workspace frontend -- tests/acquisition-box-menu.spec.ts tests/settings.spec.ts tests/local-settings.spec.ts tests/button-tooltips.spec.ts`，通过后检查实际截图。
- [x] 保存空菜单、连接/历史夹具菜单、设置直达和窄屏截图；复核增量差异，交付验证结果与未执行的实机验证。

## 执行方式建议

建议当前会话直接执行（Native）：只有一个紧密关联的前端任务，无需多个实施代理拆分上下文。用户已确认当前会话直接执行；实现与验证已完成，独立审查未发现可操作缺陷。
