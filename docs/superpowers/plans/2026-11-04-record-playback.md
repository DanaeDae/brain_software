# Record Playback Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** 数据管理中提供真实持久化模拟检查与可定位、可配置的脑电回放。
**Architecture:** 复用 RecordingWriter 与已完成采集会话生成样本；授权后端读取有界样本窗口；Vue 模态弹窗驱动现有 Canvas 的可选回放模式。
**Tech Stack:** Vue 3、Element Plus、Canvas、FastAPI、SQLAlchemy、NumPy、pyEDFlib。
**Spec:** docs/superpowers/specs/2026-11-04-record-playback-design.md（用户已确认）

## Global Constraints
- 保留现有患者/检查，不覆盖旧占位文件。复用既有数据库结构，不新增迁移。
- 8/250/×8/90 秒、16/500/×12/180 秒、32/1000/×24/60 秒；模拟源始终标识 synthetic。
- 显示默认 50 µV/mm、100 mm/s、10 秒；时间窗 10/15/20 秒；草稿点击应用后生效。
- 无事件标记，无外部标准文件导入，无硬件采集变更；不修改版本。
- UI 使用现有 Token 与公共组件；全屏弹窗与波形组件保持原入口兼容。

## Review Focus
- 非所有者、删除患者与路径越界必须拒绝读取（任务1）。
- 损坏记录与读取过程中变化必须失败，不能伪造数据（任务1）。
- 20秒读取上限、末尾/负索引、不同通道/采样率须保持样本定位（任务1）。
- 连续拖动、关闭、慢响应不得跳回旧位置或泄漏计时器（任务2）。
- 32通道、窄屏与全不选仍保持参数和播放控制可达（任务2）。

### Task 1: 模拟记录与授权窗口读取
**Files:** 创建 application/playback.py、application/playback_demo.py、tests/test_playback.py；修改 api/patients.py、cli.py。
**Interfaces:** seed_playback_examinations(settings, username) -> int；playback_metadata(db, settings, owner_id, patient_id, record_id) -> dict；playback_window(..., start_sample, count) -> dict，返回 first_sample_index/sample_count/eeg。
- [x] 先写 tests/test_playback.py：幂等三条记录，默认通道/频率/增益和尾段读取正确；超限、越权、损坏拒绝；EDF/BDF 独立读回。
- [x] 运行 uv run --project backend pytest backend/tests/test_playback.py -q，确认新接口缺失导致失败。
- [x] 以 RecordingWriter 写有限块信号，保存完整会话/检查/设备关联。窗口按样本偏移读取，指纹缓存受限且授权每次检查。
- [x] 运行同一测试至通过，再运行相关既有患者/导出/演示测试。

### Task 2: 回放 UI 与显示比例
**Files:** 创建 api/playback.ts、components/patients/RecordPlaybackDialog.vue、waveform/playback.ts、tests/playback.spec.ts；修改 AppDialog.vue、EegWaveform.vue、DataManagementView.vue；注册组件局部导入。
**Interfaces:** metadata 含 descriptor/gain/sample_count；窗口接口直接用于 finite window，按当前样本定位渲染。EegWaveform 新增可选 playback 属性，实时入口默认行为不变。
- [x] 先写浏览器测试：单选入口、首窗、播放/暂停、时间定位、应用前后、空通道和窄屏；运行确认回放入口尚不可用。
- [x] AppDialog 可选 fullscreen；Canvas 保留旧 draw 分支，新增有刻度和 min/max 包络的回放分支。支持逻辑毫米比例与内部双向滚动。
- [x] 实现取消请求、序号防旧响应、有限缓存和预取、停等加载、结束重播与卸载清理；标准控件默认/校验与恢复草稿。
- [x] 相关浏览器测试、ui:check、前端构建通过。

### Task 3: 文档、预览及验收
**Files:** docs/develop/interface/python-backend.md、docs/UI/ui-tokens.md；按需 scripts/e2e_backend.py 测试夹具。
- [x] 同步接口与回放交互规则，不新增 UI 数值 Token。
- [x] 填充当前预览账号三条模拟检查，启动本机预览；截图数据管理、回放、参数应用及窄屏。
- [x] 运行相关后端检查、前端验证，执行独立最终代码审阅并修复实际问题。
- [x] 交付截图、预览地址与验证结果，明确未进行 Windows/真实硬件验证。不自动提交、合并或推送。

## 执行记录
- 用户已批准设计。原地复用当前 checkout，新建 codex 分支；不另建工作树或更换运行目录。
- Ruling: 不自动提交，以未提交改动供审阅；本次无需反复确认已批准的实现细节。


## 最终验证记录
- 后端相关测试：64 passed（playback、demo_data、patients、export_api、export_writer、acquisition_recording）。
- 浏览器相关测试：17 passed（playback、data-management、record-export、acquisition）；含 DPR2、最大显示参数、窄屏尺寸、半行滚动高振幅像素回归。
- 桌面测试：16 passed。
- npm run ui:check、npm run build、变更后端文件 ruff 和 git diff --check 通过。
- npm run lint:backend 全量存在35项既有问题；抽查 HEAD 中 auth.py 可复现同样错误。未修改无关模块。
- 本机默认数据目录已为 admin 幂等新增3条 SIMPLAY 检查，原有记录保留。前端5173/后端8000运行，临时隔离截图环境已关闭。
- 实际截图：/private/tmp/eeg-playback-review/{records,playback,playback-applied,narrow,narrow-settings}.png；1440×1000、720×1000，DPR2。运行截图脚本无页面错误、无文档溢出。
- 独立代码审阅发现并修复巨型Canvas内存、幅值校准棒缺失、半行裁切和ElDialog延迟挂载尺寸监听；最终复核通过。
- 未执行 Windows 实机、真实硬件与物理毫米校准。未提交、合并或推送，保留 codex/record-playback 分支待审阅。
