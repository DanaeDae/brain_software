# 一期本地诊断与性能记录实施计划

**目标**　Windows 工作站和 Linux Web 的管理员可用现有系统诊断包定位启动、采集、保存、回放和导出故障，并取得对应的本地性能记录。

**技术组件**　复用 Electron 诊断写入器、Python `DiagnosticWriter`、FastAPI、Vue、浏览器原生计时和现有 `psutil` 依赖。新增应用内计时、窗口统计和受限的同源性能摘要接收接口。院内 Collector、看板、跨服务链路和集中通知属于二期；容量基线和压力门槛在后续性能验证阶段确认。

**实施基线**　按 `422b520` 上的采集、回放和导出实现梳理。复用已有采集进程、AB-32 解码、原始记录校验、导出进程状态和 Canvas 绘制入口。售后取件使用「系统日志 → 导出诊断包」。行为审计及「全部日志」合并包继续使用各自现有权限和用途。

**参考**　[后端接口](../../develop/interface/python-backend.md)、[Electron 开发约束](../../develop/electron-client.md)、[日志管理 UI 规范](../../UI/ui-tokens.md)、[网络安全需求](../../security/医疗器械注册-网络安全需求.xlsx)、[安全审计设计](../specs/2026-11-13-security-audit-design.md)、[脑电复用与验证指南](../../develop/eeg-reference-guide.md)。

## 全局约束

- 继续使用带时区的 JSONL 时间和现有构建标识。耗时用同一进程的单调时钟计算，单位统一为整数毫秒。预览跳过按批次计，AB-32 缺样和保存进度按采样点计。未知值留空，已测得的零值保留。
- 本地维持现有每段 8 MiB、每来源 32 MiB、最多 14 个自然日的轮转。操作结束时写结果，周期数据在内存汇总后写入有界后台队列。队列拥挤时沿用故障和终态优先策略。
- 新增字段限固定事件码、有限枚举、受控数字及随机诊断标识。波形和患者、检查、账号标识、请求体、凭据、绝对路径、异常原文均排除在新事件外。取件沿用管理员权限。
- 采集和保存结果仍由现有业务状态判定。新增计时或日志失败时丢弃诊断数据并保留业务结果。所有回归使用隔离目录及合成或测试设备数据。

## 任务 1　定义事件和诊断包字段

涉及 `backend/src/eeg_backend/runtime/diagnostics.py`、`backend/src/eeg_backend/application/diagnostics.py`、`client/diagnostics.cjs`。

- [ ] 列出启动、采集、回放和导出事件的字段、单位、范围和结果枚举。继续使用 `run_id` 串联桌面与后端，使用 `acquisition_diagnostic_id` 串联采集故障、结束和恢复。对已有事件加可选字段，原有 JSONL 行继续可读。
- [ ] 同步写入器与读回过滤规则。性能数据写入现有 `events.jsonl`，沿用 `manifest.json` 的覆盖范围、缺失来源和构建信息。队列满和写失败沿用现有丢弃计数。
- [ ] 扩展 `backend/tests/test_diagnostics_storage.py`、`backend/tests/test_diagnostics_api.py` 和 `client/diagnostics.test.cjs`，覆盖旧日志读回、新字段在 ZIP 中保留、越界数据被过滤、队列拥挤优先保留故障，以及系统诊断包的权限和内容范围。

**验收**　同一时段可同时导出旧日志和新增事件。用合成敏感值验证新事件和系统诊断包字段边界。

## 任务 2　记录启动和资源占用，补齐 Linux 入口

涉及 `client/main.cjs`、`client/diagnostics.cjs`、`backend/src/eeg_backend/runtime/desktop.py`、`backend/src/eeg_backend/main.py`、`scripts/linux/server.py`、`scripts/deploy-linux.py`。

