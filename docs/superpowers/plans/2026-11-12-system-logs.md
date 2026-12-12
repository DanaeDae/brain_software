# 系统日志实施计划

> 实施时按任务顺序执行并逐项验证。使用 `executing-plans`，或在用户选择委派时使用 `subagent-driven-development`。

**目标**　管理员可在桌面后台按时间查看运行事件并保存诊断 ZIP。软件启动失败时，现场人员可按交付文档取件。

**架构**　Electron 和 Python 分别写入同一数据目录下的独立日志文件。Python 读取两种来源，提供管理员查询和打包接口。Electron 使用现有应用会话调用打包接口，并通过系统保存窗口落盘。

**技术栈**　Electron、Node.js、FastAPI、Python 标准库、Vue、Element Plus、pytest 和 Playwright。

**设计**　[管理后台系统日志设计](../specs/2026-11-12-system-logs-design.md)

## 全局约束

- 使用当前桌面数据目录下的 `logs/`。每个来源 32 MiB、单文件 8 MiB、最近 14 个自然日（含当天），达到上限优先清理最旧归档。默认查询最近 24 小时。
- 统一 UTF-8 JSON Lines，事件和字段使用白名单。两个进程共享运行 ID。采集诊断 ID 从已有随机采集会话 UUID 派生，原始会话 ID 不写进日志，无需新增数据库列。事件只记录已知的保存结果。
- 首版交付范围为 Electron 桌面后台。沿用现有管理员权限、公共组件和设计 Token。其他部署方式维持原入口；页面不显示原始异常或开发调试字段。
- 日志模块失败不得阻断采集和保存。原始标准输出、历史 `backend.log`、运行状态原文件及整个数据目录均不作为 ZIP 输入。
- 以当前未提交改动为基线，先核对重叠文件。每个任务结束检查差异，按约定的 Git 流程处理任务文件。

## 审查重点

- 读取时恰逢轮转或断电留下半行，完整事件继续可用，缺失来源或损坏提示如实显示。任务 3。
- 进程退出前还没有确认记录落盘，显示结果未知；下次启动能关联恢复事件。任务 2。
- 普通账号绕过菜单调用 API 或保存桥接，均无法取件。任务 3、4。
- 取消保存、磁盘写满、导出中退出登录，清理临时文件，成功提示只在落盘后出现。任务 4、5。
- 历史明文日志、伪造字段、恶意文件名和相邻目录文件不得进入诊断包。任务 1、3。

## 任务 1　实现限额日志存储与桌面启动记录

**文件**　新增 `client/diagnostics.cjs`、`client/diagnostics.test.cjs`、`backend/src/eeg_backend/runtime/diagnostics.py`、`backend/tests/test_diagnostics_storage.py`。修改 `client/main.cjs`、`backend/src/eeg_backend/runtime/desktop.py`。

**接口**　Node 提供 `createDiagnostics({ dataDir, runId, version })`，返回 `record(eventCode, fields)` 和 `close()`。Python 提供 `DiagnosticWriter(log_dir, run_id, version)`，暴露 `record(event_code, **fields)` 和 `close()`。事件协议包含 `schema_version`、`occurred_at`、`version`、`level`、`source`、`event_code`、`run_id`、可选 `acquisition_diagnostic_id` 与受控 `details`。文件名按来源、工作站本地日期和段序号生成。

- [x] 新增测试 `rotation_keeps_latest_days_and_bytes` 和 `invalid_fields_are_not_written`，以缩小的额度和可控时钟验证换日、容量和过期清理，用患者字段、Token、换行和原始错误文本验证白名单。写失败时验证调用方正常返回。
- [x] 运行 `node --test client/diagnostics.test.cjs` 和 `uv run --project backend pytest backend/tests/test_diagnostics_storage.py -q`，确认新用例因功能缺失失败。
- [x] 接入独立写入者及有界队列，队列压力优先保留故障和最终结果。Electron 取得实例锁后初始化日志，生成运行 ID 并传给后端，记录启动失败、退出和窗口故障。Python 在数据库初始化前接入日志，记录启动各阶段与就绪结果。桌面子进程原始输出不再追加到 `backend.log`，未使用的输出流使用 `ignore`，旧文件原样保留。
- [x] 重跑两组测试，并执行 `uv run --project backend pytest backend/tests/test_desktop_runtime.py -q`。预期轮转、写失败及原有启动逻辑通过。

## 任务 2　接入设备、采集、回放和导出事件

