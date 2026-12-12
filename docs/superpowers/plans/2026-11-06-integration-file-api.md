# 三方文件接口与文档 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 通过检查号单次获取 EDF/BDF，并在软件内查看及导出一致的接口文档。
**Architecture:** 唯一外部 GET /integration/v1/files；内部沿用 ExportManager。有界等待与下载租约；管理员文档使用统一内容模型生成 JSON、DOCX、PDF。
**Tech Stack:** FastAPI / SQLAlchemy / pyEDFlib / Vue / Element Plus / python-docx / ReportLab。
**Spec:** docs/superpowers/specs/2026-11-06-integration-file-api-design.md（2026-11-06 用户已确认）

## Global Constraints

- 复用现有转换池、Token、采集优先、资源配额；不修改数据库。
- 在当前 codex/record-playback 分支工作，功能依赖大量未提交实现，不移动或提交其他改动。
- 保留本机管理 API；外部五个旧业务路由返回 404。
- 不新增公共组件或视觉数值 Token；文档中 Token 必须为占位符。

## Review Focus

- 等待和下载中撤销 Token、删除记录、活动采集。
- 并发、断连和异常不泄漏租约，不误取消其他调用。
- 错误 JSON 不被调用示例保存为正常文件。
- Word/PDF 在离线部署中可生成，中文及长代码不截断。
- 文档和 UI 不出现旧路由、任务编号或真实密钥。

### Task 1: 单次文件接口

Files: backend/src/eeg_backend/api/integration.py, backend/tests/test_integration.py, backend/tests/test_integration_http.py。
Interface: GET /integration/v1/files?examination_code=...&format=edf|bdf，Bearer；成功二进制，Content-Length、X-Checksum-SHA256。
- [x] 写新契约及旧路由移除失败测试并运行确认 RED。
- [x] 实现内部创建、异步等待、鉴权/采集复核、超时/断连清理、流式下载。
- [x] 更新旧路由测试为新契约，覆盖真实 EDF/BDF 和异常；运行相关后端与桌面导出回归。

### Task 2: 同源接口文档与导出

Files: backend/src/eeg_backend/application/integration_documentation.py, api/integration.py, backend/tests/test_integration_documentation.py, backend/pyproject.toml, backend/uv.lock。
Interfaces: 管理员 GET /documentation 返回内容模型，GET /documentation/file?format=docx|pdf 返回文档。
- [x] 编写管理员权限、内容一致、密钥占位和文件结构的失败测试并确认 RED。
- [x] 增加生产文档依赖；同源生成中文说明、参数、响应、错误、Python/Java 示例及 DOCX/PDF。
- [x] 运行测试，渲染所有页检查；真实 HTTP 执行示例，独立读回标准文件。

### Task 3: 软件帮助与最终回归

Files: frontend/src/views/IntegrationManagementView.vue, frontend/src/api/integration.ts, frontend/tests/integration.spec.ts, docs/UI/ui-tokens.md, docs/develop/interface/{python-backend,third-party-integration}.md。
Consumes: Task 2 文档 JSON/附件；复用 AppDialog、Element Plus 按钮/描述表。
- [x] 更新帮助浏览器测试：唯一接口、复制 Python/Java、文档下载、错误/重试、窄屏（浏览器环境先修复后验证，未形成有效的 UI RED 记录）。
- [x] 使用统一文档模型更新帮助；增加 Word/PDF 下载，失败提示及忙碌保护。
- [x] 同步接口和 UI 文档；运行 ui:check、构建、相关 E2E、后端静态检查；交付真实截图。
- [x] 最终独立代码审查并处理关键问题；记录验证结果与未执行实机项目。

## Progress / Rulings

- 继续当前工作区：核心三方功能及其他依赖尚未提交，新 worktree 会缺失依赖；不重置或搬运现有工作。
- 本轮不自动提交、推送或改动发行版本。


## Final Verification — 2026-11-06

- 后端相关回归：62 passed（文件接口、管理接口、地址发现、文档、真实 TCP、导出管理与标准文件写入）。
- 补充执行发布的 Python 示例：真实 TCP 获取文件、SHA-256/长度校验及 pyEDFlib 独立读回通过；该真实 HTTP 测试与文档、迁移补测共 6 passed、1 failed。
- 已知无关失败：test_populated_preintegration_database_preserves_clinical_identity_and_file 使用 SELECT * 比较迁移前后患者整行，0017 新增显示姓名列使列数不同；本轮不扩大范围修改。
- 前端 integration.spec.ts：11 passed（最终复跑19.8秒）；ui:check、生产构建通过；桌面测试16 passed、Windows脚本测试26 passed；目标 Python 文件 ruff 通过。
- Word五页、PDF四页已逐页渲染检查；PDF内嵌 OFL 中文字体，离线读取无需系统字体。移除 Word 模板标题下划线。
- 独立代码审查发现并修复：ASGI 断连消息被 BaseHTTPMiddleware 消费、PDF 中文字体、旧路由测试、单次任务占用后续下载配额。已增加断连、传输中撤销及配额回收回归。
- 单次任务结束即 discard，租约释放及 worker 完成后清理；复用既有 ExportManager/pyEDFlib，未添加转换器或数据库迁移。
- 本机没有 JDK，Java示例未实际执行；未执行 Windows 安装包与真实采集设备验证。现有导出来源限制不变。
- 后端已重启加载新代码；8000健康检查正常，数据路径仍为 /Users/admin/.digital-eeg-demo/app.sqlite3；8765新文件路由未鉴权返回401。
- UI真实截图在 frontend/test-results/ 的 integration-help-desktop.png / integration-help-narrow.png；示例Word/PDF及逐页图片位于 /tmp/eeg-integration-qa/。
