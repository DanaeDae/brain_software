# EDF / BDF Export Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 点击完成检查的下载入口，可选择 EDF 或 BDF，生成保留样本数、幅值单位和事件标记的标准文件。

**Architecture:** 现有内部原始目录保持不变；独立 spawn 进程分块校验、量化、写入和读回，FastAPI 管理有界导出任务与受保护下载，Vue 共享弹窗选择格式并轮询进度。不新增数据库表，不改既有原文件/ZIP 下载接口。

**Tech Stack:** Python 3.12、NumPy、pyEDFlib 候选 0.1.42、FastAPI、multiprocessing spawn、Vue 3、TypeScript、Playwright、PyInstaller；edfio 仅作独立读取测试依赖。

**Spec:** `docs/superpowers/specs/2026-10-23-edf-bdf-export-design.md`（已确认）。

## Global Constraints

- 当前会话、当前目录执行；保留所有既有未提交改动，只提交可分离的本任务文件/hunk。正式客户端、数据库和 records 不作为测试对象；不因测试停掉正在进行的采集。
- 默认 EDF，实际 EDF+ / BDF+，分别 signed 16 / 24 bit，单位 uV 对应内部 µV；保留原始 float64，不过滤、重参考或重采样。
- 只转换完成且校验有效的内部采集目录；旧单文件沿用原下载；中断、损坏、已删除、已报告 gap 的源不可导出。
- 样本数 N 取清单而非向上取整的检查时长；250 Hz 使用 gcd(N,fs) 个样本/数据记录，保证无静默补零或截断。
- 数据工作块目标约 1 MiB；manifest/events 各最多 16 MiB，输出注释最多 100,000 条、UTF-8 合计 4 MiB；每条最多 40 字节，含分段前缀。
- 全局一个转换任务、无排队；名额保留起 15 分钟超时；结果保留 15 分钟、最多 10 项、目录总量不超 2 GiB；预留 256 MiB 磁盘空间；下载租约期间不删除结果。
- 元信息、数据路径不发给未授权用户；随机目录在 data/exports 下；清理只作用于已核实的 exports 子目录，永不删除 records。
- UI 使用现有 Token，正文及业务文字至少 14px；改交互同步规范、组件与视觉契约，交付运行 ui:check、build、全量前端 E2E。
- 保留下载后桌面连接修复。原始 SDK 时间戳逐点抖动不宣称可在标准格式完整保留；无硬件计数能力不报告为零丢样。

## Review Focus

1. 短记录、非整秒和质数样本量不能被库补零；实际读取的 N、fs、时长均正确：任务 1/2。
2. 写入接口成功但中文或大量注释被原生库截断，必须在预检/读回发现：任务 2。
3. 创建响应丢失重试、请求键复用不同格式、取消与完成同时发生，不得启动第二进程或发布取消结果：任务 4/5。
4. 转换中删除记录、权限变化或下载中结果到期，不泄露文件、不截断已授权响应：任务 4/5。
5. 写入/读回时父进程退出或打包运行，不留孤儿进程，不递归启动 HTTP 服务：任务 3/7。

## 文件与接口地图

| 文件 | 职责 |
| --- | --- |
| backend/src/eeg_backend/domain/exports.py | 请求、源快照、结果、进度、限制和稳定错误模型 |
| backend/src/eeg_backend/exports/layout.py | 数据记录布局、头范围和数字量化 |
| backend/src/eeg_backend/exports/annotations.py | 有界元信息/标记编码、UTF-8 分段、注释容量 |
| backend/src/eeg_backend/exports/reader.py | 原始目录校验、有界块读取、源指纹 |
| backend/src/eeg_backend/exports/writer.py | pyEDFlib 分块数字写入及读回核验 |
| backend/src/eeg_backend/exports/worker.py | spawn 入口、控制管道、进度与异常清理 |
| backend/src/eeg_backend/application/exports.py | 权限、幂等、监督、配额、TTL、租约 |
| backend/src/eeg_backend/api/exports.py | 创建/查询/取消任务与受保护下载 |
| frontend/src/{types,api}/exports.ts | 前后端协议 |
| frontend/src/stores/useRecordExport.ts | 任务提交、轮询、取消、下载生命周期 |
| frontend/src/components/patients/RecordExportDialog.vue | 两入口共享选择/进度弹窗 |
| scripts/smoke_export.py | 新 EXE 隔离验收及现有合成长测记录导出 |

## Task 1: 布局、量化和协议边界

**Files:** 创建 domain/exports.py、exports/__init__.py、exports/layout.py、tests/test_export_layout.py（均位于 backend 对应目录）。

