# 脑电回放事件标记实施计划

> 执行要求：使用 Superpowers 的 executing-plans 或 subagent-driven-development 逐项实施；先写失败测试，再实现和验证。按用户要求，计划及交付说明使用中文，代码标识符沿用项目规范。

**目标：** 以现有数据库保存共用事件定义和检查标记，实现回放连续打标、拖动、删除及账号追溯。

**架构：** 新增 `event_definitions`、`examination_event_markers` 两张表，复用 `examinations.examination_uid` 与 `users.id`。前端保留现有波形 Canvas，以统一绘图区坐标提供名称带、标记覆盖层和工具互斥，现有设置表格接入持久化。

**技术栈：** Python/FastAPI、SQLAlchemy/SQLite、Alembic、Vue/TypeScript、Element Plus、Pytest、Playwright。

**设计依据：** `docs/superpowers/specs/2026-11-05-playback-event-markers-design.md`，用户已确认，独立设计检查已完成。

## 全局约束

- 检查数据和事件定义跨账号共享；创建、最后修改、删除账号均由后端登录态取得，不能由客户端指定。
- 标记外键为 `examination_uid → examinations.examination_uid`、`event_uid → event_definitions.event_uid`，保存采样点及三项事件快照；不保存通道、像素位置或第二份浮点时间。
- 事件名称/编码 1–64 字符；名称去除首尾空格；编码只含大写字母、数字、下划线且至少含大写字母；颜色规范化为 `#RRGGBB`。
- 事件定义使用草稿和明确保存；标记操作自动保存。历史快照不随定义改名、变色或删除而变化。
- 使用逻辑删除、单行版本和原子事务；同一事件同一采样点不重复，不同事件允许同点；创建请求重试不重复落库或复活已删除行。
- 标记/测量互斥，开启标记暂停，播放退出编辑工具；无可用事件仍能开启模式编辑历史标记，只有新增需要有效事件。
- 顶部固定名称带 24px、上下留白 16px、8/16 通道铺满及更多通道滚动继续有效；全部尺寸读取已有 Token，不新增公共组件/Token，不修改全局 UI 规范。
- 标记按可视采样范围分页读取；可见窗口每 3 秒刷新，聚焦刷新，隐藏/关闭停止。过期响应不能覆盖当前窗口或正在拖动的标记。
- 回放标记暂不并入原始压缩包或 EDF/BDF 注释，不改变原始采集事件流。共享检查不等于共享正在执行的采集/导出任务控制权，不修改第三方令牌规则。
- 分支 `codex/record-playback` 有大量已有改动。复用当前依赖完整的 checkout，执行前保存目标文件基线；不回滚、清理或提交无关改动，不推送，不修改版本号。
- 当前迁移 head 为 `0014_integration_global_tokens`。实施任务 1 前重新核对；若编号已被其他任务占用，顺延并将计划中的迁移路径一并更新，不修改已有迁移。

## 审查重点

1. 已删除/移动标记的新增请求重放：不能重复或复活，初始摘要不能随拖动改变；任务 3 锁定。
2. 相邻分页间并发移动、定位后旧响应返回：以 UID 去重、保留较高版本，只整体替换当前范围结果；任务 3、6 锁定。
3. 名称/编码互换、删除后同批复用名称：最终合法的批次不能因更新顺序失败，冲突整批回滚；任务 3 锁定。
4. 设置草稿未提交时关闭/切换，以及事件库被删空：不能丢草稿或使历史标记失去编辑入口；任务 4、6 锁定。
5. 拖动途中切换工具、播放、定位、缩放或丢失指针：不提交半成品，不丢保存结果，不串到另一条检查；任务 5、6 锁定。

## 文件职责与任务依赖

任务 1 提供模型 → 任务 2 提供共享检查校验 → 任务 3 提供后端契约 → 任务 4 接入设置保存；任务 5 统一波形/测量坐标，任务 6 消费任务 3、4、5 完成回放标记。六项依次实施，避免多个执行者同时修改 `models.py`、`patients.py`、设置弹窗或回放弹窗。

---

