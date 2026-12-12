# 检查关联设备与工作方案 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 将工作站右侧替换为工作方案与设备，支持持久化配置，并让一次检查绑定一台设备、一份方案及不可变历史快照。

**Architecture:** 沿用现有分层结构，新增设备与方案主数据，在检查索引增加外键和 JSON 快照。检查配置服务负责冻结参数，前端明确区分准备新检查与历史检查配置；硬件连接暂不接入。

**Tech Stack:** Vue 3、TypeScript、Element Plus、FastAPI、Pydantic、SQLAlchemy、SQLite、Alembic、pytest、Playwright。

**Spec:** `docs/superpowers/specs/2026-10-16-examination-device-work-scheme-design.md`（已获用户确认）。

## Global Constraints

- 一次检查固定使用一台设备、一份工作方案，暂不考虑检查中途切换。
- 不增加患者设备关联表、患者方案关联表或采集分段表。
- 检查同时保存主数据引用和当时的配置快照。
- 旧检查允许缺少新增关联，不能伪造或猜测历史配置。
- 在线状态、电量和最近连接状态不作为静态档案字段。
- 本次不实现硬件 SDK、设备发现、真实连接、采集管线、回放或采集中途更改配置。
- 保留现有绿色风格、患者和检查数据、登录与写请求来源校验，不安装新产品依赖。
- 当前目录不是 Git 仓库：不初始化仓库、不创建 worktree、不执行提交；以下各任务完成后记录改动文件与验证结果。如执行时环境已改变，先检查 Git 状态，禁止覆盖他人改动。

## Review Focus

1. 两个请求同时设置不同默认方案：最终最多一条默认，失败请求不清空原默认（任务 2）。
2. 已开始检查后修改或停用主数据：完成记录仍使用开始时冻结配置（任务 3）。
3. 患者 A 配置请求晚于患者 B 返回：不得覆盖 B 或重新进入历史模式（任务 4、6）。
4. 配置保存失败或会话失效：保留草稿并准确报错，401 遵循登录跳转（任务 5、6）。
5. 设备序列号全为空白、IP 未配置、数量为 0 或缺失：区分未知和明确为零，避免错误唯一冲突（任务 1、2、5）。

## 文件与职责

- `backend/src/eeg_backend/infrastructure/persistence/models.py`：设备、方案模型与检查关联约束。
- `backend/src/eeg_backend/infrastructure/persistence/migrations/versions/0006_examination_configuration.py`：增量迁移，前置版本为 `0005_examination_identity_constraints`。
- `backend/src/eeg_backend/domain/examination_configuration.py`：输入、输出、快照和冻结配置类型。
- `backend/src/eeg_backend/application/examination_configuration.py`：主数据列表、保存、默认切换、冻结、检查写入及历史读取服务。
- `backend/src/eeg_backend/api/examination_configuration.py` 和 `main.py`：鉴权路由与注册。
- `backend/tests/test_examination_configuration.py`：新增独立临时库夹具与核心业务/API 测试，沿用现有测试的账号创建方式。
- `backend/tests/test_examination_configuration_migrations.py`：真实迁移与数据库约束测试。
- `frontend/src/types/examinationConfiguration.ts`、`api/examinationConfiguration.ts`：与服务端一致的字段和接口。
- `frontend/src/stores/useExaminationConfiguration.ts`：准备草稿、历史选择、加载与过期响应处理。
- `frontend/src/components/examinations/WorkSchemePanel.vue`、`DevicePanel.vue`：右侧只读字段和选择入口。
- `frontend/src/components/examinations/WorkSchemeDialog.vue`、`DeviceDialog.vue`：档案新增、修改、默认、停用与失败保留草稿。
- `frontend/src/views/WorkstationView.vue`、`components/patients/PatientRecords.vue`、`assets/workstation.css`：页面接线、历史行选择与对齐。
- `frontend/tests/examination-configuration.spec.ts`、`tests/patients.spec.ts`、`scripts/e2e_backend.py`：新交互与原流程回归。
- `contracts/examination-configuration.md`、`contracts/patients.md`：记录已实现接口及兼容规则。

## Task 1：表结构与旧库升级

**Files:** 修改模型，新增 `0006` 迁移和迁移测试。

