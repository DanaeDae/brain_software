# 数据管理实现计划

> 依照用户明确的组件复用、上下布局及功能范围，在当前会话增量实现。

**Goal:** 使用真实分页接口实现检查号/患者姓名与日期筛选，保留既有下载。
**Architecture:** 现有 records 接口追加 keyword，Vue 草稿与已应用条件分离，AppTable 负责表格和分页。
**Tech Stack:** Vue 3、Element Plus、FastAPI、SQLAlchemy、SQLite。
**Spec:** docs/superpowers/specs/2026-11-04-data-management-design.md

## 约束和检查重点

不改数据库结构、不新增公共组件、不覆盖其他未提交工作、不实现回放/EDF按钮；注意关键词 OR 与日期 AND、字面通配符、无效日期、分页草稿隔离、网络失败和窄屏。

### 1. 扩展真实筛选接口
- [x] 在 backend/tests/test_patients.py 增加关键词、日期边界和分页测试，先确认失败。
- [x] 在 domain/application patients.py 添加 keyword 字段和 OR 条件；保留所有既有过滤条件。
- [x] 跑 patients 测试及后端静态检查，更新接口文档。

### 2. 重组数据管理页面
- [x] 先编写浏览器测试验证关键词、日期查询及重置、已应用条件分页与组件布局。
- [x] 修改 DataManagementView.vue，复用 AppTable/AppDateInput/标准表单；仅添加本页布局样式。
- [x] 补充 RecordFilters.keyword，更新既有日期测试的标签和重置文案。
- [x] 运行相关浏览器测试、UI 检查和构建，查看真实宽窄屏截图。

### 3. 交付
- [x] 核对修改范围、文档与测试证据，说明数据库复用结果及未做的实机验证。

## 验证结果

- 后端患者/历史检查测试：25 passed；相关 Ruff 检查通过。
- 相关浏览器测试共 28 项：27 项通过后，旧真实导出测试适配统一姓名搜索入口并复验通过；其中新查询和重试场景最终复验 2 项通过。
- npm run build（包含 ui:check）通过；git diff --check 通过；UI detector 无发现。
- 人工查看 1280px 和 720px 真实截图；代码复核发现并修复失败新搜索的重试页码问题，复核后无剩余问题。
- 保留既有下载及导出流程；本轮上方回放/EDF 按钮仅禁用占位，未新增业务能力；未做 Windows/Electron 实机与真实设备验证。