## 任务 1：表结构、迁移和历史兼容

**文件：** 修改 `backend/src/eeg_backend/infrastructure/persistence/models.py`；新建 `backend/src/eeg_backend/infrastructure/persistence/migrations/versions/0015_playback_event_markers.py`、`backend/tests/test_event_markers_migration.py`。

**提供：** ORM 模型 `EventDefinition`、`ExaminationEventMarker`，字段和外键按设计第 4 节；初始 `version=1`。时间字段沿用整数 Unix 秒，事件时间独立存 `sample_index`。用户关联使用限制物理删除的外键；迁移预置事件 `created_by=NULL`，普通新增由服务强制填写账号。

- [x] **步骤 1：迁移失败测试。** `test_fresh_schema_and_seed` 检查两表、三条预置事件、活跃名称/编码唯一索引、标记检查/事件/账号外键、非负采样点与正版本约束；`test_populated_upgrade_preserves_identity_and_record` 从当前旧 head 升级，检查患者/检查/采集账号/文件 SHA256 不变，再次初始化不重复种子；检查 `PRAGMA foreign_key_check=[]`、`integrity_check='ok'`。使用临时数据目录，不迁移用户真实库。
- [x] **步骤 2：验证失败。** `uv run --project backend pytest backend/tests/test_event_markers_migration.py -q`；应因新表/模型缺失失败。
- [x] **步骤 3：实现模型和独立迁移。** 两表字段完整，包括标记 `creation_payload_hash`；创建活跃行唯一索引及检查时间索引。预置值为眨眼/BLINK/#0071E3、注视/FIXATION/#256B45、按键/BUTTON/#875500；账号为空，类型 preset。迁移不虚构历史标记，不改变旧检查身份。
- [x] **步骤 4：验证通过。** 重跑步骤 2，并运行 `backend/tests/test_identity_migration.py`、`backend/tests/test_integration_migration.py`、`backend/tests/test_examination_migration.py`；全部通过后记录迁移 head 和基线差异。

## 任务 2：统一已保存检查的共享访问

**文件：** 修改 `backend/src/eeg_backend/application/playback.py`、`application/patients.py`、`application/exports.py`、`api/patients.py`；扩展 `backend/tests/test_playback.py`、`backend/tests/test_patients.py`、`backend/tests/test_export_api.py`、`backend/tests/test_export_manager.py`；新建 `backend/tests/test_shared_examination_access.py`。

**依赖：** 已有认证、`get_record(db, patient_id, record_id)`、文件完整性检查和导出任务体系。

**提供：** `inspect_playback_record(db: Session, settings: Settings, patient_id: str, record_id: int) -> tuple[Examination, AcquisitionSession, RecordScan]`，从当前 `_record` 提取共享校验以供任务 3 使用；继续校验已完成的可回放记录、未删除父级、文件和真实采样信息。现有回放函数/路由的内部调用同步调整，不更改 HTTP 路径或返回字段。

- [x] **步骤 1：共享失败测试。** 账号 A 生成检查，账号 B 登录后详情/回放元数据/样本/原始下载均应 200，并能为该检查创建自己的 EDF/BDF 导出任务；通过其他患者路径访问为 404，破损文件仍为 409，未登录为 401。使用第二条可丢弃检查验证 B 可逻辑删除，且不能绕过记录状态/文件路径校验。原采集 `owner_id` 不变。
- [x] **步骤 2：验证失败。** `uv run --project backend pytest backend/tests/test_shared_examination_access.py -q`，确认失败来自既有 owner 限制。
- [x] **步骤 3：实现共享检查校验。** 只移除检查数据访问中的创建者相等要求，抽取步骤前述 `inspect_playback_record`；详情、下载、删除、导出源沿用各自已有非归属校验。进行中采集停止/控制、后台导出任务的操作账号和 namespace 隔离、集成令牌规则保持现有语义；不把用户 ID 从任务系统或存储模型中删掉。
- [x] **步骤 4：更新旧归属断言并回归。** 原来断言“其他账号访问检查为 403”的断言改为共享成功，同时保留匿名、路径不匹配和损坏记录断言。运行步骤 2、`test_playback.py`、`test_patients.py`、既有导出及 integration 测试，确认共享检查不会开放另一个账号的导出任务取消/下载凭据。