**Interfaces:** 产出 ORM `Device`、`WorkScheme`；`Examination` 新增 `device_id`、`work_scheme_id`、`device_snapshot`、`work_scheme_snapshot`。精确字段按 Spec 表格命名，JSON 的 SQL NULL 与 JSON null 要区分，使用 `JSON(none_as_null=True)`。

- [x] **Step 1 — 添加失败测试。** `test_upgrade_preserves_legacy_examination`：在 0005 创建真实旧检查，升级后断言原始列逐项相同、新四列全部为 None、`PRAGMA foreign_key_check` 为空。`test_configuration_constraints`：断言四项部分为空、第二条默认、停用且默认、负方案数量、设备零通道、重复非空序列号触发 IntegrityError；多个 NULL 序列号可保存；删除被引用主数据失败。`test_fresh_database_has_no_seed_configuration`：两张主表行数均为 0。
- [x] **Step 2 — 验证失败。** `uv run --project backend pytest backend/tests/test_examination_configuration_migrations.py -q`，应因新模型/迁移缺失失败。
- [x] **Step 3 — 实现迁移与模型。** 保留检查表原索引和约束，增加四项全空或全非空 CHECK、两个 RESTRICT 外键与索引；方案默认建立部分唯一索引，序列号建立非 NULL 唯一索引。迁移不回填、不创建样例。
- [x] **Step 4 — 验证通过。** 运行同一测试；额外验证再次 upgrade head 不改变数据，downgrade 至 0005 保留旧检查列和数据。
- [x] **Step 5 — 记录完成。** 记录改动文件、迁移测试结果及兼容边界。

## Task 2：配置主数据、校验与接口

**Files:** 新增 domain、application、api 模块及业务测试；注册到 `main.py`。

**Interfaces:** 定义 `DeviceInput`（可编辑设备字段与 `disabled: bool`）、`DeviceInfo`（持久化字段及 `connection_status: Literal['not_connected']`、`connection_supported: Literal[False]`）；`WorkSchemeInput`（名称、is_default、七个数量、disabled）、`WorkSchemeInfo`。服务 `list_devices(db: Session, include_disabled: bool = False) -> list[DeviceInfo]`、`save_device(db: Session, values: DeviceInput, device_id: int | None = None) -> DeviceInfo`；方案使用同名规则 `list_work_schemes` / `save_work_scheme`。

- [x] **Step 1 — 添加失败测试。** `test_configuration_crud_persists`：POST 为 201、PUT 为 200，重新打开 Session 内容相同；名称去空白，服务端时间有效。`test_invalid_configuration` 参数化断言空名、129 字符、非法 IP、布尔充当整数、缺少数量、负数、额外时间字段均为 422；0 方案数量合法；空白序列号与 IP 转 None；合法 IPv4/IPv6 规范化。`test_configuration_permissions` 覆盖未登录 401、错误来源 403、缺失 ID 404、序列号冲突 409。
- [x] **Step 2 — 验证失败。** `uv run --project backend pytest backend/tests/test_examination_configuration.py -q`，应因接口未注册失败。
- [x] **Step 3 — 实现类型、服务和路由。** 按 Spec 路径提供 GET/POST/PUT；GET 接收 `include_disabled=false`。写输入禁止额外字段、数量使用严格整数。默认切换使用同一写事务；SQLite 写锁在读取旧默认前获取，沿用连接 timeout；映射数据库失败为 503，唯一冲突为 409，失败回滚。停用默认方案时自动取消默认，拒绝同时要求 disabled=true/is_default=true。不接受客户端更新时间。
- [x] **Step 4 — 补充并通过事务测试。** `test_concurrent_default_switch_is_atomic` 使用临时文件库和两个独立 Session 并发设置不同默认，断言默认计数最多 1；注入保存失败后原默认不变。验证停用项不在默认列表、include_disabled=true 可查、没有伪在线状态。
- [x] **Step 5 — 记录完成。** 更新 `contracts/examination-configuration.md`，明确输入、输出、状态码和无硬件连接能力。

## Task 3：冻结配置、检查绑定与历史快照

**Files:** 扩展 domain/application/api 模块、核心测试，核对 `application/demo_data.py` 与测试启动器的模拟数据入口。

