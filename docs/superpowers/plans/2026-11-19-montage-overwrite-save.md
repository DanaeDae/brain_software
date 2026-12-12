# 导联方案覆盖保存 Implementation Plan

**Goal:** 为已保存导联方案增加直接覆盖保存，并修正另存为弹窗表单的内边距。

**Architecture:** 默认方案继续作为前端虚拟方案。已保存方案使用当前方案 ID 和版本调用现有更新接口覆盖保存。另存为继续生成新 ID 并调用同一接口创建方案，名称弹窗表单增加项目内边距。

**Files:**
- Modify: `frontend/src/components/busi/settings/parts/MontageSettingsPanel.vue`
- Modify: `frontend/tests/montage-settings.spec.ts`

## Steps

- [ ] 在 E2E 中增加已保存方案修改后“保存”启用、发送当前 ID 和版本、保存后回到干净状态的失败断言。
- [ ] 在组件中增加覆盖保存按钮和复用现有 API 的更新逻辑，默认方案保持禁用。
- [ ] 给另存为表单增加 token 内边距并保留现有校验。
- [ ] 运行导联 E2E、UI token 检查、类型检查和前端构建。