## 任务 3：事件定义与标记后端接口

**文件：** 新建 `backend/src/eeg_backend/domain/events.py`、`application/events.py`、`api/events.py`、`backend/tests/test_event_definitions.py`、`backend/tests/test_event_markers.py`；修改 `backend/src/eeg_backend/main.py` 注册路由和错误处理。

**依赖：** 任务 1 的模型、任务 2 的 `inspect_playback_record`，现有 `Database`/`require_user`。

**提供的契约：**

- `EventDefinitionRead`：`event_uid,name,code,color,type,version` 及创建/修改/删除账号、时间；类型为 preset/custom。`EventDefinitionCreate`：`event_uid,name,code,color`；`EventDefinitionUpdate` 额外带 `version`；类型、账号及时间不得写入请求。
- `EventDefinitionBatch`：`created: list[EventDefinitionCreate]`、`updated: list[EventDefinitionUpdate]`、`deleted: list[{event_uid,version}]`，默认空数组。同一 UID 不得重复或同时出现在多个操作集合。
- `MarkerCreate`：`marker_uid,event_uid,event_version,sample_index`；`MarkerMove`：`version,sample_index`；`MarkerDelete`：`version`（DELETE 请求体）。请求模型 `extra='forbid'`，采样点使用严格整数，拒绝布尔值/非有限值。
- `MarkerRead`：设计第 4.2 节除 `creation_payload_hash` 外的字段；逻辑删除的幂等响应包含 `deleted_at`，不得被客户端重新绘出。`MarkerPage`：`items: list[MarkerRead], next_cursor: str | null`。
- `GET /api/settings/events` 返回未删除定义数组；`POST /api/settings/events/batch` 返回事务提交后的未删除数组。
- `GET .../records/{record_id}/markers`：`start_sample` 含端点、`end_sample` 不含端点、`limit` 默认 200/最大 500、可选 `cursor`，按 `(sample_index,marker_uid)` 稳定分页；游标仅用于这条检查及同一查询范围，非法游标返回 422。
- `POST/PATCH/DELETE .../records/{record_id}/markers[/{marker_uid}]`：新增返回 201（同请求重放可为 200），移动返回 200/新版本，删除返回 204；父子不匹配 404，冲突 409，非法字段 422，匿名 401。
- 应用函数：`list_definitions(db)`、`save_definitions(db, actor_id, values)`、`list_markers(db, settings, patient_id, record_id, query)`、`create_marker(db, settings, actor_id, patient_id, record_id, values)`、`move_marker(db, settings, actor_id, patient_id, record_id, marker_uid, values)`、`delete_marker(db, settings, actor_id, patient_id, record_id, marker_uid, values)`；返回前述响应模型。`EventError(status, detail)` 用现有可读错误响应形式注册。