**Interfaces:** `ExportFormat` 为 edf/bdf；`ExportRequest(format,request_key:UUID)`；`ExportSource(record_id:int,patient_id:str,session_id:str,recording_dir:Path,patient:dict,device:dict,source_type:str)`；`ExportLimits` 取 Global Constraints；`ExportError(code,message,status=409)`。`RecordLayout(samples_per_record:int,record_duration:float,record_count:int)`；`ChannelScale(physical_min,physical_max,digital_min,digital_max)`；`choose_layout(n:int,fs:int)->RecordLayout`、`choose_scale(lo:float,hi:float,format:ExportFormat)->ChannelScale`、`quantize(values:ndarray,scale:ChannelScale)->ndarray[int32]`。

- [ ] 写失败测试，包括：
```python
@pytest.mark.parametrize('n', [1, 249, 250, 251, 449935])
def test_layout_preserves_every_sample(n):
    r = choose_layout(n, 250)
    assert r.samples_per_record * r.record_count == n
    assert r.record_duration * 250 == r.samples_per_record
    assert 0.001 <= r.record_duration <= 60
    assert len(str(r.record_duration)) <= 8
```
  增加 test_constant_channel_has_nonzero_range、test_edf_and_bdf_signed_bounds、test_physical_roundtrip_within_half_step、test_nonfinite_and_unrepresentable_range_rejected、test_unsupported_record_duration_is_explicit；断言头范围 ≤8 ASCII 字节且覆盖输入、数字值不越界、误差 ≤0.5q+浮点容差，非法输入为稳定错误码。
- [ ] 运行 `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_export_layout.py -q`，预期因缺模块/接口 FAIL。
- [ ] 实现以上接口；使用整数/有理数验证数据记录参数可表达，再转换为库所需浮点；当前 250 Hz 的 gcd 算法不改变 N。不得依赖库裁剪。
- [ ] 重跑同命令，预期全部 PASS。
- [ ] 仅提交本任务文件，提交信息 `feat: define bounded EDF and BDF export layout`。

## Task 2: 分块读取、注释与标准写入

**Files:** 创建 exports/reader.py、annotations.py、writer.py；tests/export_support.py、test_export_writer.py、test_export_annotations.py；修改 backend/pyproject.toml、backend/uv.lock、exports/README.md。

**Interfaces:** 消费任务 1 类型。`inspect_record(source,limits,report,cancelled)->RecordScan` 含 descriptor、N、首时间、源指纹、逐通道范围及有界原始事件/标记请求；`iter_signal_blocks(scan,block_bytes=1048576)->Iterator[ndarray]`；`encode_annotations(source,scan,limits)->list[ExportAnnotation(onset:float,duration:float,text:str)]`；`convert_record(source:ExportSource,format:ExportFormat,output:Path,*,limits,report:Callable[[str,float],None],cancelled:Callable[[],bool])->ExportFile(path:Path,filename:str,size_bytes:int,sample_count:int,sample_rate:int,channel_count:int)`。report 的数值为当前阶段内 0..1；取消抛 ExportCancelled。测试 helper `make_record(root,n,fs=250,markers=(),patient=None)->ExportSource` 用真实 RecordingWriter 生成两路不同波形，时间戳从 1792710000.123456 开始按 i/fs 增长，不依赖 SDK。