**文件**　修改 `backend/src/eeg_backend/acquisition/worker.py`、`backend/src/eeg_backend/application/acquisition.py`、`backend/src/eeg_backend/application/exports.py`、`backend/src/eeg_backend/application/playback.py`、`backend/src/eeg_backend/main.py`。新增 `backend/tests/test_diagnostics_events.py`。

**接口**　`create_app(..., diagnostic_writer=None)` 向需要的业务服务注入任务 1 的写入者。`acquisition_diagnostic_id(session_id: str) -> str` 对固定用途前缀和随机会话 UUID 做 SHA-256，取前 32 个十六进制字符。采集 IPC 失败事件补充可枚举 `diagnostic_reason`，保留现有业务错误契约。

- [x] 新增测试 `read_timeout_and_worker_exit_are_distinct`、`recovery_keeps_diagnostic_id` 和 `completion_requires_committed_record`。分别断言超时与进程退出事件码不同，恢复使用相同诊断 ID，提交失败时没有成功保存事件。
- [x] 运行 `uv run --project backend pytest backend/tests/test_diagnostics_events.py -q`，确认新用例先失败。
- [x] 复用 worker 状态管道和后端已有状态提交、回放加载、导出结束节点。设备状态按当前支持的适配器能力记录。采集中断后按已确认事实记录完整保存、部分保存、保存失败或未知，禁止通过重放原始异常补齐信息。启动恢复事件带原诊断 ID。
- [x] 重跑新用例及 `uv run --project backend pytest backend/tests/test_acquisition_worker.py backend/tests/test_acquisition_api.py backend/tests/test_acquisition_records.py backend/tests/test_export_api.py backend/tests/test_export_manager.py -q`。预期采集、回放及导出契约保留。

## 任务 3　提供管理员查询和诊断包接口

**文件**　新增 `backend/src/eeg_backend/api/diagnostics.py`、`backend/src/eeg_backend/application/diagnostics.py`、`backend/tests/test_diagnostics_api.py`。修改 `backend/src/eeg_backend/main.py`、`docs/develop/interface/python-backend.md`。

**接口**　`GET /api/admin/diagnostics/events` 接收 `from`、`to`、可选 `source`、`level`、`page`、`page_size`，时间为带时区的 ISO 8601，区间含开始、不含结束。返回 `items`、`total`、`missing_sources` 和实际日志覆盖范围。`GET /api/admin/diagnostics/bundle` 只接收 `from`、`to`，返回 `application/zip`。ZIP 内含 `events.jsonl` 和 `manifest.json`，后者记录版本、请求范围、实际覆盖范围、受控状态摘要和缺失来源。响应头 `X-EEG-Diagnostics-Missing-Sources` 返回固定来源枚举的逗号列表，供保存后提示。

- [x] 新增测试 `doctor_cannot_query_or_export`、`bundle_keeps_context`、`rotation_and_partial_lines_are_safe`、`bundle_excludes_untrusted_files_and_fields`。覆盖匿名、普通账号、时间边界、同一时间戳的稳定排序、轮转中消失的文件、残缺行、无日志与所有来源不可读的区别，并断言 ZIP 内容。
- [x] 运行 `uv run --project backend pytest backend/tests/test_diagnostics_api.py -q`，确认新用例先失败。
- [x] 复用 `Admin` 权限依赖。只读取固定目录中匹配受管文件名的普通文件，拒绝符号链接和未知字段。按已完成行读取，轮转竞争可重试一次，仍无法读取时按来源报告。列表分页只返回安全摘要；ZIP 重新验证白名单并覆盖时间内全部级别。限制导出并发，清理中断或完成后的临时资源，响应使用 `Cache-Control: no-store`。
- [x] 重跑 API 测试，再跑 `uv run --project backend pytest backend/tests/test_auth.py backend/tests/test_desktop_api.py -q`，预期权限和原有桌面接口通过。

## 任务 4　保存诊断 ZIP 到用户选择的位置

**文件**　新增 `client/diagnostics-save.cjs`、`client/diagnostics-save.test.cjs`。修改 `client/main.cjs`、`client/preload.cjs`、`docs/develop/interface/electron-bridge.md`。

**接口**　`window.eegSystem.saveDiagnosticsBundle({ from, to })` 返回 `{ status: 'saved', filename, missingSources }`、`{ status: 'cancelled' }` 或 `{ status: 'failed', code }`。失败码覆盖未登录、非管理员、忙、生成失败和保存失败。

