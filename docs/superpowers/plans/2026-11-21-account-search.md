# 管理后台账号搜索 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 在管理后台账号列表中复用采集页的搜索布局，按账号名本地过滤并保持分页、空态与现有账号操作稳定。

**Architecture:** 继续由 `AccountManagementView.vue` 读取完整账号列表，在页面内维护搜索关键字和过滤后的账号计算值。视图只把过滤后的数据及数量传给现有 `AppTable`，不扩展后端接口或公共组件。

**Tech Stack:** Vue 3 `<script setup>`、TypeScript、Element Plus `ElInput`、现有 `AppTable` 与 Playwright。

**Spec:** `docs/superpowers/specs/2026-11-21-account-search-design.md`

## Global Constraints

- 搜索按账号名做不区分大小写的包含匹配。
- 搜索输入变化时页码回到第 1 页，分页总数使用过滤后的账号数量。
- 无搜索结果显示“暂无搜索结果”，无账号时保留“暂无医师账号”。
- 不新增后端接口、查询参数、公共组件或 UI Token。
- 账号创建、启停、重置密码、管理员改密和鉴权行为保持不变。

## Review Focus

- 搜索关键字包含大小写差异时仍应匹配账号名。测试归入账号管理浏览器测试。
- 当前页码大于 1 时开始新搜索应回到第 1 页。测试归入账号管理浏览器测试。
- 搜索无结果与账号列表为空必须显示不同空态。测试归入账号管理浏览器测试。
- 清空关键字后应恢复完整列表和原分页总数。测试归入账号管理浏览器测试。
- 搜索输入不能阻断已有账号操作。保留现有账号管理测试并运行回归。

### Task 1: Add account filtering state and toolbar layout

**Files:**
- Modify: `frontend/src/views/AccountManagementView.vue`
- Test: `frontend/tests/account-management.spec.ts`

**Interfaces:**
- Consumes: existing `accounts`, `page`, `pageSize`, `AppTable` and patient search CSS tokens.
- Produces: `accountKeyword`, `filteredAccounts`, `visibleAccounts`, and search-aware empty-state rendering local to the view.

- [x] **Step 1: Add the failing browser test**

  Extend `frontend/tests/account-management.spec.ts` with a test that stubs more than one page of accounts, navigates to page 2, searches with different casing, asserts page 1 and only matching rows, clears the input to restore the first page, then searches for a missing name and asserts `暂无搜索结果`.

- [x] **Step 2: Run the focused test to verify it fails**

  Run `npm run test:e2e --workspace frontend -- tests/account-management.spec.ts -g "账号搜索"`.

  Expected: FAIL because the account page has no search textbox and still renders all accounts.

- [x] **Step 3: Implement the minimal filtering behavior**

  In `AccountManagementView.vue`, derive a trimmed, lowercased keyword from the input and match it against lowercased account names with `includes`. Derive the visible page and total from the filtered list. Reset `page` to 1 on input model updates. Place the existing search input style at the left of the toolbar, with the label and placeholder `搜索账号`. Keep the create button on the right and allow the toolbar to wrap. Use the normalized keyword to choose the empty-state copy.

- [x] **Step 4: Run the focused test to verify it passes**

  Run `npm run test:e2e --workspace frontend -- tests/account-management.spec.ts -g "账号搜索"`.

  Expected: PASS with the matching rows, page reset, restored list, and search empty state assertions satisfied.

- [x] **Step 5: Run the relevant account management regression suite**

  Run `npm run test:e2e --workspace frontend -- tests/account-management.spec.ts`.

  Expected: all account management tests pass without changes to existing account operations.

  Observed: the new search test passed. Ten existing failures also reproduced on the unmodified checkout. The tray-exit test failed during the full run and passed both focused reruns.

### Task 2: Validate UI tokens and frontend build

**Files:**
- No additional source files.

**Interfaces:**
- Consumes: the modified account management view and existing token/generated CSS files.
- Produces: verified UI token consistency and a successful frontend typecheck/build.

- [x] **Step 1: Run UI token validation**

  Run `npm run ui:check`.

  Expected: exit code 0 with no token drift.

- [x] **Step 2: Run the frontend build**

  Run `npm run build --workspace frontend`.

  Expected: `vue-tsc` and Vite build exit 0.

- [x] **Step 3: Review the diff**

  Run `git diff --check` and `git diff -- frontend/src/views/AccountManagementView.vue frontend/tests/account-management.spec.ts docs/superpowers/specs/2026-11-21-account-search-design.md docs/superpowers/plans/2026-11-21-account-search.md`.

  Expected: no whitespace errors and only the planned search behavior, test, design, and plan changes.
