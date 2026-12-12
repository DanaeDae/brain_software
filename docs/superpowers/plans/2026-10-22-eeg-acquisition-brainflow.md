# EEG Synthetic Acquisition Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 在现有患者与检查配置基础上交付可记录、可实时显示、可异常恢复的模拟脑电采集闭环。

**Architecture:** FastAPI 管理认证、会话和采集进程；独立 Python 进程使用 BrainFlow Synthetic Board，唯一读取循环写入原始记录并分发有界预览。Vue 认证子窗口展示会话及波形；SQLite 保存会话与检查索引，样本保存在版本化文件中。

**Tech Stack:** Python 3.11+、FastAPI、SQLAlchemy、Alembic、BrainFlow、multiprocessing spawn、Vue 3、TypeScript、Canvas、Playwright、PyInstaller。

**Spec:** `docs/superpowers/specs/2026-10-22-eeg-acquisition-brainflow-design.md`。本文仅落实第一期；不实现真实网络设备、回放、EDF/BDF 导出和分析算法。

**执行状态（2026-10-23）：** 任务 1–8 已完成并验证；实际测试合并、环境处理和提交边界见 [实施与验证记录](2026-10-22-eeg-acquisition-progress.md)。本次保持当前目录，未替换现用客户端后台或迁移正式数据库。

## Global Constraints

- 首期设计默认单工作站、单个活动采集任务。
- 模拟数据必须明确标识，不能与真实患者采集记录混淆。
- 矩阵方向固定为“通道 × 样本”。
- 预览路径使用有界队列，默认每 50 ms 推送一次。
- 完整数据块及其索引按至多一秒间隔刷盘。
- 子窗口关闭仅关闭视图，后端继续记录；显式退出应用先正常停止采集。
- 不自动重新开始记录；不能将内部二进制数据命名为 `.edf`。
- 所有结构升级通过 Alembic；保留已有单文件检查的下载与删除行为。
- UI 数值唯一来源为 `frontend/design-tokens.json`；同步规范正文和视觉契约，遵循根目录 AGENTS.md。
- 当前工作区包含既有未提交修改；实施前记录基线，各次提交仅包含本任务变更，不重置或覆盖既有工作。验证使用隔离数据目录，不替换正在运行客户端的 backend。

## Review Focus

1. 开始响应丢失后的重试应返回原会话，不生成第二个进程或记录：任务 4、5。
2. 原始记录重命名后数据库提交失败，重启应恢复一次检查索引：任务 2、4。
3. 登录在采集中到期，记录继续，旧连接失效，同一用户重新登录可恢复：任务 5、7。
4. 患者或方案在准备期间被停用，不能携带过期快照开始：任务 4。
5. Windows 打包子进程遇到中文及空格路径，应正确记录和退出，不递归启动服务器：任务 8。

## 文件与职责

沿用现有 domain/application/infrastructure 分层；采集进程代码放在已有 `acquisition` 目录，不在主进程 API 中实现读取循环。

| 路径（相对仓库根目录） | 职责 |
| --- | --- |
| `backend/src/eeg_backend/domain/acquisition.py` | 会话枚举、描述、批次、命令与错误模型 |
| `backend/src/eeg_backend/infrastructure/devices/brainflow_synthetic.py` | SDK 生命周期与规范化 |
| `backend/src/eeg_backend/acquisition/recording.py` | 文件、块校验、刷盘、恢复 |
| `backend/src/eeg_backend/acquisition/worker.py` | 唯一读取循环、原始写入、有界预览、存活检测 |
| `backend/src/eeg_backend/application/acquisition.py` | 主进程会话管理、进程监督与幂等 |
| `backend/src/eeg_backend/api/acquisition.py` | HTTP/WS 接口与访问检查 |
| `frontend/src/types/acquisition.ts`、`frontend/src/api/acquisition.ts` | 客户端协议模型与请求 |
| `frontend/src/stores/useAcquisition.ts` | 会话恢复、预览订阅和重连 |
| `frontend/src/views/AcquisitionWindowView.vue` | 采集子窗口内容 |
| `frontend/src/waveform/previewBuffer.ts`、`frontend/src/components/acquisition/EegWaveform.vue` | 有界显示缓冲与 Canvas 绘制 |

## Task 1: 统一数据模型与模拟适配器

**Files:** 创建 `backend/src/eeg_backend/domain/acquisition.py`、`backend/src/eeg_backend/infrastructure/devices/brainflow_synthetic.py`、`backend/tests/test_acquisition_adapter.py`；修改 `backend/pyproject.toml`、`backend/uv.lock`、`backend/src/eeg_backend/infrastructure/devices/README.md`。