- [x] 新增测试 `cancel_leaves_no_file`、`failed_write_preserves_existing_file`、`unauthorized_sender_cannot_save` 和 `session_expiry_discards_partial_download`，使用临时目录及注入的保存窗口与会话响应。
- [x] 运行 `node --test client/diagnostics-save.test.cjs`，确认新用例先失败。
- [x] 限制桥接调用来自工作站主窗口同源主框架。通过当前 Electron 会话确认管理员后打开系统保存窗口，由主进程构造固定同源 URL，请求任务 3 接口。渲染进程只传时间范围。下载流先写入目标同目录独占临时文件，完成后再次确认会话有效并按系统选择结果提交；失败或取消清理临时文件。只有提交成功才返回文件名。
- [x] 重跑保存测试与 `npm run test:electron-release`。核对固定版本 API 和桥接参数。 [Electron 保存窗口](https://www.electronjs.org/docs/latest/api/dialog#dialogshowsavedialogwindow-options) · [Electron 会话请求](https://www.electronjs.org/docs/latest/api/session#sesfetchinput-init)

## 任务 5　实现管理后台系统日志页

**文件**　新增 `frontend/src/views/SystemLogsView.vue`、`frontend/src/api/diagnostics.ts`、`frontend/tests/system-logs.spec.ts`。修改 `frontend/src/app/router.ts`、`frontend/src/components/busi/admin/AdminNavigation.vue`、`frontend/src/platform/systemInformation.ts` 和 `docs/UI/ui-tokens.md`。

**接口**　桌面后台路由 `/admin/system-logs`。`diagnosticsApi.events({ from, to, source, level, page, pageSize })` 对接任务 3。导出弹窗调用任务 4 的保存桥接。

- [x] 新增 Playwright 用例 `admin_filters_and_exports_the_time_range`、`log_states_and_save_results_are_distinct` 和 `doctor_cannot_open_system_logs`。覆盖查询、重置、分页、窄窗口、详情、部分来源缺失、取消及失败重试。断言导出只传起止时间，成功提示来自已保存状态。
- [x] 运行 `npm run test:e2e -- frontend/tests/system-logs.spec.ts`，确认用例因路由或页面不存在失败。
- [x] 按设计复用后台导航、`WorkstationHeader`、`AppTable`、`AppDialog` 和现有 Element Plus 控件。默认 24 小时，查询后回到第一页。弹窗带入已提交时段，独立调整起止时间。请求期间提供反馈，过期会话走已有登录恢复流程。记录现有组件及 Token 的使用方式。
- [x] 重跑日志页、三方对接和 UI 规范用例，运行 `npm run build`。浏览器检查宽窄窗口、列表、详情、导出弹窗及错误状态，并按前端交付约定保留实际截图。

## 任务 6　整体验证与交付取件说明

**文件**　修改 `docs/deployment.md` 和 `client/smoke.cjs`，并更新受影响的客户端说明。

- [x] 在隔离数据目录扩展桌面冒烟，从实际后台登录并导出 ZIP，核对文件名、事件、版本和时段。用测试进程分别模拟设备超时与后台异常退出，确认诊断包能区分两类故障并呈现保存结果。
- [x] 文档写明 Windows、macOS 和 `.debug` 日志目录、目录覆盖规则、允许取件的文件、目录不可写时的处理，以及历史 `backend.log` 的处理。
- [x] 运行后端测试和 Ruff、相关前端 E2E、`npm run build`、`npm run test:desktop`、`npm run test:electron-release` 和 `npm test --prefix client`。在 macOS arm64 打包版验证保存链路和强制退出后取件。
- [ ] 在目标 Windows 安装版检查原生保存窗口、目录权限和启动失败取件，并按实际设备及固件组合验证采集中断和保存结果。

## 验证记录

- 日志、采集进程和桌面启动专项 24 项通过。设备无样本超时、保留部分样本后超时、落库失败、恢复关联和启动失败取件均有自动化覆盖。
- 日志页、三方管理和工作站 UI 回归共 20 项通过。前端构建、UI Token 检查、Ruff、桌面和 Electron 打包配置检查通过。
- 源码版及 macOS arm64 打包版冒烟通过。系统保存窗口返回的路径由测试提供，保存桥接、ZIP 落盘和强制终止后台后的取件走实际客户端链路。DMG 校验和通过。
- 后端全量运行结果为 500 项通过、1 项跳过、3 项失败。全量运行期间工作区另有版本元数据变更，3 项失败涉及运行中已加载的旧版本模型与新的 `update_history` 数据。用最新工作区独立复测这 3 项均通过。

- macOS 26.5.1 arm64 打包版原生保存窗口实测通过。选中隔离目录后点击 Cancel，目录保持为空。重新打开后点击 Save，客户端提示保存成功，ZIP 完整性检查和解压通过，读取到 `manifest.json` 和含两个来源共 5 条事件的 `events.jsonl`。