**Interfaces:** `FrozenExaminationConfiguration` 为不可变 Pydantic 模型，包含 patient_id、两个外键、类型化的 `DeviceSnapshot`、`WorkSchemeSnapshot`。`freeze_configuration(db: Session, patient_id: str, device_id: int, work_scheme_id: int, actual_channel_count: int, actual_sample_rate: int) -> FrozenExaminationConfiguration`；`create_configured_examination(db: Session, frozen: FrozenExaminationConfiguration, values: ExaminationIndexInput) -> Examination`，其中 `ExaminationIndexInput` 只含 eeg_number、recorded_at、duration_seconds、filename、storage_key、size_bytes。历史读取 `get_record_configuration(db: Session, patient_id: str, record_id: int) -> RecordConfiguration`，输出两个外键、两份可空快照及 legacy_device_name/channel_count/sample_rate。

- [x] **Step 1 — 添加失败测试。** `test_new_examination_binds_patient_device_and_scheme`：断言外键、两个 schema_version=1 快照与真实参数相符，同设备方案可复用，另一患者的检查不可通过当前患者接口读取。`test_configuration_is_frozen_before_master_update`：冻结后修改名称、默认、IP、数量并停用；之后创建检查，断言历史保留冻结值，当前主数据为新值。
- [x] **Step 2 — 验证失败。** 运行 `uv run --project backend pytest backend/tests/test_examination_configuration.py -q`，新增测试应因冻结服务缺失失败。
- [x] **Step 3 — 实现冻结与索引写入服务。** 冻结阶段在一个一致的事务内校验患者有效及设备方案有效，实际通道数/采样率为正；后续写入从 frozen 构造名称和参数，不重读可变主数据。写入时重新检查患者仍有效、主数据引用仍存在；停用不破坏已开始检查。完整 JSON 使用 schema_version=1，冻结类型及内部列表/映射不允许外部修改。检查索引沿用现有时长、编号、文件参数校验，统一写入全部关联字段；不提供公开检查创建 API。
- [x] **Step 4 — 实现历史配置接口并通过测试。** 断言已删除患者/检查、跨患者返回 404；旧记录返回空快照及原始真实参数；主数据后改不影响历史；无效绑定/重复脑电图号回滚、不残留检查；新写入缺少冻结配置失败。明确现有模拟生成是显式标注的旧格式兼容数据，不默默伪造绑定。
- [x] **Step 5 — 记录完成。** 更新患者接口契约，注明历史配置来源、空快照语义和仅内部提供的新检查写入入口。

## Task 4：右侧面板与历史行选择

**Files:** 新增前端 types/api/store、两个面板；修改 WorkstationView、PatientRecords、workstation.css；新增浏览器测试。

**Interfaces:** `configurationApi` 提供 devices/saveDevice/workSchemes/saveWorkScheme/recordConfiguration，与任务 2/3 字段完全一致，复用 `request<T>`。`useExaminationConfiguration()` 产出 mode ('prepare'|'history')、devices、workSchemes、draftDeviceId、draftWorkSchemeId、historicalConfiguration、loading/error 及 `loadOptions(): Promise<void>`、`selectRecord(patientId: string, recordId: number): Promise<void>`、`prepare(): void`、`clearHistory(): void`。PatientRecords 新增 `select: [record: Examination]` 事件和 `selectedId: number | null` 属性。

- [x] **Step 1 — 添加失败浏览器测试。** `右侧显示方案与设备并区分当前和历史`：断言两个新 region、全部中文字段、方案默认选择、设备未自动选中；旧 region 不存在；打开设备禁用并显示未接入。选择历史行后标明“历史检查配置”，旧检查展示缺失说明和真实已有参数；准备新检查可返回草稿。
- [x] **Step 2 — 验证失败。** `npm run test:e2e --workspace frontend -- tests/examination-configuration.spec.ts`，应因新 region 不存在失败。
- [x] **Step 3 — 实现状态与面板。** 下拉仅显示有效项，未知显示“—”，明确零显示 0。清除旧 `canCollect`、`collect()` 与开始采集模拟通知。无患者/多选患者时保留配置展示但不允许历史加载。患者切换、记录重载和删除清除历史；用请求代次与患者/检查标识共同防止迟到响应。配置接口 401 沿用登录跳转；失败区域可重试，不回退假数据。
- [x] **Step 4 — 接入历史与布局并通过测试。** 历史行可键盘选择、选中可见；下载删除阻止冒泡；两个右侧区域用与左侧一致的行轨道对齐，不用独立百分比猜高度；窄窗口内部滚动。补测迟到响应 A→B、取消选择后的响应以及历史请求失败后重试；更新原患者浏览器测试中已移除区域和按钮的断言，保留原建档与选择验证。
- [x] **Step 5 — 记录完成。** 保存 1280×720、1024×720 及 1554×1094 截图供最后视觉检查。

