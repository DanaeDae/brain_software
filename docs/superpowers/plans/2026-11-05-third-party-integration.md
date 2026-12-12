# Third-party integration implementation plan

> **For agentic workers:** Use superpowers:test-driven-development and superpowers:verification-before-completion; execute the independent backend and frontend domains in parallel, then review together.

**Goal:** 实现已确认的局域网 HTTP + Token 只读检查对接及管理后台。
**Architecture:** 独立外部 FastAPI listener，共享既有数据库/采集状态/受限导出管理器，不公开桌面 API。管理员本机 API 管理持久开关与 Token。Vue 复用当前管理导航和表单、表格组件。
**Tech Stack:** FastAPI/SQLAlchemy/Alembic/SQLite/uvicorn；Vue3/Element Plus/Playwright。
**Spec:** docs/superpowers/specs/2026-11-05-third-party-integration-design.md

## Global Constraints
- 保留当前所有未提交工作，在当前 codex/record-playback checkout 内增量修改，不新建 worktree、不提交、不推送。
- 固定8765，无网卡/端口/IP配置，默认关闭。
- 不改采样、设备 worker、记录写入，不重命名已有患者与检查。
- UI直接复用既有组件及Token，不新造通用控件。

## Review Focus
- 关闭开关、停用、轮换、账号停用、变更授权与正在下载并发时不得继续越权。
- 外部服务不能访问任意 /api 路径、静态页面或使用内部Cookie。
- 端口冲突/恢复/后端退出不得损坏采集或误报启动成功。
- 采集开始与外部任务竞争时，采集优先；不误取消现有桌面导出。
- 老库升级后原始记录、编号、旧业务查询保持可用。

### Task 1: Backend domain
Files: new domain/application/api integration modules; persistence migration0013/models; main lifecycle; minimal ExportManager extension only if necessary; backend/tests/test_integration*.py.
Interfaces: implement exact admin/external contract in Spec, export create/get/acquire/cancel retain original callers.
- [x] Write real temporary SQLite + TestClient tests for admin auth, hash-only storage, revoke/rotate/expiry/owner authorization and closed external API; run RED.
- [x] Implement additive migration, integration service, minimal audit and isolated listener lifecycle; run GREEN.
- [x] Write tests for actual export and streamed authorization, acquisition busy and start/revoke races, endpoint isolation, port failure/restart; implement to GREEN.
- [x] Verify all backend tests and related Ruff; report supported original export limits.

### Task 2: Frontend domain
Files: AdminNavigation business component, IntegrationManagementView, api/integration.ts, router.ts, minimal AccountManagementView nav reuse, frontend/tests/integration.spec.ts.
Interfaces: consume exact Spec admin contract; original /admin preserved, new /admin/integration admin-only incl deep links.
- [x] Write Playwright admin navigation/create/rotate/disable/config failure/doctor guard tests; run RED.
- [x] Implement existing component reuse, no new tokens; token only in transient modal, never stored/logged; run GREEN.
- [x] Capture main/one-time-secret/confirmation/narrow/error screenshots, run frontend build and related tests.

### Task 3: Integration / documentation / review
Files: interface docs, UI docs, integration manual, targeted tests if review findings.
- [x] Verify migration from previous head on populated fixture, real local listener and E2E admin create/token read/rotate/disable/export.
- [x] Document fixed port, HTTP limitations, exact calls, full clinical data scope, old-data limits, firewall operator responsibility.
- [x] Fresh security/correctness review of new feature only; fix material findings with regression tests.
- [x] Run full backend suite, full frontend E2E, build/UI check, desktop tests, git diff --check. Report actual results and unperformed Windows hardware validation.

## Decisions
- User explicitly requested implementation after approving this scope; proceed without asking again.
- Reuse current dirty checkout because required prior playback/export changes are uncommitted there; isolate by file ownership and temporary test databases/ports.
- Backend and frontend independently implement the fixed contract in parallel under dispatching-parallel-agents; root integrates and requests review.

## Verification ledger
- Delivery build/UI checks green after final source updates; real end-to-end smoke green. Gallery: .runtime/integration/screenshots.html. No Windows/real-device test or .debug deployment performed.
- Backend: 336 passed; new integration+existing export regression45 passed; own changed-file Ruff clean.
- Frontend: 8 integration +11 account management browser tests passed; latest full frontend run:184 passed/1 playback-measurement failure during parallel playback edits; the full measurement suite independently rechecked10/10 green without modifying that feature. First full run found missing AdminNavigation preview configuration (fixed; component-lab+patients20/20 recheck green) plus transient trace-directory race.
- Real end-to-end: separate temporary DB with demo completed recordings, UI-created Token, real IPv4 listener, idempotent EDF conversion,372820-byte download SHA/length check, rotation and disable all passed after final backend reload.
- Migration: populated0012 ->0013 preserves patient/examination rows and clinical file bytes, default off; replay passes.
- Desktop:16 passed. Full-repo Ruff34 findings reproduced from HEAD in account_management.py(1),auth.py(5),test_account_management_new.py(28); unchanged.
- Fresh independent review: keepalive restart TIME_WAIT finding fixed with platform-specific socket handling and regression; no remaining material findings. Windows physical hardware not tested.
- Ruling: use pre/post admission checks plus50ms cancellation monitor and256KiB per-chunk validation, rather than holding acquisition locks across converter startup. This preserves acquisition priority without adding worker/recording changes; bounded overlap remains possible and must be verified under Windows hardware load.
- Ruling: reuse current dirty checkout, no commits/push; prior playback changes are required and were preserved.