- [ ] 写失败测试 test_edf_and_bdf_roundtrip、test_nonsecond_tail_has_exact_samples（参数取任务 1 的 N）、test_cross_block_channel_order、test_source_hash_mismatch、test_reported_gap_rejected、test_source_changed_before_publish、test_units_and_subsecond_start。断言 pyEDFlib 与 edfio 独立读取 N/fs/各通道数字值、物理误差、UTC+08 亚秒起点；源文件摘要前后一致。
```python
@pytest.mark.parametrize('fmt', ['edf', 'bdf'])
def test_nonsecond_tail_has_exact_samples(tmp_path, fmt):
    source = make_record(tmp_path / 'source', 251)
    result = convert_record(source, fmt, tmp_path / f'result.{fmt}',
        limits=ExportLimits(), report=lambda *_: None, cancelled=lambda: False)
    with pyedflib.EdfReader(str(result.path)) as reader:
        assert reader.getNSamples().tolist() == [251, 251]
        assert reader.getSampleFrequencies().tolist() == [250, 250]
        assert reader.file_duration == pytest.approx(251 / 250)
```
- [ ] 写 test_utf8_annotations_roundtrip、test_unlocated_request_is_metadata、test_annotations_exactly_40_bytes、test_dense_annotations_in_short_record、test_manifest_and_annotation_limits；断言每段 ≤40 字节、重组还原原文、末样本标记不越界、未定位请求不被当作起点触发、容量不足是 annotation_capacity，非静默丢失。
- [ ] 运行 `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_export_writer.py backend/tests/test_export_annotations.py -q`，预期新接口缺失 FAIL。
- [ ] 隔离 venv 检查候选 pyEDFlib 0.1.42 与当前 Python/NumPy ABI；实际写/读两格式短尾和中文注释，验证成功再精确锁生产依赖；edfio 仅加入 dev。使用既有镜像并保留原有依赖版本，sync 用 --inexact。若候选失败，记录真实报错和换版本理由，不在未验证状态继续。
- [ ] 实现读取和注释：先按 stat 检查 JSON/事件限额，再解析/流式计数；拒绝源逃逸和符号链接。采集设备取快照、患者信息取当前档案并写 export-time 元信息。中文头用 ASCII 标识和 UTF-8 注释映射，模拟头/起始注释含 SYNTHETIC。结构化注释 payload 为紧凑 JSON（UTF-8、保留中文、转义控制字符），分段协议固定 `kind + 六位id + ':' + 六位part + '/' + 六位total + ':' + payload`，kind 为 M/E/R（元信息/已定位标记详细数据/未定位请求），22 字节前缀计入上限，UTF-8 payload ≤18 字节；分段保持相同 onset，编号从 1 起。每个已定位标记另外写可读的 `MARKER=<数值repr>` 注释，未定位请求不写该事件；所有条目计入总容量。按分段后容量保守配置注释通道，最多 64，所有完整语义读回比较。
- [ ] 实现 convert_record：分块扫描后按 Task 1 量化数字写入，跨块保持目标数据记录顺序；临时 .partial 关闭后分块逐值读回，只有核验成功才原子发布。显式检查写入返回值，最后比较源身份/大小/时间指纹。校验阶段也定期检查取消，不吞掉原始错误；失败只清理派生文件。
- [ ] 重跑上述测试及 `uv lock --project backend --check --offline`，预期 PASS；检查 pyproject/lock 无无关升级。提交 `feat: stream verified EDF and BDF files from internal records`。

## Task 3: Windows spawn 导出进程

**Files:** 创建 exports/worker.py、tests/test_export_worker.py。

**Interfaces:** 消费 convert_record。`ExportWorkerConfig(job_id:str,source:ExportSource,format:ExportFormat,destination:Path,limits:ExportLimits)`；顶层 `export_worker_main(config,commands:Connection,events:Connection)->None`。事件为 progress(stage,progress)、ready(file 的 JSON)、failed(code,message)、cancelled；控制为 cancel；父管道 EOF 即退出。生产 worker 不持有 SQLAlchemy Session。

- [ ] 写失败测试 test_worker_writes_both_formats、test_cancel_during_scan_and_verify、test_parent_disconnect_exits、test_no_recursive_server_spawn、test_disk_error_removes_only_derived_file。真实 spawn 验证结果可读、取消/EOF 在 5 秒内退出、源文件摘要不变，异常不伪装 ready。
- [ ] 运行 `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_export_worker.py -q`，预期缺入口 FAIL。
- [ ] 实现入口与有限频率进度（最多每秒 10 次）；将阶段进度映射为整体进度：validating 0..0.2、scanning 0.2..0.4、writing 0.4..0.85、verifying 0.85..1。每个块/记录写入批次检查控制；必要时批量处理记录但不跳过取消检查。异常归一化、finally 关闭库/管道，取消或父进程断开清理该任务临时文件。不得模块导入时启动进程。
- [ ] 重跑同命令，预期 PASS。提交 `feat: isolate and cancel export worker processes`。

## Task 4: 任务管理、权限和有界缓存

**Files:** 创建 application/exports.py、tests/test_export_manager.py；扩展 domain/exports.py 的 ExportJobView。

**Interfaces:** `ExportManager(engine,settings,*,limits=ExportLimits(),clock=time.monotonic)`；`create(owner_id:int,patient_id:str,record_id:int,values:ExportRequest)->ExportJobView`、`get(owner_id,job_id)`、`cancel(owner_id,job_id)`、`acquire_download(owner_id,job_id)->DownloadLease(path,filename,release())`、`cleanup()`、`shutdown()`。JobView 只含 job_id、format、record_id、state、stage、progress、filename、estimated_bytes、size_bytes、warnings、error，不输出路径/患者隐私。state 使用设计全部 7 值；stage 为 4 个运行阶段或 None。

