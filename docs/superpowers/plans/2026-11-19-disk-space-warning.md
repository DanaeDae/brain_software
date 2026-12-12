# 磁盘可用容量告警 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在已登录的应用窗口中监测数据盘可用容量，并对低于 20% 的状态显示可手动关闭的红色顶部告警。

**Architecture:** 根组件按登录态启动一次立即检测和 5 分钟定时检测，调用现有 `readDiskInformation()`。告警句柄和“当前低容量状态已由用户关闭”的内存状态由根组件管理，容量恢复后重置。

**Tech Stack:** Vue 3、TypeScript、Element Plus Message、Playwright。

**Spec:** `docs/superpowers/specs/2026-11-19-disk-space-warning-design.md`

## Global Constraints

- 可用比例为 `available_bytes / total_bytes < 0.2`，恰好 20% 不告警。
- 告警文案固定为“可用磁盘空间已低于20%，请及时清理”。
- 告警 `duration: 0`、`showClose: true`，用户关闭前持续显示。
- 复用现有 Element Plus 组件、Message 封装和 UI Token，不新增依赖或 Token。
- 只在已登录状态检测，沿用 Electron/后端已有鉴权。

## Review Focus

- Electron 读取失败时后端回退失败，页面不显示误导性告警。由根组件检测逻辑回归覆盖。
- 恰好 20% 可用容量不触发告警。由端到端回归覆盖。
- 低容量持续时用户手动关闭后不被定时器重新弹出。由端到端回归覆盖。
- 登录、登出和组件卸载时定时器和消息句柄被清理。由根组件生命周期检查与构建验证覆盖。
- 重复检测不叠加多条相同 Message。由端到端回归覆盖。

### Task 1: Message 关闭回调

**Files:**
- Modify: `frontend/src/utils/message.ts`

**Interfaces:**
- Produces: `MessageOptions.onClose?: () => void`，透传给 Element Plus `ElMessage`。

- [ ] **Step 1: Implement the optional `onClose` option**

扩展 `MessageOptions` 并将回调传给 `ElMessage`，保持现有默认时长、分组和样式。

- [ ] **Step 2: Run the focused type check**

Run: `npm run build --workspace frontend`
Expected: TypeScript 检查和 Vite 构建通过。

### Task 2: 应用根层磁盘告警

**Files:**
- Modify: `frontend/src/app/App.vue`

**Interfaces:**
- Consumes: `readDiskInformation(): Promise<DiskInformation>`。
- Produces: 登录态驱动的低容量告警，检测间隔 `5 * 60 * 1000` 毫秒。

- [ ] **Step 1: Add the failing browser regression**

在 `frontend/tests/element-plus-standardization.spec.ts` 增加测试，模拟 19% 可用容量，登录后断言固定文案、红色 Message、关闭按钮和 `duration: 0` 的持续行为。另覆盖 20% 不显示和关闭后短时间内不重复显示。

- [ ] **Step 2: Run the focused test and verify it fails**

Run: `npm run test:e2e --workspace frontend -- element-plus-standardization.spec.ts -g "磁盘空间"`
Expected: FAIL，因为当前根组件没有磁盘容量告警。

- [ ] **Step 3: Implement the monitor in `App.vue`**

监听 `currentUser` 与后端就绪状态。登录后执行立即检查并启动单一 `setInterval`。比例低于 0.2 且没有已关闭标记时创建 `showMessage('error', 文案, { duration: 0, showClose: true, onClose })`。容量恢复时清空关闭标记。登出、登录页和卸载时清理定时器并关闭当前消息句柄。

- [ ] **Step 4: Run the focused test and verify it passes**

Run: `npm run test:e2e --workspace frontend -- element-plus-standardization.spec.ts -g "磁盘空间"`
Expected: PASS。

### Task 3: 回归验证

**Files:**
- Test: `frontend/tests/element-plus-standardization.spec.ts`

- [ ] **Step 1: Run the relevant frontend suite**

Run: `npm run test:e2e --workspace frontend -- element-plus-standardization.spec.ts`
Expected: 全部通过。

- [ ] **Step 2: Run the frontend build and UI token check**

Run: `npm run ui:check && npm run build --workspace frontend`
Expected: UI Token 检查、TypeScript 检查和 Vite 构建均以 0 退出。