- [ ] Electron 在现有启动及重连入口测量后端启动到实例核验通过的耗时，按尝试记录一次成功或失败结果。保留现有进程退出和页面加载失败事件。
- [ ] Linux Web 在获得现有数据目录独占锁后初始化 `DiagnosticWriter`，通过 `create_app` 注入。首次通过现有就绪探测时记就绪耗时，探测结果沿用现有判定。启动异常记录固定阶段，关闭时按现有超时收尾。Linux 部署制品复用现有构建标识格式，服务运行时只读取已打包的元数据。用现有 systemd 账号及隔离数据目录验证。
- [ ] 利用 Electron 进程统计和 Python 现有 `psutil` 记录 CPU 与内存摘要。按进程角色归并，复用现有磁盘空间检测结果。试点采样周期为 60 秒，采样失败或进程退出时缺测留空。采样器随进程回收。
- [ ] 在桌面诊断测试和 `scripts/linux/test_deploy.py` 覆盖启动成功、启动失败、重连和退出。Linux 管理员可导出只有后端来源的系统日志。检查重启前后的日志、存储位置和目录权限。

**验收**　区分后端启动慢、启动失败和运行中退出，且能从对应运行时段取得资源摘要。

## 任务 3　记录采集完整性和保存性能

涉及 `backend/src/eeg_backend/acquisition/worker.py`、`backend/src/eeg_backend/acquisition/recording.py`、`backend/src/eeg_backend/application/acquisition.py`。

- [ ] 在现有采集消息上增加一次首有效样本回执。父进程记录受理开始到收到首个已进入记录路径的有效样本回执的耗时。以再次收到同类回执时保持原值、已启用或未启用预览都能取到计时为验收条件。
- [ ] 复用 AB-32 `missing_sample_count` 和 worker 已有的 `preview_skipped_batches`。在原有批次与终态上汇总设备缺样、预览队列跳过、接收样本和已刷盘样本。进程退出时只记录可确认的数值，恢复结果沿用相同诊断 ID。
- [ ] 按现有停止转换记录耗时。手动停止从命令受理计时，自动停止从收到停止状态计时，成功以检查索引提交为终点，失败以终态为终点。继续用 `recording_finalized` 和 `index_committed` 反映两个保存阶段。
- [ ] 在 `backend/tests/test_acquisition_worker.py`、`backend/tests/test_acquisition_sessions.py`、`backend/tests/test_diagnostics_events.py` 覆盖预览拥堵、活跃断流、正常暂停、磁盘写失败、索引失败和重启恢复。用同一合成输入核对已保存的样本数和记录校验结果。

**验收**　诊断包能判断故障发生在设备、写盘、校验、建索引还是显示；异常断流但历史片段可保存时，结束原因和保存结果都能读到。

## 任务 4　记录实时预览与回放性能

涉及 `frontend/src/waveform/usePlaybackSession.ts`、`frontend/src/components/busi/records/RecordPlaybackView.vue`、`frontend/src/components/busi/acquisition/EegWaveform.vue`、`frontend/src/components/busi/acquisition/RealtimeAcquisitionView.vue` 和本地诊断 API。

- [ ] 回放打开测量到首个样本窗口就绪，播放及有效定位分别测量到当前操作实际绘出含样本的首帧。按现有定位修订配对迟到响应和绘制结果，正常的零秒空白、暂停和后台隐藏不作为卡顿样本。
- [ ] 实时预览根据实际有效绘制计算间隔。前台活跃时按窗口累计帧数、最长间隔和离开缓冲区的等待时长；在窗口结束时提交摘要。观察数据不改变画布渲染或样本读取节奏。
- [ ] 增加受限的同源摘要接收接口，建议路径 `POST /api/diagnostics/performance`。沿用已登录会话校验和同源约束，只接收固定操作或摘要类型及有界数字。请求体上限建议 1 KiB，按会话和进程限制频率，并控制限流状态总量。使用短超时的后台请求，退出登录、重新定位或卸载页面时丢弃过期的测量。系统日志读取和导出仍走现有管理员 API。
- [ ] 复用 `frontend/tests/fixtures/waveformTrace.ts`，在回放、采集及波形节奏用例覆盖首次有效绘制、慢预读、连续定位、暂停和后台窗口。接口测试覆盖未登录、非同源、未知字段、超限以及正常摘要。模拟上报超时并检查业务体验。

