# Patient Editing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 完成患者行编辑/删除、持久化显示姓名与新建校验。
**Architecture:** 扩展现有患者 API、事务与表单，新增兼容迁移；复用所有 UI 组件。
**Tech Stack:** Vue / Element Plus / FastAPI / SQLAlchemy / SQLite
**Spec:** docs/superpowers/specs/2026-11-06-patient-editing-design.md

## Global Constraints
保留所有已有工作区修改。不改版本，不提交或推送。用户授权直接实现。

## Review Focus
跨页同名；改名离开/进入分组；删除恢复原名；旧数据迁移；保存失败保留输入。

### Task 1: 持久化与 API
Files: backend domain/application/api/patients.py, models.py, migration0017, tests/test_patients.py.
Produces: display_name, PUT /api/patients/{id}, GET /api/patients/next-id.
- [x] 添加API与迁移测试，运行确认缺少字段/接口或校验失败。
- [x] 增加字段迁移、事务重算、编辑和只读ID预览及提交校验。
- [x] 患者测试通过，同步接口文档。

### Task 2: 表格与表单
Files: PatientTable.vue, PatientFormDialog.vue, WorkstationView.vue, patients.ts API/types, related tests.
Consumes: Task1 API；name真实姓名，display_name展示。
- [x] 浏览器新增行编辑/删除、必填及字符边界测试，运行确认失败。
- [x] 复用现有弹窗/单选/输入和日期组件，增加行操作、提交回调与刷新。
- [x] 相关患者、日期和采集浏览器回归通过；检查宽窄屏截图。

### Task 3: 交付验证
- [x] UI检查、前端构建、差异检查与独立代码审查。
- [x] 保存截图与验证记录，说明未执行Windows/硬件实机验证。

验证结果及真实截图：`.runtime/patient-editing/验证截图.md`。当前工作区继续保留，无提交/推送。

## 2026-11-06 数据采集页行操作补齐

- 复现：行编辑测试点击后找不到“编辑患者”弹窗；WorkstationView 缺少 edit/remove-one 监听及编辑弹窗实例。
- 补齐详情读取、加载互斥、编辑弹窗、保存后按现有筛选与页码刷新；单行删除复用原有删除确认，不依赖其他勾选项。
- 新增连续详情错误重复提示、取消编辑、删除失败重试及不误删其他勾选患者的真实 API 浏览器验证。先观察连续相同错误第二次不提示失败，再清空请求前错误状态修复。
- 后端患者测试 38 项、桌面测试 16 项通过；UI Token 检查及前端构建通过。患者浏览器测试结果与截图见 `.runtime/patient-actions/验证截图.md`。
- 扩大采集页回归发现已有失败：`采集参数提供指定选项和联动，只修改页面草稿，不触发采集或保存`，下拉文字实际 12px、期望 14px，本次未修改采集参数区域。
- 独立只读审查未发现本次引入的 P0/P1/P2 问题。未执行 Windows 实机验证；不提交或推送。