**Interfaces:** 定义 `SessionState`（设计中的八个状态）、`ChannelDescription(id,name,signal_type,unit)`、`DeviceDescriptor(schema_version,source_type,device_identity,channels,sample_rate_hz,timestamp_source,capabilities)`、`SampleBatch(session_id,batch_sequence,first_sample_index,sample_count,timestamps,eeg,markers,gaps)`、`AcquisitionError(code,message)`。模型使用 Pydantic；`eeg` 为 `list[list[float]]`。`BrainFlowSyntheticAdapter.prepare(config: dict) -> DeviceDescriptor`、`start() -> None`、`read_batch() -> SampleBatch | None`、`insert_marker(value: float) -> None`、`stop() -> None`、`release() -> None`；构造函数接收 `session_id: str`。时间戳来源设为 SDK 主机来源，不标记硬件时钟。

- [x] 写失败测试：`test_batch_rejects_mismatched_dimensions`、`test_batch_rejects_non_finite_values`，分别断言维度错误和 NaN 引发验证错误；`test_adapter_uses_descriptor_rows` 用替身矩阵验证仅返回 EEG 行，`test_adapter_has_one_draining_reader` 断言每次读取仅调用一次 `get_board_data`，`test_release_after_prepare_failure` 验证释放路径。
- [x] 运行 `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_acquisition_adapter.py -q`，确认因缺少接口失败。
- [x] 实现上述模型及适配器；查验当前官方 BrainFlow 发布与 Windows wheel，选定一个能通过真实 Synthetic 冒烟的精确版本再锁定。不得盲写版本或顺带升级其他依赖。可注入 BoardShim 工厂供测试使用；真实 SDK 测试必须另标记，不能全部用替身宣称兼容。
- [x] 重跑上述测试，并实际完成一次 prepare/start/read/stop/release，断言 `source_type == "synthetic"`、`sample_count > 0` 且通道数与描述一致。
- [x] 仅提交本任务列出的变更，提交信息 `feat: add synthetic acquisition adapter`。

## Task 2: 可校验的原始文件与恢复

**Files:** 创建 `backend/src/eeg_backend/acquisition/recording.py`、`backend/tests/test_acquisition_recording.py`。

**Interfaces:** `RecordingWriter(root: Path, session_id: str, descriptor: DeviceDescriptor, snapshot: dict)`；`append(batch: SampleBatch) -> None`、`flush() -> None`、`finalize() -> RecordingSummary`、`abort(reason: str) -> None`。`RecordingSummary` 定义 `session_id,path,sample_count,duration_seconds,size_bytes,source_type`；`recover_recording(path: Path) -> RecoveryResult` 返回 `session_id,state,valid_sample_count,summary,error_code`，完成记录才包含 summary。

- [x] 写失败测试：`test_roundtrip_channel_order_and_units` 断言两个通道不同样本序列解码后逐值一致；`test_partial_tail_is_not_counted` 截断最后一个块断言仅恢复前一完整块；`test_checksum_mismatch_rejected`、`test_finalize_is_recoverable_before_db_commit`、`test_fsync_interval_at_most_one_second` 验证校验、完成目录识别及注入时钟下的刷盘间隔。
- [x] 运行 `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_acquisition_recording.py -q`，确认失败。
- [x] 实现设计中的六类文件；使用样本优先、通道交织的 `<f8` 写入顺序，清单记录这一顺序。目录由服务端 session ID 生成；不可使用患者姓名作为路径。完整块写数据后写块索引，刷盘含数据、事件及索引；最终 manifest 使用同目录临时文件替换。按规范保留未知丢样数量，不补写样本。
- [x] 重跑测试并增加 `test_zero_samples_not_completed`、`test_disk_write_error_keeps_diagnostic`，全部通过；恢复不得凭文件名直接认定有效。
- [x] 提交 `feat: persist verifiable acquisition recordings`，仅包含该任务文件。

## Task 3: 独立进程、背压和停止

**Files:** 创建 `backend/src/eeg_backend/acquisition/worker.py`、`backend/tests/test_acquisition_worker.py`；修改 `backend/src/eeg_backend/acquisition/README.md`。

**Interfaces:** `worker_main(config: WorkerConfig, commands: Connection, events: Connection, preview: Queue) -> None` 为可导入的顶层函数；`WorkerConfig(session_id,recording_root,adapter_config,parent_pid)`。命令为 `start/stop/marker`，事件为 `ready/recording/completed/cancelled/failed`，每条含 session ID，完成含 `RecordingSummary`。停止超时由监督器处理；工作进程定期检测父进程通信端断开。

