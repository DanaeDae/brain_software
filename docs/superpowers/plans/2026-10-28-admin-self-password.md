# 管理员自行修改密码 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** 管理员在账号列表查看自身并修改密码，成功后重新登录，同时保护活动采集。

**Architecture:** 保留首次改密流程，新增仅针对当前管理员的改密接口；账号列表返回明确角色。前端根据角色选择管理员和医生的不同操作。改密和采集准备需要协调，以便在校验期间不能产生未受保护的采集或使用已失效会话创建采集。

**Tech Stack:** FastAPI、SQLAlchemy、SQLite、Vue、Element Plus、pytest、Playwright。

**Spec:** `docs/superpowers/specs/2026-10-28-admin-self-password-design.md`

## Global Constraints

- 保留已有未提交改动及首次登录改密行为；测试使用隔离数据。
- 医生账号不得获得管理员权限；不允许停用或通过医生接口重置管理员。
- 密码为 8–32 位 ASCII 字母与数字且两者均有，不能与账号相同。
- 用户此前要求暂不部署 `.debug`；本任务不自动部署。

## Review Focus

- 活动采集与改密竞争：测试管理员采集的准备、开始与改密交错，确保改密后旧会话不能启动采集。
- 并发改密与旧密码：测试两个请求竞争时只有持有效会话与当前密码的请求成功。
- 会话撤销：测试同一管理员的其他会话均失效，并使用新密码登录。
- 权限边界：测试匿名、医生、待首次改密管理员及医生接口访问管理员的情况。
- 出错反馈：测试服务器超时结果未知、表单重复提交、密码错误和校验错误。

## Task 1：后端账号列表和安全改密

**Files:** `backend/src/eeg_backend/api/auth.py`、`backend/src/eeg_backend/api/account_management.py`、`backend/src/eeg_backend/api/acquisition.py`、必要时 `backend/src/eeg_backend/application/acquisition.py`；测试 `backend/tests/test_account_management_new.py` 和采集测试。

**Interfaces:** `GET /api/admin/users` 返回 `id, username, active, role` 并包含管理员；新增 `POST /api/auth/admin-change-password`，请求 `current_password,new_password`，成功 204 并撤销管理员全部会话。

- [ ] 编写失败测试：管理员置顶及角色、医生操作不可针对管理员；新增改密接口成功及失败情形、所有会话失效、审计不含密码。
- [ ] 编写失败测试：活动采集阻止改密；使用同步屏障覆盖并发准备/改密和两个并发改密请求；原有首次改密不变。
- [ ] 运行后端测试确认新增测试按预期失败。
- [ ] 实现管理员列表和新接口：验证会话、角色、当前密码、新密码；在写事务中重新验证，保证采集与改密不会交错绕开限制，并写现有审计。检查被撤销会话的并发采集请求也不能继续创建会话。
- [ ] 运行账号、认证、采集测试，全部通过。

## Task 2：账号管理界面

**Files:** `frontend/src/views/AccountManagementView.vue`、相关认证类型、`frontend/tests/account-management.spec.ts`、`docs/UI/ui-tokens.md`。

**Interfaces:** 读取任务 1 的账号列表及改密接口；成功提示后返回登录页；活动采集时报错并保留会话。

- [ ] 编写失败浏览器测试：管理员在第一行，角色明确、没有停用按钮；医生操作不变；新旧密码和确认字段校验，失败保留弹窗，成功提示后跳登录。
- [ ] 编写活动采集拒绝和窄视口测试；确认错误消息不重复、不能重复提交。
- [ ] 运行目标测试确认按预期失败。
- [ ] 实现按角色渲染、改密弹窗与确认跳转，复用现有通用弹窗和 Message；同步现有 UI 规范。
- [ ] 运行账号浏览器测试、`npm run ui:check` 和前端构建，生成并检查真实截图。

## Task 3：协议与交付验证

**Files:** `contracts/auth.md`、`docs/interface/python-backend.md`、相关类型及测试。

- [ ] 同步列表角色、管理员改密接口及会话行为。
- [ ] 跑相关后端回归、前端浏览器测试和构建；检查测试使用隔离数据；记录未执行的 Electron 和硬件实机验证。
- [ ] 不提交已有用户改动；不部署 `.debug`，除非用户后续明确要求。