- [x] **步骤 1：定义库失败测试。** 两账号读同一库；新增/修改/软删除的账号正确；名称/编码/颜色校验及 64 字符上限；同批名称/编码互换和先删后复用可成功；旧版本或最终重复使整批回滚；其他账号刚新增且未出现在本次变更集合的行不丢失；客户端伪造账号/type/time 返回 422。
- [x] **步骤 2：标记失败测试。** A 在 250Hz 检查的 3084 点创建，断言快照和 `created_by=A`；B 移到 3250 点，断言 `updated_by=B`、创建账号/快照不变；删除保留行及删除账号。改名/改色/删定义后历史不变，已删定义的新建请求 409，但历史标记仍可移动/删除。
- [x] **步骤 3：边界失败测试。** 同请求重试只有一行；移动后重放初始创建仍返回当前行，删除后重放不复活；相同 UID 不同原始负载 409。相同事件同点防重、不同事件同点合法、两次竞争写最多一方以旧版本成功；错误父级 404，超范围索引 422。页大小为 1 时同点不同 UID 全部可遍历，不串检查；查询允许负时间窗经前端裁切到 0，后端只收 `0 ≤ start_sample ≤ end_sample ≤ sample_count`；空区间返回空页，错误范围/非法游标为 422。
- [x] **步骤 4：验证失败。** `uv run --project backend pytest backend/tests/test_event_definitions.py backend/tests/test_event_markers.py -q`；应因接口/模块缺失失败。
- [x] **步骤 5：实现领域、服务和路由。** 采用任务 1 的字段及部分唯一索引；批次基于最终活动集合校验唯一性，在事务内处理删除/名称互换，不因逐行顺序产生假冲突。修改和删除使用带版本条件的原子更新，不能只先读后比较。标记初始摘要按规范化父级检查、事件 UID/版本、初始采样点计算，创建账号也必须匹配；先处理已有 marker_uid 的重试，再校验当前事件版本。取快照与新建在一个事务中完成，数据库唯一竞争转为 409。
- [x] **步骤 6：验证通过。** 重跑步骤 4 及任务 1/2 测试；以独立数据库连接补充并发/回滚断言，检查匿名请求仍受认证和来源校验，账号关联、快照和原始文件摘要正确。

## 任务 4：系统设置接入共用事件库

**文件：** 新建 `frontend/src/types/events.ts`、`frontend/src/api/events.ts`；修改 `frontend/src/components/settings/SystemEventsPanel.vue`、`SettingsDialog.vue`；新建 `frontend/tests/event-definitions.spec.ts`，更新既有事件设置用例 `frontend/tests/settings.spec.ts`。

**依赖：** 任务 3 响应/请求模型及 URL，现有 `request`、AppTable、ElInput、ElColorPicker、放弃更改确认。

**提供：** TypeScript 的 `EventDefinition`、`EventDefinitionBatch`、`PlaybackEventMarker`、`MarkerPage`、创建/移动/删除请求类型与任务 3 同字段；`eventsApi.listDefinitions(signal?)`、`saveDefinitions(batch)`、`listMarkers(patient,record,query,signal?)`、`createMarker(patient,record,values)`、`moveMarker(patient,record,uid,values)`、`deleteMarker(patient,record,uid,{version})`。API 统一返回类型，错误沿用 ApiError，不把账号/快照字段加入写请求。

**设置面板与父弹窗接口：** 业务面板发出 `dirty:boolean`、`busy:boolean`、`can-save:boolean`，暴露 `save(): Promise<boolean>`；父弹窗聚合事件草稿与机构草稿的关闭确认/忙状态，仅在事件分类显示其保存操作。不增加公共组件 API。

- [x] **步骤 1：前端失败测试。** 新建事件、修改名称/编码/颜色并保存，关闭重开及换账号读到相同内容；未保存修改切分类仍在，关闭确认取消保留、确认放弃恢复服务器数据。失败保留草稿，409 不覆盖远端其他行；空库可新增，长度超限不截断，类型只读，颜色不可清空。更新原来断言“窗口关闭重置所有已保存事件”的旧用例。
- [x] **步骤 2：验证失败。** `EEG_BROWSER_EXECUTABLE='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' npm run test:e2e --workspace frontend -- event-definitions.spec.ts`；应失败于缺少持久化和保存行为。
- [x] **步骤 3：实现类型/API和面板接入。** 将现有临时数字 ID 切换到稳定 UUID，保留现有编辑/校验交互和布局；预置/自定义中文显示由服务端 type 映射。保存只提交相对已读取基线的变更集合。面板加载、重试、编辑校验和父级忙状态分清，避免父级 busy 回传造成保存函数自我阻止。
- [x] **步骤 4：验证通过。** 重跑步骤 2 和设置相关用例；通过真实 API 验证一次跨账号重开，保存设置宽/窄、错误/冲突及退出确认真实截图。

## 任务 5：名称带与统一波形坐标

**文件：** 修改 `frontend/src/waveform/playback.ts`、`measurement.ts`、`components/patients/RecordPlaybackDialog.vue`；新建 `frontend/src/waveform/eventMarkers.ts`、`frontend/tests/playback-event-geometry.spec.ts`；调整既有 `playback.spec.ts`、`playback-measurement.spec.ts` 的对话框几何预期。