## Task 5：设备与方案配置对话框

**Files:** 新增 DeviceDialog、WorkSchemeDialog；接入两个面板与 store；扩展浏览器测试。

**Interfaces:** 对话框 props 为 `initial: DeviceInfo | null` 或 `WorkSchemeInfo | null`，emit `saved` 携带保存后的对应 Info、`close` 无参数；保存调用任务 4 API。面板提供新增、修改和显示停用项入口；编辑时可停用/恢复，方案可设置默认。

- [x] **Step 1 — 添加失败测试。** `配置持久化并切换默认方案`：新增一台无 IP 设备和两份含零数量的方案，切换默认后重载仍唯一，编辑主数据后历史快照不变；停用后准备列表不再可选，显示停用项后可以恢复。`保存失败保留配置草稿`：503 后输入保留、错误可见、重试只保存一次；401 跳转登录。
- [x] **Step 2 — 验证失败。** 运行任务 4 的单文件浏览器命令，应因配置入口/对话框缺失失败。
- [x] **Step 3 — 实现两个表单。** 复用 AppDialog、ElForm/Input/InputNumber；设备字段和方案七个数量按 Spec 排列，不将未输入数量自动提交为 0。空白序列号/IP 转 null；展示服务端校验错误。保存中禁止重复提交和关闭，失败保留草稿；有改动关闭时确认放弃。历史模式不编辑历史快照，须先返回准备模式管理档案。
- [x] **Step 4 — 验证通过。** 验证成功后刷新列表、保留仍有效的当前选择、清除被停用选择；无改动和读取失败时不得覆盖已有配置；弹窗溢出时可滚动操作底栏。
- [x] **Step 5 — 记录完成。** 更新截图与契约，说明配置保存仅管理档案，不意味着设备已连接。

## Task 6：全流程验收与交付

**Files:** 更新相关前后端测试、测试启动器与实现进度文档；只按发现的问题修正以上文件。

**Interfaces:** 消费任务 1–5 的完整数据与交互，不新增产品接口。

- [x] **Step 1 — 添加仍缺失的回归断言。** 覆盖患者筛选/分页后不保留隐藏历史选择、下载删除不改变选择、默认方案被停用时不自动选择其他方案、历史请求期间退出账号不会恢复敏感内容；旧检查完整性与权限检查沿用真实数据库。
- [x] **Step 2 — 跑定向测试定位失败。** 仅运行新增用例；应先确认它们能检测所针对行为，再按问题修改。已满足的断言直接保留，不故意破坏实现制造失败。
- [x] **Step 3 — 完整验证。** `npm run lint:backend`、`npm test`；预期 lint 无错误、发布校验/全部后端测试/全部浏览器测试通过且类型检查与构建成功。不因一次通过反复重跑全套；修改后按受影响范围复验。
- [x] **Step 4 — 视觉验收。** 实际打开保存的三组页面截图及配置对话框截图，检查对齐、字段截断、内部滚动、按钮与错误文案；发现问题修正后只重拍受影响截图。
- [x] **Step 5 — 交付。** 记录测试真实结果与未接入的硬件能力，链接设计、接口契约和截图；不声称设备连接或采集已完成。若 Git 仍不可用，明确工作已保存到当前目录，不能声称已提交或产生 PR。

## 自查与执行交接

已按 Spec 核对表结构、迁移、主数据管理、快照、内部检查写入、权限、两种页面模式及旧功能回归；五项 Review Focus 均落实到任务测试。以实际测试和视觉检查作为完成证据。

建议在当前会话由主代理依次执行，减少跨任务接口交接；用户也可选择分任务子代理实施与审查。用户审阅本计划并选择执行方式后，再进入实施技能。