- [ ] 写失败测试 test_same_request_spawns_once、test_request_key_different_format_conflicts、test_single_global_slot、test_cancel_ready_race_has_single_terminal_state、test_delete_during_conversion_discards_result、test_foreign_owner_denied、test_timeout_from_reservation、test_disk_and_2gib_quota、test_ttl_does_not_delete_download_lease、test_restart_forgets_jobs_and_cleans_only_exports。注入时钟避免真实等待 15 分钟；并发测试用屏障覆盖竞态，断言进程数为 1、源目录与数据库业务行不变。
- [ ] 运行 `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_export_manager.py -q`，预期缺 manager FAIL。
- [ ] 实现 manager：线程锁下保留名额、owner/request_key 参数指纹，线程监督 IPC 与进程状态，每次 DB 操作新建 Session。校验记录来源/所有者及逻辑删除状态；发布 ready 前再查。配额检查包含预计占用、实际写入增长和未释放租约，不能仅启动前检查。重启只清理受控 exports 子目录，失败/超时/取消等候进程退出，shutdown 有限等待并回收，绝不触及 records。
- [ ] 重跑同命令，预期 PASS。提交 `feat: supervise authorized export jobs and result leases`。

## Task 5: HTTP 与生命周期集成

**Files:** 创建 api/exports.py、tests/test_export_api.py；修改 main.py；保留 api/patients.py 原下载契约。

**Interfaces:** 消费 Task 4；注册 POST `/api/patients/{patient_id}/records/{record_id}/exports`、GET/DELETE `/api/exports/{job_id}`、GET `/api/exports/{job_id}/download`，导出请求格式非法为 422，冲突为 409，匿名为 401，越权为 403，失效为 404，创建为 202。下载用 FileResponse 派生响应 finally 释放租约；不在首次下载后删除结果。

- [ ] 写失败测试 test_anonymous_foreign_owner_origin_denied、test_create_retry_after_lost_response、test_status_has_no_local_path、test_deleted_record_cannot_download、test_lease_released_after_disconnect、test_ready_can_download_twice、test_expired_login_cannot_fetch_result、test_existing_zip_and_legacy_unchanged、test_health_without_schema_still_503。真实受控响应断开断言 finally release，不只手工调用 cleanup。
- [ ] 运行 `backend/.venv/Scripts/python.exe -m pytest backend/tests/test_export_api.py -q`，预期新路由缺失 FAIL。
- [ ] 注册 ExportError handler、manager lifespan 启动清理和退出回收，沿用 require_user 与修改请求边界。格式校验失败局部返回 422/invalid_format，不改变其他路由验证契约。数据库未初始化时不能让导出初始化破坏既有 health 503，未登录请求不启动任务。DownloadLease 取得前重新校验授权与记录状态；若记录已删除，禁止新的下载，已经取得的授权响应允许完成直到释放租约。
- [ ] 重跑上述测试和 `backend/tests/test_acquisition_api.py backend/tests/test_acquisition_records.py backend/tests/test_patients.py backend/tests/test_auth.py`，预期 PASS。提交 `feat: expose authenticated EDF and BDF export endpoints`。

## Task 6: 共享格式选择弹窗与两个下载入口

**Files:** 创建 frontend/src/types/exports.ts、api/exports.ts、stores/useRecordExport.ts、components/patients/RecordExportDialog.vue、frontend/tests/record-export.spec.ts；修改 WorkstationView.vue、DataManagementView.vue 和 UI 规范正文；需要时调整 usePatients.ts，保留旧下载行为。

**Interfaces:** ExportApi create(patientId,recordId,{format,request_key})/get(jobId)/cancel(jobId)，downloadUrl(jobId)；`useRecordExport()->{view,error,busy,start(patientId,record,format),cancel(),download(),dispose()}`。组件 props patientId、record、close 事件，内部类型与 JobView 同名；非内部 source_type 走原下载。UI 下载使用附件链接，不将文件读成浏览器大 Blob。

