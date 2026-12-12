# Settings Screen Calibration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将实体尺校准迁移至设置，默认横向且横纵共用，支持独立调整。
**Architecture:** 扩展已有校准存储为双轴，提取已有标尺到设置业务弹窗，回放仅消费比例。
**Tech Stack:** Vue 3、Element Plus、Canvas、Playwright。
**Spec:** docs/superpowers/specs/2026-11-04-settings-screen-calibration.md

## Global Constraints
- 不改变实时采集、后端、Electron 桥接、版本或发布。不提交混合工作区。
- 70–400%，步进 0.1%；10 mm 通道、50 µV/mm → ±250 µV。
- 复用现有组件和 Token，无新公共样式。

## Review Focus
- 旧版纵向校准不能误当成横向有效值。
- 独立保存不能覆盖另一方向或其他屏幕。
- 存储失败、切屏、缩放不能虚构成功。
- 高比例和窄屏标尺不能被 CSS 缩放而失真。
- 同窗口消费刷新不能影响采集或导致回放继续以错误比例播放。

### Task 1: 设置校准与回放消费者
**Files:** 修改 waveform/screenCalibration.ts、patients/RecordPlaybackDialog.vue、settings/SystemControlsPanel.vue；新增 settings/ScreenCalibrationDialog.vue；更新 component-lab/examples.ts、tests/screen-calibration.spec.ts、tests/playback.spec.ts（均位于 frontend）。同步 docs/UI/ui-tokens.md 与 docs/develop/eeg-reference-guide.md。
**Interfaces:** readScreenCalibration(context) → {horizontal:number|null,vertical:number|null}；saveScreenCalibration(context, calibration) 保存双轴且通知同窗口。回放分别使用两个方向，未校准回退 CSS 逻辑毫米。
- [x] RED：设置入口默认横向、默认共用；取消/保存失败无应用；保存独立纵向保留横向；重新打开保持校准状态；窄屏/高比例标尺真实几何；显示上下文变更拒绝保存。
- [x] RED：存储兼容旧纵向，双轴隔离，非法数据拒绝；迁移原回放测试至设置入口并检查校准后扫描速度与通道高度。
- [x] 执行相关 Playwright 测试确认失败原因为缺失设置入口/双轴接口。
- [x] GREEN：扩展存储，迁移标尺业务 UI，接入设置忙碌状态和回放消费；同步文档。
- [x] 运行校准/回放/设置/系统控制/组件工作台测试，截图检查宽窄屏。
- [x] npm test、npm run test:desktop、git diff --check，核对采集组件与备份完全一致。
- [x] 独立审查本次相对备份的差异，处理实质问题。保留未提交更改，不做分支合并。