- [x] 写失败测试：`test_preview_overflow_preserves_raw_samples` 令预览队列容量为 1，断言原始样本数量不变且预览跳过计数增加；`test_parent_disconnect_terminates_worker`、`test_stop_drains_read_batches`、`test_read_overrun_fails_instead_of_reporting_healthy` 验证孤儿进程、停止与过载。
- [x] 运行 `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_acquisition_worker.py -q`，确认失败。
- [x] 用 spawn 实现唯一读取循环，原始写入与预览分发同一消费者；预览队列满时覆盖旧预览。50 ms 默认推送、原始块至多一秒刷盘；所有失败路径执行 stop/release，向主进程返回稳定错误码，禁止在模块导入时派生进程。
- [x] 重跑测试并用真实 Synthetic 子进程记录 3 秒，断言可完成且进程已退出；超时测试必须清理自己启动的进程。
- [x] 提交 `feat: run acquisition in supervised worker`。

## Task 4: 会话持久化、配置冻结与索引

**Files:** 创建 `backend/src/eeg_backend/application/acquisition.py`、`backend/src/eeg_backend/infrastructure/persistence/migrations/versions/0007_acquisition_sessions.py`、`backend/tests/test_acquisition_sessions.py`、`backend/tests/test_acquisition_migrations.py`；修改 `backend/src/eeg_backend/infrastructure/persistence/models.py`、`backend/src/eeg_backend/application/examination_configuration.py`。实施前确认迁移 head 仍为 0006，若已有新迁移则顺延编号并保持单 head。

**Interfaces:** `AcquisitionManager(engine, settings, worker_factory)`；`prepare(user_id: int, request: PrepareSessionInput) -> SessionView`、`get(user_id: int, session_id: str) -> SessionView`、`active(user_id: int) -> SessionView | None`、`start(user_id: int, session_id: str) -> SessionView`、`stop(user_id: int, session_id: str) -> SessionView`、`marker(user_id: int, session_id: str, value: float) -> None`、`recover() -> None`、`shutdown() -> None`。在 domain/acquisition.py 定义 `PrepareSessionInput(patient_id: str, device_id: int, work_scheme_id: int, request_key: str)`；request_key 使用 UUID，患者 ID 沿用现有字符串标识。新增 `SessionView` 包含状态、描述、快照、计数、错误和记录来源。

- [x] 写失败测试：`test_concurrent_prepare_reserves_single_slot`、`test_prepare_retry_returns_same_session`、`test_duplicate_start_spawns_once`、`test_disabled_configuration_during_prepare_rejected`、`test_completed_file_without_index_recovers_once`、`test_restart_marks_running_session_interrupted`；断言全局仅一个活动名额、请求幂等、重新校验配置、唯一检查索引及不自动续采。
- [x] 运行 `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_acquisition_sessions.py backend/tests/test_acquisition_migrations.py -q`，确认失败。
- [x] 建会话表：ID、owner、patient、设备/方案、请求键、状态、快照、记录相对位置、样本数、错误和时间；以事务及部分唯一索引约束全局活动名额，用户与请求键联合唯一。检查新增 nullable 的会话关联且唯一，新增 source_type 默认 legacy 兼容旧记录。读取实际描述后再冻结配置，准备成功后不能再次修改快照。
- [x] 实现 manager 监督与启动恢复；不能跨进程共享 SQLAlchemy Session。文件完成先于检查/会话完成事务；恢复以 session ID 唯一关联。零样本不生成检查，正数秒时长向上取整。持有活动会话时禁止删除对应患者及当前记录，避免外键与文件竞态。
- [x] 首期仅对 `device_type == "brainflow_synthetic"` 的设备配置开放适配，IP 留空；其他类型返回 `unsupported_adapter`，不能将真实设备配置偷偷替换成模拟信号。使用现有设备新增入口创建此配置，不自动写入患者数据。真实网络连接参数字段留到真实适配期扩展。
- [x] 重跑测试，迁移测试从既有 0006 数据升级并确认旧检查可读；加 `test_cancel_ready_releases_slot`、`test_patient_delete_during_acquisition_conflicts`。
- [x] 提交 `feat: persist and recover acquisition sessions`。

## Task 5: HTTP、WebSocket 和登录生命周期

**Files:** 创建 `backend/src/eeg_backend/api/acquisition.py`、`backend/tests/test_acquisition_api.py`；修改 `backend/src/eeg_backend/main.py`、`backend/src/eeg_backend/api/auth.py`。

**Interfaces:** 按设计第 10 节实现全部接口。WS 消息固定 `schema_version: 1`、`session_id`、`type`、`payload`，type 为 `descriptor/state/preview/quality/error`。预览 payload 复用 SampleBatch 并增加 `preview_skipped_batches`；状态通过 SessionView 返回。WS 不接收采集控制命令。

