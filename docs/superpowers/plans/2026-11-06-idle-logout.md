# Idle Logout Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 登录后 30 分钟无操作退出，采集期间坚决豁免。
**Architecture:** App 挂载统一监听器，BroadcastChannel 同步各窗口操作；轮询现有 exit-status，自动退出前确认空闲且无采集。退出服务端检查与撤销操作复用采集锁。
**Tech Stack:** Vue 3、TypeScript、Playwright、FastAPI、pytest。
**Spec:** `docs/superpowers/specs/2026-11-06-idle-logout-design.md`

## Global Constraints

- 空闲阈值 30 分钟；采集准备、就绪、记录、停止保存阶段均豁免。
- 采集状态未知不退出；结束后重新计满 30 分钟。
- 复用现有组件、API 和采集管理器锁，不新增依赖或数据库结构。

## Review Focus

- 后台定时器节流/休眠恢复使用真实时间差。
- 跨窗口操作重置空闲，不能只保护当前窗口。
- 采集状态失败和退出 409 不清空登录态。
- 等待查询期间有新操作时不得退出。
- 新建采集与退出并发时不能产生持有已撤销登录态的采集。

### Task 1: 空闲退出与采集保护

**Files:** 新建 `frontend/src/stores/useIdleLogout.ts`、`frontend/tests/idle-logout.spec.ts`；修改 `frontend/src/app/App.vue`、`frontend/src/api/acquisition.ts`、`backend/src/eeg_backend/api/auth.py`、`backend/tests/test_acquisition_api.py`、接口文档。
**Interfaces:** `useIdleLogout(): void`，由 App setup 调用；`acquisitionApi.exitStatus(): Promise<{ active: boolean }>` 使用已有 API。

- [x] 编写浏览器测试：30 分钟边界、各类操作续期、后台请求不续期、采集与查询失败豁免、采集后完整 30 分钟、退出冲突、查询期间的新操作、跨窗口、重新登录。
- [x] 编写后端回归：各活动状态禁止退出、退出与新采集互斥；运行并确认新增功能测试失败。
- [x] 实现监听、时间检查、采集保护和 BroadcastChannel 同步，补后端互斥。
- [x] 运行相关浏览器/后端测试，UI 检查、构建、桌面测试；截图记录超时退出后的真实首页。
- [x] 审查 diff 并记录验证结果及未做的实机测试。

## 执行记录

- 使用虚拟时钟验证真实 30 分钟参数，不进行实际 30 分钟等待。`useIdleLogout(timeoutMs)` 支持独立传入较短时长，App 使用生产默认值。
- 红灯：空闲满 30 分钟未跳转；后端退出撤销期间可以并发创建采集。修复后对应测试通过。
- 查询及跨窗口使用真实 HTTP/浏览器；BrainFlow Synthetic 场景验证主窗口虚拟空闲一小时后仍然记录并接收样本。
- 独立审查未发现阻断问题。公开诊断窗口与卸载期间查询的专项测试建议未扩展，现有 public/generation/disposed 分支已静态审查。
- 仅运行本次相关测试，不执行整仓总测试；未验证真实硬件、Windows 客户端或实际休眠恢复。
- 后端静态检查原文件有 4 处既有 E501 行长问题；导入已整理，忽略既有 E501 后检查通过。

最终验证：相关浏览器测试 51/51（1.1 分钟，含实际模拟采集及虚拟空闲一小时）；后端 auth/acquisition API 测试 35/35；桌面测试 16/16；UI Tokens 检查、前端类型检查与生产构建通过；git diff --check 通过。真实退出首页截图保存于 frontend/test-results 的 idle-logout 场景目录。
