# 导联设置显式保存 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 让导联设置只在用户点击面板内的“保存”按钮后写入数据库。

**Architecture:** `MontageSettingsPanel` 继续维护已保存基线和可编辑草稿，移除当前自动保存调度。面板内部渲染设置页通用操作区，直接调用自身的 `save()`，父级仅通过 `dirty` 和现有 `flush()` 接口参与关闭流程。

**Tech Stack:** Vue 3 `<script setup>`, TypeScript, Element Plus, Playwright。

**Spec:** `docs/superpowers/specs/2026-11-19-montage-explicit-save-design.md`

## Global Constraints

- 不修改后端接口、数据结构或其他设置页行为。
- 不回退工作树中与本需求无关的既有改动。
- 复用现有 Element Plus 设置页 footer、`dirty/canSave/save` 状态和消息提示。
- UI 使用现有 Element Plus 组件和 `docs/UI/ui-tokens.md` 中的 token。

## Review Focus

- 有效草稿编辑后未点击保存时，数据库请求计数保持不变。由 Task 2 的“编辑不写库”测试覆盖。
- 点击保存时发送一次正确的 PUT，并在成功后按钮回到禁用状态。由 Task 2 的显式保存测试覆盖。
- 保存失败时草稿保留、错误可见，点击重试后可成功写入。由 Task 2 的失败重试测试覆盖。
- 无效草稿名称或自定义参考为空时保存按钮保持禁用。由 Task 2 的按钮状态断言覆盖。
- 从脏草稿切换方案或关闭设置时仍显示放弃提示，且不会隐式写库。由 Task 2 的切换和关闭断言覆盖。

### Task 1: 移除导联自动保存并在面板内恢复显式保存区

**Files:**
- Modify: `frontend/src/components/busi/settings/parts/MontageSettingsPanel.vue`

**Interfaces:**
- Consumes: existing `saveMontageScheme`, `dirty`, `canSave`, `saving`, `saveError`, and `emit('dirty')` state.
- Produces: a visible button with accessible name `保存`, which invokes the panel-local `save()` and exposes `flush()` as a no-op-compatible method for `SettingsDialog`.

- [ ] **Step 1: Remove automatic persistence**

  Delete the `useSettingsAutoSave` import and instance, remove the deep watcher that schedules saves, and make `selectScheme` evaluate the dirty state directly before showing the existing switch dialog. Keep draft mutation and `dirty` emission unchanged.

- [ ] **Step 2: Add the panel-local save action**

  Render a `<footer class="dialog-actions">` after the montage mapping with an Element Plus button named `保存`. Bind `disabled` to `!canSave`, `loading` to `saving`, and invoke `save` on click. Keep the existing save error and retry button visible above the form.

- [ ] **Step 3: Preserve the parent close contract**

  Expose `save` and a `flush` function from the panel. `flush` must resolve without calling the API so `SettingsDialog.requestAction()` cannot persist a draft while closing.

- [ ] **Step 4: Run the focused type/build checks**

  Run: `npm --prefix frontend run typecheck`

  Expected: PASS with no TypeScript errors.

### Task 2: Prove explicit-save behavior in the montage end-to-end test

**Files:**
- Modify: `frontend/tests/montage-settings.spec.ts`

**Interfaces:**
- Consumes: the user-visible `保存` button inside the montage panel and existing `/api/settings/montages/:id` PUT endpoint.
- Produces: regression coverage for no implicit PUT, explicit save, retry, validation, and discard flows.

- [ ] **Step 1: Add a request counter around draft edits**

  In the persistence test, register a route or response listener before editing and assert that changing name, channel count, reference mode, custom reference, and electrode bindings does not produce a montage PUT.

- [ ] **Step 2: Assert explicit save**

  Click `panel.getByRole('button', { name: '保存', exact: true })`, await the PUT response, assert success, assert the success message, and assert the saved object returned by `GET /api/settings/montages`.

- [ ] **Step 3: Assert failure and retry**

  Fulfill the PUT with 503, edit a valid draft, click `保存`, assert the error alert and unchanged draft, remove the route, click `重试`, and assert successful persistence.

- [ ] **Step 4: Assert invalid drafts and discard behavior**

  Assert the save button is disabled for an empty name and empty custom reference. Create a dirty draft, switch to another scheme or close the settings dialog, assert the existing discard dialog, choose “继续编辑”, and assert no PUT was sent.

- [ ] **Step 5: Run the focused browser test**

  Run: `npm --prefix frontend exec playwright test tests/montage-settings.spec.ts --project=chromium`

  Expected: PASS for both montage tests.

## Verification

- Run `npm --prefix frontend run typecheck`.
- Run `npm --prefix frontend exec playwright test tests/montage-settings.spec.ts --project=chromium`.
- Inspect `git diff` and confirm only the design/plan docs, montage panel, and montage test changed for this request.