- [x] 写失败测试：`test_anonymous_and_foreign_user_denied`、`test_websocket_rejects_foreign_origin`、`test_start_retry_after_lost_response_uses_same_worker`、`test_logout_conflicts_while_active`、`test_expired_cookie_disconnects_preview_without_stopping_recording`、`test_reauthentication_recovers_owned_session`。断言非法登录 401、越权 403、状态冲突 409，WS 在接受前拒绝或连接后以 1008 关闭；错误码稳定。
- [x] 运行 `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_acquisition_api.py -q`，确认失败。
- [x] 注册 manager 于 FastAPI lifespan，启动恢复、退出 shutdown。复用现有 cookie 和修改请求校验；为 WS 独立校验 Origin/用户/会话，连接中最多每秒重查认证并在到期或撤销后关闭。对未终态会话阻止主动 logout；允许原用户重新认证，其他用户不能接管。WebSocket 不在 URL 带令牌。
- [x] 重跑测试及 `backend/tests/test_auth.py`、`backend/tests/test_desktop_api.py`，确认既有登录与服务管理行为通过。
- [x] 提交 `feat: expose authenticated acquisition control and preview`。

## Task 6: 历史记录下载、删除与来源

**Files:** 修改 `backend/src/eeg_backend/application/patients.py`、`backend/src/eeg_backend/api/patients.py`、`backend/src/eeg_backend/domain/patients.py`、`frontend/src/types/patients.ts`、`frontend/src/views/DataManagementView.vue`；创建 `backend/tests/test_acquisition_records.py`，补充 `frontend/tests/acquisition.spec.ts` 的来源显示用例。

**Interfaces:** 扩展记录 DTO `source_type: "legacy" | "synthetic" | "device"`。新增存储访问辅助函数到 `backend/src/eeg_backend/acquisition/recording.py`：`export_recording(path: Path, destination: Path) -> Path`；下载目录记录为 `.eegrecord.zip`，临时压缩包在响应完成或断开后清理。旧单文件继续使用原下载路径。

- [x] 写失败测试：`test_download_archive_matches_manifest`、`test_legacy_download_unchanged`、`test_delete_directory_record_is_scoped`、`test_archive_download_disconnect_cleans_temp_file`；前端断言模拟记录可见“模拟采集”。
- [x] 运行 `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_acquisition_records.py -q`，确认失败。
- [x] 实现受控目录校验、下载与删除；拒绝路径穿越和符号链接越界，压缩不包含无关患者文件。目录记录大小用正式文件总字节数；索引失败时不删除可恢复文件。历史列表只显示完成会话生成的检查。
- [x] 重跑新增测试及 `backend/tests/test_patients.py`；前端用例在任务 7 一并完成实际浏览器验证。
- [x] 提交 `feat: manage synthetic acquisition records`。

## Task 7: 采集窗口与实时波形

**Files:** 创建文件映射中的四组前端文件及 `frontend/src/components/acquisition/AcquisitionControls.vue`、`frontend/tests/acquisition.spec.ts`；修改 `frontend/src/windows/registry.js`、`frontend/src/views/WorkstationView.vue`、`frontend/src/components/examinations/DeviceDialog.vue`、`frontend/src/stores/auth.ts`、`frontend/src/platform/windows.js`、`frontend/src/platform/windows.d.ts`、`docs/UI/ui-tokens.md`。同步各文件现有类型声明；确需新数值时才改 Token JSON 并执行 ui:sync。

**Interfaces:** `acquisitionApi.prepare/start/stop/active/get/marker` 对应任务 5；`useAcquisition()` 暴露 `session,descriptor,preview,error,prepare,start,stop,reconnect,dispose`。`PreviewBuffer.append(batch): void`、`visible(seconds: number): SampleBatch[]`、`clear(): void`，只缓存最近 10 秒。新增认证窗口 key `acquisition`、path `/acquisition`、动态标题参数；窗口通过 active 接口恢复，不在路由携带患者明文或认证令牌。