**依赖：** 任务 4 `PlaybackEventMarker`，既有 PlaybackDisplay、playbackLayout、playbackScale。

**提供：**

- `PlaybackDisplay.layout` 增加可选 `headerHeight`，默认 0 保持既有直接绘制调用兼容；`playbackLayout(height,count,padding,minimumRowHeight,headerHeight=0)` 扣除名称带后分配行高，返回总内容高度包含该带。
- `playbackPlotBounds(display)` 返回 `{left,right,top,bottom,rowHeight}`，其中行起点为 `padding + headerHeight`，底部保留原页脚与 padding。所有波形网格、裁切、通道命中、测量选框和标记使用它。
- `markerSampleAt(display, rate, sampleCount, x): number | null`：可视位置对齐最近样本，限制到 `0..min(sampleCount-1,floor(position)-1)`，无有效落点返回 null。
- `markerXAt(display, rate, sampleIndex): number | null`：只投影当前时间窗中的已显示样本；`hitMarkers(markers,display,rate,x,tolerance=4): PlaybackEventMarker[]` 返回命中候选，稳定按距离、采样点、UID 排序，不修改输入数组。

- [x] **步骤 1：几何失败测试。** 250Hz 下 3084 点投影往返为 12.336s，零/尾部/负时间窗/未播放点处理正确；改变时间窗、宽度、DPR 不改持久化采样点；名称带存在时第一行从 40px 开始（16+24），页脚/名称列/名称带不能选为波形；8/16 铺满、32 行滚动后测量仍命中原通道。
- [x] **步骤 2：验证失败。** `EEG_BROWSER_EXECUTABLE='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' npm run test:e2e --workspace frontend -- playback-event-geometry.spec.ts`；应因坐标接口缺失失败。
- [x] **步骤 3：实现统一边界。** 保留现有采集绘制分支；仅回放弹窗从已有 Token 读取固定 24px headerHeight，名称带无标记时也占位。修改回放绘制/测量业务函数读取同一 bounds，避免上下方向多扣一次 padding；不能把名称带高度计入通道电压量程。覆盖层仍绑定可视 viewport，不分配整条记录大小的 Canvas。
- [x] **步骤 4：验证通过。** 重跑步骤 2，以及原 playback、playback-measurement、screen-calibration 用例；原直接 drawPlayback 无 headerHeight 的测试保持原语义。调整真实弹窗测试中的坐标预期至 40px，但不删除首通道避让、无边框半透明选框和尺子左栏右对齐的断言。

## 任务 6：回放标记交互、共享刷新和最终验证

**文件：** 新建 `frontend/src/waveform/usePlaybackEventMarkers.ts`、`frontend/src/components/patients/PlaybackEventMarkers.vue`、`frontend/tests/playback-event-markers.spec.ts`；修改 `RecordPlaybackDialog.vue`、`frontend/src/component-lab/examples.ts`（仅为该新业务组件提供必要预览参数）；更新 `docs/develop/interface/python-backend.md`。

**依赖：** 任务 4 eventsApi/类型、任务 5 坐标、现有弹窗播放/测量状态。`PlaybackEventMarkers.vue` 是患者回放私有业务组件，非新公共控件，复用现有 Element Plus 下拉/菜单/提示。

**提供：** `usePlaybackEventMarkers({ patientId, recordId, display, sampleRate, sampleCount, enabled, draggingUid })` 管理窗口查询、3 秒刷新、当前选择、增删改请求及失败/并发处理，返回 `markers: ShallowRef<PlaybackEventMarker[]>`、`pending: Ref<Set<string>>`、`loading: Ref<boolean>`、`error: Ref<string>`、`selectedUid: Ref<string|null>`，以及 `refresh(): Promise<void>`、`createAt(sampleIndex:number,event:EventDefinition,requestUid?:string): Promise<PlaybackEventMarker|null>`、`moveTo(uid:string,sampleIndex:number,version:number): Promise<boolean>`、`deleteByUid(uid:string,version:number): Promise<boolean>`；输入为 Vue refs/getters，ID 改变时取消旧请求，draggingUid 是当前拖动 UID 或 null。`PlaybackEventMarkers` 接受 display/sampleRate/sampleCount、markers、enabled、selectedUid、selectedEvent 和 pendingUID 集合，发出 `create(sampleIndex)`、`move(markerUid,sampleIndex,version)`、`delete(markerUid,version)`、`select(markerUid|null)`、`dragging(markerUid|null)`，不直接访问后端。具体 props 名称必须与此接口及测试统一。

