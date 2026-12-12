# 默认配色和标记显示实施计划

> 使用Superpowers executing-plans与TDD在当前会话实施，最后一次独立审查；不提交推送。

**目标：** 新事件默认颜色避重并尽量区分，首次播放显示历史标记，频繁打标名称不再静默消失。
**架构：** 新增私有纯函数配色/名称布局；既有组合函数改为分块预读；Overlay报告名称行数，父布局同步坐标。
**技术栈：** Vue/TypeScript、Element Plus、Playwright。
**设计：** docs/superpowers/specs/2026-11-05-event-colors-marker-visibility-design.md（用户授权、分行方案已确认）。

## Task 1：动态默认配色
- [x] 颜色纯函数与界面失败测试：40个新增默认色唯一、白底清楚、大小写避重、同列表确定性、草稿/保存重开。
- [x] 实现events/colors.ts并接入SystemEventsPanel.add，原颜色/手动选择不变。
- [x] 配色和设置相关回归、真实截图。

## Task 2：播放分块预读
- [x] 首次从0播放、跨块前读到历史标记、未来不绘制、慢读取不逐帧取消、定位取消旧响应失败测试。
- [x] 修改usePlaybackEventMarkers，当前块/邻块预读、连续块切换排队、保留轮询/版本/本地写入保护。
- [x] 同步及回放相关回归。

## Task 3：名称实际宽度、自动分行与极密计数
- [x] 短名称不误隐藏、密集分行、极密可展开全部/选中名称、边缘居中与测量坐标失败测试。
- [x] 新增waveform/eventLabels.ts，Overlay测量实际文字并缓存，最多4行，报告父header行数，复用Dropdown列表。
- [x] 调整父布局与测量最小顶边、清理监听，保存真实宽窄屏/极密截图。
- [x] 全部相关浏览器、UI、类型/构建、diff与独立审查，修复重要问题，交付未实机验证边界。

验证完成：45/45相关浏览器测试通过；UI规范、类型与生产构建、git diff --check、Impeccable检查通过。独立最终审查Important 1已以失败测试修复，未留下minor或未裁定事项。实际宽窄屏、分行、极密菜单滚动与长名称截图保存在本计划workspace的qa/index.html。未运行Electron实机、触摸操作或采集设备验证（本次仅前端）。按既有约定保留当前分支和工作区，不提交推送。
