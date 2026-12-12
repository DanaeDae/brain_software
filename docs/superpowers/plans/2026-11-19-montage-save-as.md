# 导联方案另存为 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (recommended) to implement this plan task-by-task.

**Goal:** 让导联设置默认显示“默认方案”，移除方案名称输入框，并通过“另存为”弹窗创建带名称的导联方案。

**Architecture:** `MontageSettingsPanel` 保留默认草稿、已保存方案和脏状态。默认方案作为不落库的固定选项，另存为时复制当前草稿并生成新的 ID、版本 0，调用现有导联保存接口。名称校验由弹窗负责本地重复校验，后端 409 负责并发冲突。

**Tech Stack:** Vue 3 `<script setup>`, TypeScript, Element Plus, Playwright。

**Spec:** `docs/superpowers/specs/2026-11-19-montage-save-as-design.md`

## Global Constraints

- 不新增后端接口，不改变导联方案数据结构和唯一名称约束。
- 不把“默认方案”写入数据库。
- 复用现有 `AppDialog`、Element Plus 控件和 UI token。
- 不回退工作树中与本需求无关的既有改动。

## Review Focus

- 默认方案始终可选且初始选中，名称输入框不会出现在主表单中。由 Task 1 测试覆盖。
- 仅修改导联关系、通道数或参考方式即可启用“另存为”。由 Task 1 测试覆盖。
- 空名称、全空格名称和已存在名称不能提交，提示保留在弹窗内。由 Task 1 测试覆盖。
- 保存成功后新方案进入列表并回填，保存 409 时草稿和弹窗保留。由 Task 1 测试覆盖。
- 切换脏草稿和关闭设置仍显示放弃确认。由 Task 1 测试覆盖。

### Task 1: 更新导联设置行为测试

**Files:**
- Modify: `frontend/tests/montage-settings.spec.ts`

**Interfaces:**
- Consumes: 导联设置面板的“默认方案”“另存为”按钮、另存为弹窗和现有导联保存接口。
- Produces: 默认方案、移除名称输入、另存为校验、成功保存、重复冲突和放弃流程的回归覆盖。

- [ ] **Step 1: 写失败测试**

  将现有持久化测试改为先断言默认选项选中、主表单没有“方案名称”，修改通道或电极后“另存为”可用。点击后断言弹窗、空名称禁用确认、已有名称显示重复错误，填写新名称后断言发送一次 PUT 并回填列表。

- [ ] **Step 2: 运行测试确认失败**

  Run: `npm --prefix frontend exec playwright test tests/montage-settings.spec.ts --project=chromium`

  Expected: FAIL，因为当前界面仍显示方案名称输入框、选项名称为“新建方案”，按钮名称为“保存”，没有另存为弹窗。

- [ ] **Step 3: 增加 409 冲突和放弃流程断言**

  模拟保存接口返回 409，断言“方案名称已存在，请使用其他名称”可见且弹窗、草稿仍保留。随后用新名称保存成功，并验证关闭脏草稿仍显示放弃确认且未产生隐式请求。

### Task 2: 实现默认方案和另存为弹窗

**Files:**
- Modify: `frontend/src/components/busi/settings/parts/MontageSettingsPanel.vue`

**Interfaces:**
- Consumes: 现有 `getMontageSchemes`、`saveMontageScheme`、`AppDialog` 和 `MontageScheme` 类型。
- Produces: 固定“默认方案”选择项、无方案名称主表单、`另存为`按钮和可校验的名称弹窗。

- [ ] **Step 1: 定义默认方案和选择状态**

  让默认草稿名称固定为空，选择值使用 `default`，加载后保持默认草稿和默认选中项。选中命名方案时复制其内容，选中“默认方案”时恢复内置默认草稿。

- [ ] **Step 2: 移除名称表单项并调整脏状态**

  删除主表单中的方案名称 `ElFormItem`。`canSave` 只依赖已加载、存在改动和非忙碌状态，不再要求草稿名称。

- [ ] **Step 3: 增加另存为弹窗校验和保存**

  点击按钮打开 `AppDialog`，输入名称后执行去首尾空格、必填和已加载方案重复校验。确认时用新 ID 和版本 0 保存当前草稿，409 或其他错误在弹窗内显示，成功后加入列表、应用保存结果并关闭弹窗。

- [ ] **Step 4: 保留关闭和切换契约**

  继续通过 `dirty` 和无副作用 `flush()` 参与设置关闭流程，另存为弹窗忙碌时阻止重复提交和关闭。

### Task 3: 验证

- [ ] **Step 1:** `npm --prefix frontend exec playwright test tests/montage-settings.spec.ts --project=chromium`
- [ ] **Step 2:** `npm --prefix frontend run typecheck`
- [ ] **Step 3:** `npm run ui:check`
- [ ] **Step 4:** `npm --prefix frontend run build`
- [ ] **Step 5:** 检查 `git diff`，确认本需求只修改设计/计划文档、导联面板和导联测试。
