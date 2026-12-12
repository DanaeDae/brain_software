# 工作站安全审计与消息中心实施计划

> 执行时使用 superpowers:executing-plans，或按选定方式使用 superpowers:subagent-driven-development。按任务完成失败用例、实现和验证。

**目标**　统一记录工作站安全事件，向管理员提供查询与导出，并提示磁盘、本地服务和审计异常。

**架构**　FastAPI 从已认证的业务入口和任务终点提交受控事件，由独立写入线程追加到专用 SQLite。消息状态与审计库独立，由后端和 Electron 提供故障信号，后台复用现有导航、表格和提示组件。

**技术**　Python、SQLite、现有平台密钥保护、FastAPI、Electron、Vue 和 Element Plus。

**设计**　[工作站安全审计一期设计](../specs/2026-11-13-security-audit-design.md)。编码前重读 `AGENTS.md`、`docs/security/` 和涉及的开发规范。

## 全局约束

- 保持登录、数据删除、下载、账号管理、新开采集和进行中的采集原有鉴权及错误处理。审计故障不改变业务结果、不等待审计重试。
- 一期使用独立本地库。归档、集中平台和自动清理留待后续。既有审计历史原地保留，新页面显示统一审计的实际起始时间。
- 后端验证管理员角色及首次改密状态。审计和消息接口、诊断 ZIP、普通账号、三方应用各自遵守数据边界。
- 产品界面只显示管理员可理解的事件、状态和处理建议。复用现有组件和 Token。

## 重点验收

| 场景 | 预期 |
| --- | --- |
| 审计目录不可写或校验失败，业务库仍可写 | 删除、文件发送、账号修改和新开采集按原规则完成。消息中心提示审计异常。 |
| 下载已返回响应头但连接中断 | 对应事件为「中断」或「结果未确认」，不能显示「发送完成」。 |
| 患者搜索含姓名、登录失败或 Token 失效 | 记录受控标识和结果。请求参数、凭据和诊疗内容不进入审计或消息。 |
| 日志发生中间缺失、内容改动或密钥丢失 | 报告异常并保留现有库。整库回滚及尾部截断按本机方案边界说明。 |
| 已读消息对应的故障仍在持续，或者服务已退出 | 已读后仍显示「未恢复」。已经打开的后台在服务退出时有通用提示，重启后按能恢复的证据展示历史。 |

## 任务 1：审计库、写入和故障状态

**文件**　新增 `backend/src/eeg_backend/domain/audit.py`、`application/audit.py`、`infrastructure/persistence/audit_store.py` 和 `backend/tests/test_audit_store.py`。在 `main.py` 的 lifespan 注入审计服务，业务组件销毁后再关闭审计服务。复用 `infrastructure/security/keys.py` 的平台保护，按不同用途生成独立密钥。

**接口**　`AuditEvent` 包含后端时间、操作者类别及标识、来源、对象类别及标识、动作、结果、受控原因码和操作 ID。`AuditService.record(event: AuditEvent) -> None` 为线程安全的非阻塞入口。`AuditService.status() -> AuditStatus` 提供健康、受影响时间范围和未能持久化的覆盖信息。`AuditStore.append(event: AuditEvent) -> int` 在单一事务中写入序号、事件与链式校验值。`AuditStore.verify() -> AuditVerification` 返回校验结果和首个可确认异常位置。

- [ ] 编写并运行 `test_audit_store.py`。验证正常提交和重启、并发提交的顺序和去重、中间删行和内容改动、密钥缺失时保留原库、目录不可写和队列已满时提交调用不阻塞。
- [ ] 实现独立受保护目录和单写入者。Windows 使用当前运行账号可访问的私有位置，不继承业务目录对 Users 组的修改授权。测试使用隔离目录。固定字段白名单，版本化事件编码，使用独立 HMAC 密钥并将序号、上一条校验值与内容一起认证。
- [ ] 已存在的库或密钥状态异常时报告故障，不重建。有限缓冲内重试。保留可靠的原事件时间并按操作阶段和 ID 去重。发生溢出或无法确认的重启间隔时显示覆盖缺口，不能从请求历史补造成功。对瞬时失败、已补记和不可补记分别给出状态。
- [ ] 运行 `uv run --project backend pytest backend/tests/test_audit_store.py`，确认所有用例通过。

## 任务 2：接入关键业务事件

**文件**　修改 `backend/src/eeg_backend/api/auth.py`、`account_management.py`、`patients.py`、`acquisition.py`、`exports.py`、`integration.py`，以及 `application/acquisition.py`、`exports.py`、`integration.py`。相应移除 `main.py` 对旧账号审计的失败写入路径。新增 `backend/tests/test_audit_events.py`，更新既有账号审计断言。

**接口**　通过 `app.state.audit.record(AuditEvent)` 提交。由认证依赖提供已验证的本机用户或三方应用标识，后台任务通过构造参数接收相同服务，并在各自业务终态提交记录。文件响应按 ASGI 发送结果记录，以同一操作 ID 关联开始与终态。

