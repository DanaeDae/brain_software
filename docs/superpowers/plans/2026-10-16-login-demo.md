# Login Demo Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 创建轻量 Monorepo，验证 SQLite 账号登录到工作站占位页的闭环。

**Architecture:** Vue 使用同源 `/api` 访问独立 Python 服务。后端管理数据库与不透明会话，界面只保存公开用户信息。

**Tech Stack:** Vue 3、TypeScript、Vite、Vue Router、FastAPI、SQLAlchemy、Alembic、SQLite、pytest、Playwright。

**Spec:** `docs/superpowers/specs/2026-10-16-login-demo-design.md`

## Global Constraints

- Python >=3.11；Node >=22.12；Windows 10/11 x64 为最终目标，本次在 macOS 验证。
- 仅登录闭环；不接入硬件、CEF 或工作站业务。
- 本次不初始化 Git 或自动提交；用户指定目录是当前唯一代码输出位置。
- 开发服务仅绑定 127.0.0.1；演示数据库不得使用真实患者数据。

## Review Focus

- 直接打开或刷新工作站必须校验真实会话。
- 错误凭据、账号停用和过期会话不能取得身份。
- 记住账号不应把密码或令牌写入浏览器存储。
- 后端不可用时显示连接提示，不能误报密码错误。
- 初始化重复执行不能重置已有账号密码，数据库迁移不能依赖工作目录。

### Task 1: 后端与 SQLite 账号会话

**Files:** `backend/pyproject.toml`, `backend/src/eeg_backend/`（含 persistence/migrations）、`backend/tests/test_auth.py`。

**Interfaces:** `create_app(settings: Settings) -> FastAPI`；`initialize_database(settings: Settings) -> None`；`create_user(settings, username, password) -> None`；上述设计文档中的四个 HTTP 接口。

- [x] 编写真实临时 SQLite 测试，验证正确登录、错误凭据、退出撤销、过期、输入校验、账号停用、锁定、来源限制、初始化幂等。
- [x] 运行 pytest，确认未实现接口不能满足测试。
- [x] 实现迁移、账号初始化 CLI、密码哈希、Cookie 会话和接口。
- [x] 运行完整 pytest 与 Ruff，确认通过。

### Task 2: 前端登录与工作站占位

**Files:** `frontend/package.json`, `frontend/src/`, `frontend/tests/login.spec.ts`, `frontend/playwright.config.ts`。

**Interfaces:** 调用 Task 1 的真实接口；`#/login`、`#/workstation`；通过 Vite 代理连接本地后端。

- [x] 编写端到端测试：路由保护、错误凭据页内提示、成功跳转、刷新、退出、账号记忆、网络错误。
- [x] 在无登录页面时运行浏览器测试，确认失败。
- [x] 实现 Vue 页面、路由保护、API 包装与本地存储安全处理。
- [x] 运行完整浏览器测试、TypeScript 检查和生产构建。

### Task 3: 联合启动与交付

**Files:** `package.json`, `scripts/dev.mjs`, `scripts/setup-demo.mjs`, `README.md`, `contracts/auth.md`，各预留模块说明。

**Interfaces:** `npm run setup:demo` 初始化开发环境；`npm run dev` 联合启动；`npm test` 全套验证。

- [x] 提供跨平台启动命令、Windows/macOS 使用说明、Demo 账号和安全限制说明。
- [x] 运行初始化两次验证不重置数据；运行联合启动并检查实际登录。
- [x] 独立代码审查并修复影响闭环的问题；记录最终验证结果。