- [ ] 写失败 Playwright 用例：internal record opens format dialog from both lists（默认 EDF，两入口同文案）；export BDF downloads .bdf and preserves window controls；cancel pending export keeps source and dismisses；failed export retries with new key；narrow Teleport keeps options/actions reachable；legacy download remains direct。mock 仅用于稳定失败/慢进度和边界，至少一个用例使用真实后端两格式转换、轮询、下载并核对文件头/扩展名。
- [ ] 运行 `npm run test:e2e --workspace frontend -- tests/record-export.spec.ts`（指定本机 EEG_BROWSER_EXECUTABLE，隔离端口 8001/5174），预期缺弹窗/行为 FAIL。
- [ ] 实现上述前端模块与共享弹窗；1 秒轮询，有网络失败重试、明确失效提示，重复提交复用请求键。开始新任务才生成新键；主动取消/切换视图清理计时器、取消任务，防止旧响应覆盖新任务。运行态显示阶段和进度，关闭执行取消；ready 自动发起一次下载，支持再次下载，提示不声称落盘。可用内部记录进弹窗、旧记录保持原 HEAD/附件下载和错误提示，表格不误触行选择。
- [ ] 同步 UI 规范当前行为与视觉契约，使用现有 Token，不手改生成区。运行 `npm run ui:check`、`npm run build`、`npm run test:windows`、全量 `npm run test:e2e`；预期全部 PASS，覆盖既有下载后窗口连接、子窗口、登录和窄视口回归。提交 `feat: select EDF or BDF from shared record export dialog`，只 stage 本任务 hunk。

## Task 7: 冻结包、长记录和完整交付

**Files:** 修改 backend/packaging/eeg-backend.spec、scripts/smoke_export.py（新建）、exports/README.md、docs/acquisition-runtime.md；创建 tests/test_export_packaging.py（backend 下）与实施进度报告。

**Interfaces:** `scripts/smoke_export.py --backend-exe <absolute-exe> --data-dir <new-isolated-dir> [--source-record <completed-synthetic-test-dir>]`。默认通过隔离 API 完成短采集和双格式导出；可选源只接受已验证的合成测试记录，复制到新隔离目录并按其元信息建立测试数据库索引，源只读；禁止指向现用 ProgramData 数据库或复用已有 --data-dir。输出样本数、误差界、耗时、文件大小、内存与进程清理结果，不输出密码。

- [ ] 写失败 test_packaging_collects_pyedflib_extension；构建未收集新库的旧 EXE 冒烟需报告不支持接口/库错误，不能静默跳过。建立源记录/数据库指纹对照，测试脚本拒绝已有数据目录。
- [ ] 调整打包 collect_submodules/原生扩展收集，保留现有 freeze_support。运行 `backend/.venv/Scripts/python.exe -m pytest backend/tests -q`、`npm run lint:backend`、`npm run test:desktop`，预期 PASS；无新前端修改时复用任务 6 全量证据。
- [ ] 使用 `backend/.venv/Scripts/python.exe -m PyInstaller --noconfirm --clean --distpath .runtime-tools/export-dist --workpath .runtime-tools/export-build backend/packaging/eeg-backend.spec`；预期 build success，不覆盖现用客户端目录或先前 SDK 验收包。
- [ ] 对新 EXE 执行中文/空格隔离路径双格式完整冒烟，服务 PATH 仅含系统目录；再用此前真实合成 30 分钟记录的只读副本导出两格式（先验证现存路径与 manifest，不能猜测样本数）。断言两种读者读回 N、fs、模拟/中文/标记、误差界；结果记录布局和注释开销。固定注释数量增加信号长度，再增加注释密度，分别验证波形块与注释上限，不声称全部内存严格 O(1)。
- [ ] 测试另一个 Synthetic 会话采集期间导出已完成长记录，核验原始块索引连续、无读取过载/超时和已报告 gap，对比基线样本量/时间比例；SDK 硬件计数不可用需如实保留。若不满足，按已批准设计拒绝采集中新导出并加对应 API/UI 回归，不伪造零丢样。
- [ ] 强制结束本测试启动的服务/导出进程，验证无孤儿、源不变、重启任务失效与仅 exports 清理；暂停/关闭客户端不用于这项测试。未执行 EDFbrowser 人工检查时明确标注未执行，独立 edfio 验证结果可单独报告。
- [ ] 更新实施报告与运行说明，记录实际版本和验证数据，提交 `build: verify frozen EDF and BDF export lifecycle`。执行一轮独立整体审查，按实际影响处理发现；只有上述验证完成才报告实现交付。客户端部署按届时有效用户授权，先备份且无活动采集时才重开客户端。

## 自审与执行交接

- 已逐段映射设计：Task 1 布局/精度、Task 2 注释和数据、Task 3/4 进程与缓存、Task 5 授权下载、Task 6 交互、Task 7 打包/长记录/并发验证；无遗漏的设计模块。
- 数据接口由 domain 类型贯穿 worker、manager、HTTP 和 TS；路径只存在内部类型，公开 JobView 不含路径。所有五项 Review Focus 已有对应失败测试。
- 未改变已选路线与执行方式，保留当前会话内实现和一次整体审查；本计划不授权重置工作区、合并推送、覆盖正式数据库或在活动采集中强制重启。