- [ ] 编写并运行 `test_audit_events.py`。覆盖登录成功、拒绝、锁定，主动和空闲退出，管理操作，患者和检查读写，采集与回放，导出和三方。对敏感输入、同一业务操作重试、文件断流及审计故障分别断言。
- [ ] 在认证成功处捕获操作者，在实际业务提交之后写成功，在拒绝和异常路径写受控结果。在退出登录请求中接受受控的主动/空闲原因，继续使用服务端已验证的操作者。既有账号与三方历史表保留，统一审计事件不沿用旧三方节流逻辑吞掉已认证的文件操作。
- [ ] 对原始记录、EDF/BDF 及三方下载在开始发送前记录请求，结束后区分完整发送、断开、错误和无法确认。仅请求头完成或只发送了部分字节时不记发送完成。HEAD、轮询、预览帧及回放样本请求不按分块记录。
- [ ] 运行 `uv run --project backend pytest backend/tests/test_audit_events.py backend/tests/test_auth.py backend/tests/test_account_management_new.py backend/tests/test_patients.py backend/tests/test_acquisition_api.py backend/tests/test_export_api.py backend/tests/test_integration_file_api.py`。

## 任务 3：管理员审计查询与导出

**文件**　新增 `backend/src/eeg_backend/api/audit.py`、`frontend/src/api/audit.ts`、`frontend/src/views/SecurityAuditView.vue`、`backend/tests/test_audit_api.py` 和 `frontend/tests/security-audit.spec.ts`。修改 `frontend/src/app/router.ts` 和 `components/busi/admin/AdminNavigation.vue`。

**接口**　`GET /api/admin/audit/events` 分页查询。参数 `from`、`to`、`actor`、`source`、`action`、`object_id`、`result`、`page`、`page_size`。响应提供 `items`、`total`、`coverage_from` 和审计状态。`GET /api/admin/audit/export` 使用相同筛选条件，无分页。默认导出 UTF-8 CSV，采用固定事件上界并处理表格公式转义。

- [ ] 编写并运行权限和分页测试，覆盖同一筛选的列表与导出一致、查询和导出有留痕、医生不能直接访问、库损坏或校验失败时没有误导性的成功结果。
- [ ] 接入现有管理员校验，按时间及序号稳定倒序分页。每次查询和导出记录一次，不递归。按查询时的上界导出，不把导出操作自身混入结果。
- [ ] 复用管理导航、AppTable、AppDialog 和现有筛选组件。以文字显示查询不可用和完整性异常，页面区分空结果和读取失败。
- [ ] 运行 `uv run --project backend pytest backend/tests/test_audit_api.py` 和 `npm run test:e2e -- security-audit.spec.ts`。

## 任务 4：管理员消息中心

**文件**　新增 `backend/src/eeg_backend/application/admin_messages.py`、`api/admin_messages.py`、`frontend/src/api/adminMessages.ts`、`frontend/src/views/AdminMessagesView.vue`、`backend/tests/test_admin_messages.py` 和 `frontend/tests/admin-messages.spec.ts`。复用 `client/main.cjs` 现有进程事件、`client/diagnostics.cjs` 的本机运行事件和 `frontend/src/stores/backendService.ts` 的服务状态。新增后台路由和导航项。

**接口**　`AdminMessages.observe(kind, resource, active, occurred_at, details) -> None` 聚合同一资源和故障类型。`GET /api/admin/messages` 返回分页列表、未读数及当前异常。`PUT /api/admin/messages/{message_id}/read` 标记已读。管理后台从现有连接状态显示服务不可用的通用提示。历史消息、已读写入和审计细节通过后端鉴权。

- [ ] 编写并运行测试。覆盖磁盘不足、空间耗尽、恢复、正常退出与异常退出、审计错误、重复聚合、已读未恢复、持久化失败的内存提示、角色切换后清空及恢复后历史显示。
- [ ] 消息存储使用独立于审计库的本机存储。共享现有磁盘空间读取逻辑，检测实际数据盘和审计盘，同一卷合并。预警阈值用交付配置并可在测试注入，具体值由目标设备容量确定。实际空间不足错误可立即触发，不把探测失败当成磁盘满。
- [ ] 后端读取受控的 Electron 生命周期事件来保留可恢复的启动失败与异常退出历史，按运行标识和事件类型去重，不读取任意日志路径或复制原始异常内容。运行中无法访问后端时，已打开的管理后台使用连接状态显示通用断连提示。启动失败继续使用 Electron 原有错误提示。
- [ ] 使用 AppTable、ElBadge、ElTag 及现有提示组件显示未读、未恢复、已恢复和处理建议。退出登录、角色失效时清空状态。诊断详情通过原有「系统日志」入口查看。
- [ ] 运行 `uv run --project backend pytest backend/tests/test_admin_messages.py backend/tests/test_diagnostics_api.py backend/tests/test_diagnostics_storage.py`，再运行 `npm run test:e2e -- admin-messages.spec.ts system-logs.spec.ts`。

## 任务 5：交付与验证

- [ ] 更新 `docs/develop/interface/python-backend.md`、`docs/deployment.md`，说明两类数据、权限、目录、覆盖边界和故障处理。若实现改变 Electron 桥，更新 `docs/develop/interface/electron-bridge.md`。
- [ ] 运行 `npm run lint:backend`、`npm run build`、`npm run test:desktop` 和 `npm run test:electron-release`。在隔离数据目录运行 `node client/smoke.cjs`，覆盖断连、管理员页面以及不受审计异常影响的业务操作。
- [ ] Windows 目标安装包验收目录 ACL、审计密钥、磁盘提示和采集持续行为。用测试记录证明有缺口时提示明确。将事件清单及验证证据对应到 AUDT，并列出未完成的实机项目。
