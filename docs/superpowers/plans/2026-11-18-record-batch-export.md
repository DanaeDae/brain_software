# 历史检查选择与批量导出 Implementation Plan

> 历史方案：文件夹导出已由用户明确撤回，当前实施参考 `2026-11-18-record-save-as-zip.md`。以下保留当时验证记录。

> **For agentic workers:** Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 历史检查支持选行，标题右侧回放与 EDF/BDF 单条/批量文件夹导出。

**Architecture:** 复用 AppTable/ElCheckbox、AppDialog/ElRadio/ElProgress 与现有 EDF/BDF 后端任务。前端串行生成、下载至一次授权的目录，Electron 使用绑定当前登录身份的目录令牌；不改信号处理与后端接口。

**Tech Stack:** Vue 3、Element Plus、File System Access API、Electron、现有 Python 导出服务。

**Spec:** 本轮用户需求：选行；移除行内回放/下载；标题右侧回放与导出；两格式卡片；选择文件夹；独立进度窗；完成关闭且 Message。

## Global Constraints

- 复用现有组件、Token、鉴权、EDF/BDF 导出；不新增公共 UI 组件和 Token，不同步 UI 规范。
- 回放仅限一条可回放记录；导出仅限有数据且支持转换的记录。重新查询、翻页、刷新清空选择。
- 目录仅在明确点击导出后选择；取消不创建任务。全程串行生成，每条保存完成/失败均清理任务。
- 原始文件不可修改，同名不覆盖；目录能力绑定登录身份；离开页面停止后续任务、清理能力。
- 全部成功才提示“文件导出成功”；失败保留可理解的错误与已完成计数，不报告整批成功。

## Review Focus

- 单条回放/多条禁用、复选框和行高亮、筛选后无隐藏选择。
- 文件夹取消/不支持/权限撤销、会话过期不得继续写文件。
- 部分成功后失败、取消与迟到任务响应，已保存文件保留且剩余任务不启动。
- 同名与异常文件名、跨目录/跨身份能力误用，不覆盖已有文件。
- 窄屏格式卡片、键盘选择、长检查号和进度可读。

### Task 1: 数据管理选择与导出流程

**Files:** DataManagementView.vue、RecordExportDialog.vue、useRecordExport.ts、platform/recordSave.ts、platform/systemInformation.ts；前端 record-export/data-management/playback 相关测试。

- [x] 写核心选择与批量文件夹导出测试并观察失败。
- [x] 复用患者表格复选框和 selected 行样式，将回放/导出移至标题右侧。
- [x] 将原导出弹窗改为格式卡片与独立进度窗；复用现有浏览器流式写入，新增目录目标；串行生成及总进度。
- [x] 验证真实 EDF/BDF、取消/失败/部分完成/身份变化和目录命名冲突。

### Task 2: 原生目录保存能力（独立并行）

**Files:** client/record-save.cjs、main.cjs、preload.cjs、相关单元/冒烟测试、electron-bridge.md。

**Interfaces:** chooseRecordingDirectory() -> selected directoryId/cancelled/failed；saveRecordingToDirectory({directoryId,url,filename}) -> saved/cancelled/failed；releaseRecordingDirectory(directoryId) -> void。

- [x] 原生目录权限、流式保存与同名保护测试红绿验证。
- [x] 受限目录令牌、原生文件夹对话框及身份校验；保留既有单文件保存。
- [x] 桌面测试；根任务构建后执行冒烟。

### Task 3: 集成和视觉验证

- [x] 更新受影响前端回归及组件引用，不改变回放功能。
- [x] 构建、ui:check、相关 E2E、桌面测试、原生冒烟。
- [x] 检查真实桌面/窄屏截图；交付截图与测试限制，不部署或提交无关改动。


## 完成与验证记录

- 复用既有 ElCheckbox/选中行样式、AppDialog、ElRadio、ElProgress、AppIcon 与既有 EDF/BDF 转换任务；未新增公共组件、Token 或修改 UI 规范。
- 回放/下载移出行操作；回放单选，导出单选或本页多选；查询/翻页/刷新清空选择。格式卡片确认后选择文件夹，一次授权完成串行批次，独立进度窗完成关闭并 Message。
- 补充前一转换进程退出期间的短暂 409 忙碌重试；浏览器与原生目录保存均保护已有同名文件，原生授权撤销触发仅删除本次发布的文件。失败进度按实际完成数量停留，不将失败的最后一条计为100%。
- 浏览器 File System Access 没有原子 create-new：对获取句柄时已被其他程序填充的候选文件跳过，不删除该文件；无法保证外部程序同时创建空文件的绝对原子隔离。
- 验证：49 项既有页面/回放/测量/事件/采集/窗口回归通过；14 项导出选择/单条/批量/取消/部分失败/身份变化/迟到任务/真实 EDF+BDF 测试通过；16 项桌面启动/部署测试及54项客户端单元通过；完整 Electron 冒烟通过；ui:check、前端构建、原生语法及 diff 检查通过。
- 独立审查复现并修复原生异步发布期间撤销权限、浏览器探测与创建之间出现同名文件两项问题。
- 真实截图：`/Users/admin/.codex/visualizations/2026/11/18/01a1ec44-6ef2-7ba0-9574-8298b3dcbbbe/batch-export/`。
- 未执行 Windows 安装包/实机文件夹窗口或真实 FAT/exFAT 媒体验证；原生冒烟运行于当前 macOS，文件夹选择器用自动化桩，FAT/exFAT 分支以故障注入单元测试验证。未部署 .debug、未提交或推送。
