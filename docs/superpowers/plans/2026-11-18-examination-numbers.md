# Examination Numbers Implementation Plan

> **For agentic workers:** Use executing-plans to implement the following tasks inline; preserve the current checkout and unrelated user changes.

**Goal:** 新检查采用 EX-YYYYMMDD-NNNN，在北京时间开始采集时分配且不回收。

**Architecture:** 复用现有工作站配置、每日序列表、会话检查号与唯一索引。在 SQLite 写事务内发号并冻结，保存与导出沿用。

**Tech Stack:** Python、SQLAlchemy、SQLite、Vue、Playwright。

**Spec:** `docs/superpowers/specs/2026-11-18-examination-numbers-design.md`

## Global Constraints

- 历史检查号、UUID 关联及存储路径不重编号、不改名。
- 所有患者和信号来源共用 EX 当日流水，0001–9999，失败及删除不回收。
- 授权、患者加密、信号来源标识维持现状；不新增依赖或数据库迁移。

## Review Focus

- 跨北京时间午夜与系统时钟回退：日期正确、已发号码保持。
- 多数据库连接竞争及开始请求重试：无重复发号。
- 失败/删除、重启及已有 EX 号：避免回收或冲突。
- 当天 9999 号后：不提交开始时间、不发送开始命令。
- 保存、恢复与派生文件：同一检查号、保留信号来源和旧检查兼容性。

## Tasks

- [x] 1. 编写日期/并发/避让/上限/持久化发号测试并观察预期失败；实现 `application/examination_numbers.py`，复用现有序列表和索引；运行该组测试。
- [x] 2. 编写开始/重试/失败/删除/跨日保存集成测试并观察预期失败；接入 AcquisitionManager.start 的写事务，冻结号码、UUID、开始时间和快照；保存沿用同号，旧会话继续兼容。运行采集和历史数据相关测试。
- [x] 3. 编写 EDF/BDF 编号一致性测试并观察预期失败；标准文件及原始下载使用新号，元信息保留来源标签；采集头部复用现有字段样式展示检查号。更新现有端到端用例。
- [x] 4. 更新接口编号规则，运行相关后端测试、静态检查、UI 检查、构建和页面回归，检查截图并复核改动；说明未执行的实机验证。仅交付工作区改动，不自动提交或推送。

## 验证结果

- 发号/采集回归23项通过，覆盖北京时间跨日、回拨、并发、重启、历史号码避让、失败/删除不回收及9999边界。AB-32硬件回环测试验证硬件与软件模拟共用流水。
- EDF/BDF写入与注释回归31项通过；新检查号同时写入文件名、admincode和结构化元数据，保留信号来源。现有EDFlib的42字节共享录制字段预算已适配，设备完整信息保留在结构化注释中。
- `npm run test:backend` 全量655项：初次651通过、1项实际Windows DPAPI测试跳过、3项失败。失败分别为 `test_named_live_marker_is_confirmed_snapshotted_and_editable`（旧UUID下载名断言）、`test_system_info_failure_does_not_break_institution_or_auth`（此前V1.0.0变更遗留的desktop版本为空断言）、`test_persisted_restart_with_open_keepalive`（本机代理返回502）。前两条旧断言已同步；第三条仅在测试进程设置 `NO_PROXY=127.0.0.1,localhost` 和小写同名变量绕过回环代理，未修改三方服务代码。三项集中复验全部通过（14.17秒）；采集API与三方服务整组25项也通过。
- 页面验证覆盖35个不同用例：回放10项、实时/AB-32采集与导出20项、数据管理5项；后续复验的实时2项计入前述20项，不重复计数。真实模拟记录的EDF/BDF及批量ZIP均完成文件名与文件头编号核验。
- UI规范检查、Vue类型检查、生产构建、变更文件Ruff检查、设计机械检测及 `git diff --check` 通过。
- 桌面测试16项通过；Mac Electron完整冒烟通过，包括HTTPS/WSS、模拟采集、回放、原生单条与批量导出、授权撤销、失败保护和日志取件。
- 独立代码审查未发现本次可行动缺陷。未执行真实Windows安装/DPAPI和实体AB-32设备验证；硬件流程使用隔离的协议回环测试。
- 实测截图保存于 `.runtime-tools/verification/examination-numbers/`（live/history/playback），编号生成使用现有序列表与事务，未新增数据库迁移、依赖或编号设置。
