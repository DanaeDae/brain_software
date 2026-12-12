# 本机共享设置持久化 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 屏幕校准与采集盒设置由本地数据库持久化，同机账号共享。
**Architecture:** 复用现有 SQLAlchemy/Alembic、设置 router、标准表单。校准保留同步内存读取以适配 Canvas，异步数据库加载/保存；localStorage 仅作旧值导入及跨窗口失效通知。
**Tech Stack:** SQLite / SQLAlchemy / FastAPI / Vue / Element Plus / Playwright。
**Spec:** docs/superpowers/specs/2026-11-05-local-settings-persistence-design.md

## Global Constraints
- 保留当前未提交工作，沿用当前 codex 分支，不提交或覆盖他人改动。
- 复用 AppDialog、标准表单及现有 Token；不增加公共组件或 Token。
- 不假造硬件搜索、配对成功，不改历史检查快照。
- 比例范围 96/25.4×[0.7,4]，端口 1–65535；Unix 秒时间由服务端设置。

## Review Focus
- 数据库读取失败后不能把旧内存或空值冒充成功读取。
- 不同账号及刷新后仍共享配置，导入不覆盖已确认校准。
- 单轴校准保留另一轴，旧版数据仅纵向有效。
- localStorage 不可写不应阻止数据库成功保存。
- 跨窗口、上下文变化及保存失败不应用无效校准。

### Task 1: 数据库及设置接口
**Files:** models.py、迁移 0016_local_settings.py、domain/settings.py、application/settings.py、api/settings.py、domain/examination_configuration.py；backend/tests/test_local_settings.py。
**Interfaces:** GET/PUT /api/settings/acquisition-box；DELETE /api/settings/acquisition-box/pairing；GET/PUT /api/settings/screen-calibrations；POST /api/settings/screen-calibrations/import。
- [x] 先写并运行失败测试：鉴权/来源、严格输入、跨账号持久化、上下文规范化、导入不覆盖、旧库升级保留设备、数据库约束/回滚。
- [x] 实现迁移、ORM、输入输出模型和事务接口；设备端口作为可选配置字段，不改变旧快照。
- [x] 运行新测试及后端回归，更新接口文档。

### Task 2: 校准及采集盒页面
**Files:** api/settings.ts、types/settings.ts、waveform/screenCalibration.ts、ScreenCalibrationDialog.vue、SystemControlsPanel.vue、SettingsDialog.vue、RecordPlaybackDialog.vue；frontend/tests/screen-calibration.spec.ts、local-settings.spec.ts。
**Interfaces:** loadScreenCalibrations(): Promise<void>；saveScreenCalibration(context,value): Promise<void>；同步 readScreenCalibration 保持 Canvas 调用兼容。
- [x] 先补浏览器测试并运行，验证数据库保存失败和刷新持久化、旧数据迁移及采集盒保存。
- [x] 实现异步加载、导入、提交后应用、跨窗口通知；采集盒表单按现有模式处理读取、保存、草稿和关闭保护。
- [x] 运行 UI 检查、前端构建、相关浏览器测试，保存真实截图并核对。

### Task 3: 交付验证与审查
- [x] 检查任务相关 diff；运行后端静态检查和全量后端测试，相关 E2E 及构建。
- [x] 独立审查任务涉及的代码与边界，处理重要问题，记录结果与实机限制。

## 执行记录
- 复用当前 checkout：当前功能依赖大量尚未提交的回放/设备代码，新建干净 worktree 无法包含这些前置依赖。
- 用户已确认设计并要求“实现”，继续在本会话执行；不增加计划审批环节。


## 验证结果

- 新增 `backend/tests/test_local_settings.py`：27 项通过，独立审查再次运行通过。
- 设置、设备配置、身份迁移相关后端回归：61 项通过；最终全量后端：377 项通过（141.99s）。
- `npm run build`（含 `npm run ui:check`）：通过，156 个 Token 检查通过。
- 本次全部后端修改文件（含 ORM models）Ruff：通过；`git diff --check`：通过。
- 全局 `npm run lint:backend`：未通过，34 项错误均在本次未修改的 `api/account_management.py`、`api/auth.py`、`tests/test_account_management_new.py`，没有扩大修复范围。
- 相关浏览器测试覆盖设置、采集盒、屏幕校准、回放、测量和事件。最终整组 47 项中 45 通过、1 原有跳过、1 测量几何用例失败；失败用例“32通道滚动后命中原通道、拖出边界及窄屏长名称”单独复跑通过（4.8s），合计 46 项通过，保留首次整组失败记录，不宣称零重试稳定。
- 使用已安装的 Chrome 和临时测试端口 18001/15174，避免占用其他工作的 8001/5174；临时测试配置和临时启动脚本交付前清理。
- 已核对普通和窄窗口的采集盒设置、横纵标尺、校准状态截图。截图保存到 Codex 本次可视化目录的 `local-settings` 子目录。
- 独立只读审查未发现重要问题。未执行真实采集盒连接、Windows 实机、实体尺物理尺寸验证或桌面打包测试（本次未修改 Electron 桥接或客户端）。

## 实现决策

- 复用当前 checkout 的未提交依赖，未新建 worktree，也未提交其他任务的修改。
- 真实搜索和配对保持禁用；新增端口字段可通过已有设备 API 保存，旧设备编辑器省略端口时保留原值。
- 校准通过内存缓存供 Canvas 同步读取，进入设置/回放、窗口聚焦、跨窗口失效通知及 5 秒可见窗口轮询读取数据库；持久配置不写回 localStorage。
- 仅持久化及读写接入，未扩展真实硬件协议能力。