**验收**　从摘要能判断等待发生在样本窗口还是绘制阶段，已有回放游标、定位响应和预览行为通过回归。

## 任务 5　记录导出生成和终态

涉及 `backend/src/eeg_backend/application/exports.py`、`backend/src/eeg_backend/exports/worker.py`、`frontend/src/stores/useRecordExport.ts` 和现有保存入口。

- [ ] 复用导出任务受理、首次进程进度和终态。记录受理至首个进程进度、首个进度至终态及总耗时。首次进度前失败时将分段耗时留空。服务端仍按单任务规则受理，前端按现有重试流程统计首次提交至受理的等待和繁忙重试次数。
- [ ] 文件生成记录 `ready`、失败或取消。工作站保存记录现有保存入口返回的成功、取消或失败。用现有随机任务 UUID 派生专用诊断 ID，在生成日志和保存摘要中关联。仅记录实际完成的阶段，每个阶段按现有终态计一次。
- [ ] 扩展 `backend/tests/test_export_manager.py`、`backend/tests/test_export_api.py`、`frontend/tests/record-export.spec.ts` 和 `client/record-save.test.cjs`，覆盖慢生成、繁忙重试、取消、生成成功后保存失败及同键重复请求。

**验收**　一次导出可核对生成终态和适用的桌面保存结果，取消能够从故障中识别。

## 任务 6　串通现场处置和交付验证

- [ ] 按既有「日志管理 → 系统日志 → 导出诊断包」验证 Windows 保存 ZIP 及 Linux 浏览器下载。管理员日常通过现有采集提示和消息中心处理故障与磁盘、服务、审计状态。耗时、计数和受控错误码通过诊断包取件。沿用现有页面、公共组件和交互。
- [ ] 同步 `docs/develop/interface/python-backend.md` 和 `docs/deployment.md` 的日志来源、字段、单位及取件方法。只有桌面桥接发生变化时同步 `docs/develop/interface/electron-bridge.md`。
- [ ] 运行 `npm run test:backend`、`npm run lint:backend`、`npm run build`、相关 Playwright 用例、`npm run test:desktop`、`npm run test:electron` 和 `npm run test:linux-deploy`。用 Windows 安装版、真实 AB-32 和目标 Linux 环境验证采集、断连、回放、导出及本地取件，交付时列出实际通过与待实机验证项。
- [ ] 用固定夹具做诊断启停对照，覆盖日志目录不可写、队列满、慢预览及预期退出。核对原始样本数、块校验、检查索引和任务终态一致，记录回放首帧、保存耗时和资源占用的对照值。长期压力门槛待稳定基线后冻结。

**一期完成标准**　用正常采集、采集中断后恢复、回放慢读和导出失败四类场景取件。每个场景能用诊断包解释发生时间、版本、关键耗时、失败阶段和业务结果；包内容通过权限和字段校验。

**实施顺序**　任务 1 固定共同字段和取件契约。任务 2 至 5 分别交付启动、采集、显示和导出诊断。任务 6 在各链路完成后验收。60 秒采样周期、1 KiB 摘要上限和上报限额属于一期建议值，按隔离环境验证结果收敛。

## 分支执行记录

- 本地实施分支为 `feat/observability-phase-1`。在 macOS 上运行 Electron 源码冒烟，验证桌面共用的取件逻辑及 60 秒资源采样。Linux Web 入口通过本机回环进程验证健康检查、摘要上报、ZIP 下载和 SIGTERM 正常关停。
- 模拟 AB-32 的固定数据夹具在启停诊断时产生相同的样本、时间戳和块校验内容。保存计时覆盖手动停止后的采集进程回执等待，排除更早的暂停时段。
- 自动化验证通过后端 802 项、相关 Playwright 用例 50 项、Electron 单测 74 项及源码冒烟。前端构建、后端静态检查、桌面、Linux 部署和安装包配置检查通过。Windows DPAPI 用例在 macOS 按平台跳过。
- Windows x64 安装版、真实 AB-32 和目标 Linux systemd／Nginx 环境中的安装、权限、长时表现属于实机验收项。
