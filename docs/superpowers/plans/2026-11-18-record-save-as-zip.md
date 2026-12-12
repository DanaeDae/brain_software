# 检查单条与 ZIP 批量另存为 Implementation Plan

> **For agentic workers:** Use executing-plans for the frontend and dispatching-parallel-agents for independent backend/native tasks.

**Goal:** 单条 EDF/BDF 另存为，多条 EDF/BDF 打包为一个 ZIP 后另存为；浏览器和 Windows 客户端均允许保存到下载目录。

**Architecture:** 保留选行、格式卡片及进度界面，移除文件夹授权流。浏览器用 showSaveFilePicker；客户端通过身份绑定的预选文件令牌在生成前显示原生另存为。批量转换及 ZIP 打包复用现有后端导出管理器与转换器，返回一次性文件流。

**Tech Stack:** Vue 3、Element Plus、现有 EDF/BDF Python 转换、stdlib zipfile、Electron。

**Spec:** 用户明确选择：单条另存为；批量 ZIP 另存为；浏览器与 Windows 保持一致且能保存到下载目录。

## Global Constraints

- 复用现有 Token/UI/EDF/BDF 代码；不改原始数据或回放，不新增依赖。
- 先文件选择，取消不生成任务；结果就绪后写指定文件；只有确认写入成功才 Message。
- 批量任务校验全部检查，统一进度和取消，失败不生成部分成功 ZIP，临时结果即时清理。
- 原生预选文件路径仅保存在主进程、绑定身份/发送方；网页不接受原始文件路径。
- 单条保留检查编号文件名；批量ZIP内部各文件安全命名、同名加序号。
- .debug部署不属于本次授权范围；不提交或推送无关已有改动。

## Review Focus

- 下载目录单文件授权可用；完全不请求目录授权。
- 取消另存为不创建任务，身份变化/关闭/迟到响应均停止保存并清理。
- ZIP 中 EDF/BDF 文件头、记录数量、名称和原始信号正确。
- 全部记录在创建/查询/下载校验；删除或越权任一记录不得下载归档。
- 批量内存/磁盘/取消有界；保留原文件；失败或保存失败不提示整批成功。

### Task 1: 前端统一文件保存与 ZIP 任务

**Files:** frontend/src/platform/recordSave.ts、systemInformation.ts、stores/useRecordExport.ts、api/exports.ts、types/exports.ts、RecordExportDialog.vue；record-export/window-controls 相关测试与fixtures。

- [x] 新建单条和批量 ZIP 文件另存为测试，观察旧目录流程失败。
- [x] 删除文件夹授权适配，复用流式文件保存，添加预选原生文件能力。
- [x] 单条调用既有接口；批量调用 POST /api/exports/batch；进度读取聚合状态。
- [x] 验证保存取消、失败、身份变化、真实单条和 ZIP 文件及 UI 截图。

### Task 2: 后端 ZIP 批量任务（独立并行）

- [x] 在既有导出管理器扩展2..100条批量任务、全体校验与幂等键。
- [x] 单 worker 串行转换并流式ZIP，支持 packing 阶段、当前记录和完成数、配额/取消/清理。
- [x] 后端实际归档/鉴权/原始数据不变/故障测试及接口文档。

### Task 3: 原生预选文件能力（独立并行）

- [x] chooseRecordingFile(filename) -> saveId；saveRecordingToFile({saveId,url,filename})；releaseRecordingFile(saveId)。
- [x] 一次性身份绑定、明确覆盖和原子替换；EDF/BDF/ZIP均支持。
- [x] 单元及当前构建冒烟、接口文档；移除已废弃的feature-only文件夹API。

### Task 4: 集成验证

- [x] 独立代码审查、相关前后端回归、构建/UI检查及桌面测试。
- [x] 检查真实截图，交付验证证据与实机限制。


## 完成与验证

- 单条使用既有 EDF/BDF 端点，多条使用一次批量任务生成一个ZIP；保留格式卡片、独立进度与成功 Message。
- 浏览器 showSaveFilePicker(startIn=downloads)，原生 showSaveDialog(defaultPath=app.getPath(downloads)+filename)；取消选择不创建任务。所有生产入口移除目录授权API。
- 原生单次文件能力绑定身份、发送方和会话；选定旧文件原子替换，失败保留原文件；释放能力或退出登录立即终止 fetch/写入流，清理临时文件并释放保存互斥。
- 后端复用 convert_record，顺序转换并流式 ZIP_STORED 打包，包内文件清理、配额/取消/所有源重校验，保留原始记录。批量申请审计复用 export.request 友好标签。
- 验证：19项导出/窗口浏览器测试通过；1项真实数据验证覆盖单条 EDF/BDF及两文件 ZIP，解包检查全部文件头；2项保存窗口默认下载目录/截图测试复跑通过。
- 客户端63项单元及完整Electron冒烟通过；16项桌面启动/部署测试通过。冒烟包含单条与批量 ZIP、下载目录根层文件写入、用户指定名称、覆盖/失败保留/取消、无尽流撤销与保存互斥释放。
- 后端导出/integration回归67项通过，原本一个localhost代理502在NO_PROXY/no_proxy=127.0.0.1,localhost下单独重跑通过；writer/auth/audit49项及既有导出worker/packaging/annotations/layout36项通过；最终批量worker6项、发布时源删除保护和申请审计各1项通过。
- 前端构建、ui:check、负责文件Ruff、原生语法及diff检查通过。全库Ruff受并发出现的无关 backend/tests/test_examination_numbers.py 八项问题阻塞；未修改该文件。
- 独立审查发现并修复原生活动流释放后无法中断问题，4项回归先失败后通过，复审确认清理无需等待响应结束。
- 一次桌面冒烟在重启登录时返回账号密码错误401（导出前）；未改鉴权，重新完整运行通过。记录为间歇性验证现象。
- 真实截图位于 `/Users/admin/.codex/visualizations/2026/11/18/01a1ec44-6ef2-7ba0-9574-8298b3dcbbbe/save-as-zip/`。
- Windows实机保存窗口/安装包未验证；本机Electron运行于macOS，原生保存选择器由自动化桩选择测试Downloads目录。未部署.debug、未提交/推送。