- [x] **步骤 1：交互失败测试。** 开启工具自动暂停/退出尺子，选择事件后竖线跟随；连续两次双击产生两个不同时间的标记且使用定义颜色/名称。双击已有线不新增，关闭模式线可见但拖动/删除/双击不起作用，进入尺子/播放退出标记。空库仍能开启并拖动/删除已有快照标记，不能新增。
- [x] **步骤 2：编辑和共享失败测试。** 选中线右键删除及直接右键命中目标；同点多事件的候选选择不能随机操作。拖动只改时间，失败/取消/丢失捕获回原位，保存中同一行不重入。两个浏览器上下文账号共享同条检查，3 秒刷新可看到修改；定义改名/变色/删除后老线不变、当前新增选择过期需重选。
- [x] **步骤 3：生命周期失败测试。** 定位后迟到响应不覆盖新窗口，分页中的重复 UID 保留较高版本；拖动中收到远端更新不能跳线，提交旧版本冲突后刷新。关闭/隐藏停止轮询，聚焦恢复；关闭弹窗后请求回调不操作新检查。工具切换、定位、resize、通道变化、Esc/菜单优先级和提交中关闭均不得重复保存或误新增。长名称、32 通道滚动、窄屏、固定名称带有截图和边界断言。
- [x] **步骤 4：验证失败。** `EEG_BROWSER_EXECUTABLE='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' npm run test:e2e --workspace frontend -- playback-event-markers.spec.ts`，确认缺少标记入口/交互导致失败。
- [x] **步骤 5：实现回放工具与覆盖层。** 标记开关和下拉选择放在尺子左边，整体左栏右对齐；直接复用 AppIcon 中已有的 pin 图标和 ElButton，不新增图标或依赖。主按钮开启模式，未选事件仅编辑历史，箭头选择/切换事件。预览中性虚线、保存成功后快照颜色实线；名称在固定名称带，密集命中通过标准菜单列出具体名称/时间，完整名称可查看。所有数据库 ID、账号 ID 和版本只参与数据逻辑，不展示为调试字段。
- [x] **步骤 6：实现保存与同步。** 使用 marker_uid 作为幂等新增身份并保留失败重试所用身份；请求成功后才纳入已保存状态，已删重放结果不绘制。拖动保存失败恢复、409 刷新；除定义无效冲突外不丢当前事件选择。按当前窗口分页、UID/版本合并，取消旧读取；3 秒刷新只在回放可见期间运行，pending/拖动行保持本地预览并在提交时校验版本。双击、单次拖动、上下文菜单和工具互斥由一处状态逻辑协调，捕获及监听在取消/卸载时释放。
- [x] **步骤 7：专项验证通过。** 重跑步骤 4，并联合 event-definitions、playback-event-geometry、既有 playback、playback-measurement、screen-calibration、data-management、settings 相关浏览器用例。保存并查看正常/关闭模式、首通道、重叠候选、32 通道、窄屏、失败/冲突真实截图，必要时修正。
- [ ] **步骤 8：项目检查与独立终审。** 执行 `npm run test:backend`、`npm run lint:backend`、`npm run ui:check`、`npm run build`、`git diff --check`；共享检查改动涉及既有导出和第三方访问，必须纳入其后端回归。按相关业务浏览器范围验证；若实际改动扩大至全局 UI，则按前端规范运行全量 E2E。验证通过后对本任务相对基线做一次独立终审，修复重要问题并回归，不把其他任务已有改动计入本次结论。
- [x] **步骤 9：更新真实接口与交付记录。** 在接口文档写明新 URL、请求/响应、范围/分页、认证/共享、版本与冲突、账号字段和导出边界，标明旧检查归属限制已调整；同步本计划进度与验证命令。交付明确未执行的 Windows/Electron、触屏、真实设备与辅助技术实机验证，保留既有工作区，不自动提交/合并/推送。