- [x] 先写 Playwright 用例：`prepare and record synthetic examination`、`closing view keeps recording and reopening restores it`、`expired login reconnects without a second recording`、`slow preview shows skipped frames separately`、`narrow window preserves controls and synthetic label`。断言开始/停止有清晰反馈、关闭提示说明继续记录、标题可定制且无主导航/时间/服务图标；360px 宽与长通道名称不遮挡停止按钮。
- [x] 运行 `npm run test:e2e --workspace frontend -- tests/acquisition.spec.ts`，确认缺少页面或行为而失败。浏览器依赖沿用本机 Chrome/项目既有配置，测试数据与服务使用隔离环境。
- [x] 实现前端状态和 Canvas 波形；准备期不预览，正式记录中滚动显示最近 10 秒；可视化降采样仅影响绘制，显示预览跳过与原始缺口两个指标。能力不支持的阻抗等按钮不伪装成可用。取消订阅清理计时器和 Canvas 动画。
- [x] 设备新增入口明确提供“BrainFlow 模拟设备”，保存 `brainflow_synthetic` 类型；主界面开始采集使用已选患者、设备、工作方案，准备后打开子窗口。未选择配置时提示补齐，真实设备类型显示尚未支持，不自动降级模拟采集。
- [x] 实现关闭、重开与退出流程：子窗口关闭保持记录，主窗口显式退出先请求 stop 并等完成；失败保留窗口并给出错误；强制退出依赖后端恢复。主窗口托盘隐藏不触发 stop。后端 logout 冲突需中文提示。核验实际 DragonDesk 关闭回调能力，若不能拦截原生退出，停止并报告限制，不宣称正常退出保证已完成。
- [x] 运行 `npm run ui:check`、`npm run build --workspace frontend` 和全量 `npm run test:e2e`；检查独立子窗口、Teleport 关闭提示、窄视口、长内容及登录恢复。出现基线故障需记录归属，不能删测掩盖。
- [x] 提交 `feat: add reusable synthetic acquisition window`，包含规范及契约测试变更。

## Task 8: 打包与端到端交付验证

**Files:** 修改 `backend/packaging/eeg-backend.spec`、`backend/packaging/entrypoint.py`、`scripts/smoke_desktop.py` 和三个模块 README；创建 `backend/tests/test_acquisition_packaging.py`、`scripts/smoke_acquisition.py`；根据实际构建记录更新 `docs/development-runtime.md`。

**Interfaces:** `scripts/smoke_acquisition.py --backend-exe <path> --data-dir <isolated-path>`：启动隔离服务，认证、准备、记录、停止、下载并校验归档，关闭后检查无子进程残留；退出码 0 表示全部通过，失败非零并输出阶段错误，不输出认证凭据。

- [x] 写失败检查：`test_packaging_includes_brainflow_native_libraries` 校验 BrainFlow 对应本机运行库收集；在中文及空格隔离路径执行 EXE 冒烟，明确断言只存在一个 HTTP 服务进程、结束无采集进程残留。
- [x] 构建前验证当前版本实际 SDK 库位置，加入所需动态库和数据收集，确保入口 `freeze_support()` 在服务启动前运行；不复制整套开发环境、不把测试数据打包。
- [x] 运行 `backend/.venv/Scripts/python.exe -m pytest backend/tests -q`、`npm run lint:backend`、`npm run ui:check`、`npm run build`、`npm run test:windows`、`npm run test:desktop`、全量 `npm run test:e2e`。仅在同一修改已验证且无新变更时复用任务 7 的全量浏览器结果；不并行启动占用相同端口的测试服务。
- [x] 运行 `backend/.venv/Scripts/python.exe -m PyInstaller --noconfirm --clean --distpath .runtime-tools/acquisition-dist --workpath .runtime-tools/acquisition-build backend/packaging/eeg-backend.spec`，再运行 `scripts/smoke_acquisition.py` 对新 EXE 验证；现有客户端目录与用户数据库不动。
- [x] 执行 30 分钟模拟记录、断开预览重连及进程强制终止恢复测试；检查样本数、校验、内存是否有持续增长及无自动续采。报告实测通道数、采样率和内存数据，不把该结果等同临床或无线链路验证。
- [x] 更新运行文档，说明已实现能力、模拟数据标识、文件格式和恢复限制；提交 `build: verify packaged synthetic acquisition lifecycle`。执行完整变更审查，确认实际结果后再报告交付。

## 计划自检与交付边界

设计的数据模型/适配由任务 1 覆盖，文件和恢复由 2/4 覆盖，唯一读取与背压由 3 覆盖，权限与生命周期由 4/5/7 覆盖，历史记录由 6 覆盖，UI 和打包验收由 7/8 覆盖。真实设备协议表仅为后续输入，本期不开发对应网络适配器。

开始任务 1 前应记录现有测试基线和工具可用性，不能将未运行的验证写成通过。所有任务中的提交均应选择明确文件和本次差异；对当前已有修改的文件需保留此前内容，避免将无关历史工作纳入采集功能提交。

本计划待用户审阅及选择执行方式；目前没有安装 BrainFlow、运行迁移或修改产品代码。
