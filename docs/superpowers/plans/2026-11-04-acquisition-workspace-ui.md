# 数据采集工作区 UI 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox syntax for tracking.

**Goal:** 将工作站改为患者表格与采集参数 UI，侧栏只保留数据采集和数据管理。
**Architecture:** 原地修改现有 WorkstationView，复用 PatientTable/AppTable/AppDialog 与 Element Plus；移除旧步骤与历史查询，参数仅保存在页面草稿。
**Tech Stack:** Vue3、TypeScript、Element Plus2.14.7、Playwright。
**Spec:** docs/superpowers/specs/2026-11-04-acquisition-workspace-ui-design.md

## Global Constraints

- 用户已明确 UI 范围；不修改后台、真实硬件或独立采集子窗口，不持久化方案，不调用采集设置接口。
- 沿用蓝色 Token、现有公共组件；不新增公共组件、依赖和 Token。
- 复用当前 codex/desktop-backend-startup；保留全部既有未提交工作，不自动提交/推送。

## Review Focus

- 患者搜索中/分页/删除失败后，选择与数据保持一致；不请求已移除的详情、历史或设备。
- 参数输入只修改草稿，保存/阻抗/开始动作明确禁用，不伪造后台能力。
- 旧步骤 URL、账号权限和窗口模式保持可用；不误开旧流程。
- 宽窄视口中参数内容及底部操作均可到达；长选项可读、键盘可选择。
- 已有患者 CRUD、数据管理、导出和独立采集窗口回归继续通过；仅删除明确废弃入口的测试。

### Task 1: 数据采集页面与参数 UI

**Files:** frontend/src/views/WorkstationView.vue、frontend/src/stores/usePatients.ts、frontend/src/app/router.ts、frontend/src/assets/workstation.css、frontend/tests/acquisition-workspace.spec.ts。
**Interfaces:** 复用 PatientTable 原 props/events、usePatients 患者列表与选择/CRUD；删除历史/设备读取；参数 ref/reactive 不调用 API。

- [x] 新增两个入口、移除步骤和历史、参数范围与 UI-only 副作用回归，观察旧实现2项 RED。
- [x] 按设计原地删除旧流程页内代码并实现参数 UI，构建通过。
- [x] 新增回归全部 GREEN，核对宽窄页面实际截图。

### Task 2: 整合既有回归

**Files:** frontend/tests/patients.spec.ts、workstation-flow.spec.ts、examination-configuration.spec.ts、element-plus-standardization.spec.ts、ui-design.spec.ts、window-controls.spec.ts、record-export.spec.ts。
**Interfaces:** 消费 Task1 的两入口和无历史的患者列表；数据管理与独立采集窗口接口不变。

- [x] 更新旧侧栏/步骤/历史断言，保留现有患者 CRUD、导出、窗口及设置验证。
- [x] 与用户明确删除的入口相关用例退役；仍保留的公共设备组件以独立预览验证。
- [x] 运行相关及全量前端 E2E，修复确认的退化。

### Task 3: 验证、审查与文档

**Files:** docs/UI/ui-tokens.md、本设计与计划、本轮截图及验收记录。
**Interfaces:** 不改变产品 API；交付实际截图、测试结果和实机限制。

- [x] ui:check、构建、窗口/桌面检查及最终全量前端 E2E。
- [x] 查看宽窄、长内容、弹层与滚动截图；单次 detector；一次独立整体审查。
- [x] 修复审查的重要问题并补 RED→GREEN 回归；完成规范和验证记录。

最终验证与已知Minor见对应设计的“验收结果”；采用当前聊天内执行与一次独立整体审查。