## 执行前检查与自检记录

- 本轮只编写计划，未运行迁移、创建业务表、改业务代码或执行测试。
- 六项已覆盖设计的表结构、共享权限、快照、空库编辑入口、连续打标、工具互斥、菜单/拖动、自动保存、轮询、幂等、版本/逻辑删除、名称带、迁移及导出范围；接口名称在任务间保持一致。
- 提交归属：工作区已有大量未提交内容，执行每项前记录目标文件基线并保留增量审查依据。用户未要求提交，本计划不自动把已有未跟踪业务文件整文件提交到 Git。
- 测试端口：原 8001/5174 若被其他任务使用，不终止或复用未知测试进程；可在忽略目录内配置独立端口/数据目录，同时更新临时后端 allowed_origins 和前端代理。项目测试配置不为端口冲突而改写。
- 预期采用此前的当前会话实施方式，最后做一次独立终审。按 writing-plans 的交接要求，用户审阅本计划后再进入执行技能，不因设计已批准而提前改业务代码。


## 实施与验收记录（2026-11-05）

六项实现已完成，保留当前 `codex/record-playback` checkout，未自动提交或推送。

- 新增迁移 `0015_playback_event_markers`、两张表、共用事件库及回放标记接口；账号关联来自登录态，标记保留创建时名称/编码/颜色。
- 设置保存接入数据库。409 后可“刷新并保留草稿”，三方合并非冲突字段；冲突内容明确选择“保留我的更改”或“使用最新内容”。远端删除的本地修改可另存为新事件，其他未保存新增不会丢失。
- 回放标记工具与测量互斥，开启暂停；连续双击、移动、右键删除、重叠候选、名称带、只读显示和共享刷新均已实现。播放时按3秒读取，定位/暂停立即刷新，避免逐帧请求。
- 独立终审完成：3项 Important 均以失败测试复现并修复，未做第二次审查。分别为逐帧取消请求、名称命中误删邻线、定义版本冲突无法恢复草稿。Critical 无，未裁决事项无。
- 暂留 Minor：拖出横向绘图区时保留最后有效位置，尚未自动吸附左右边界；保存的采样点仍在合法范围。

验证结果：

| 验证 | 结果 |
| --- | --- |
| `npm run test:backend` | 378通过，含迁移、共享检查、导出和第三方回归 |
| 标记、设置保存/冲突和同步专项浏览器测试 | 12通过，含真实数据库双账号共享 |
| 回放、测量、几何、校准、数据管理、原设置相关浏览器回归 | 46通过 |
| `npm run ui:check`、`npm run build` | 通过，包含TypeScript检查 |
| 本次后端目标文件 `ruff check` | 通过 |
| `git diff --check`、impeccable检测 | 通过，检测结果为空 |
| `npm run lint:backend` | 未通过：34处来自并行账号改动的 `api/auth.py`、`api/account_management.py`、`test_account_management_new.py`，未扩大范围修复 |

步骤6.8保持未勾选，仅因为全量后端静态检查尚未全绿；该步骤的全量后端测试、构建、UI检查、独立审查及本次问题修复均已完成。相关日志和增量基线保留于 `.superpowers/sdd/2026-11-05-playback-event-markers/`。真实截图汇总为同目录的 `qa/gallery.html`，包含设置、冲突、正常/只读标记、重叠菜单、保存失败、32通道窄屏和首通道测量回归。

未执行：Windows/Electron、真实脑电设备、触屏和辅助技术实机验证。此次未修改Electron宿主，不运行桌面宿主测试。新增回放标记暂不写入ZIP/EDF/BDF注释，原始采集事件保留。
