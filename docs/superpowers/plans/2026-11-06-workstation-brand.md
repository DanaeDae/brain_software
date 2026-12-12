# 工作站品牌与账号位置实施计划

> 使用 executing-plans 在当前工作区直接实施；保留既有改动，不提交或推送。

**Goal:** 本地SVG Logo显示在导航上方，账号菜单移到顶部管理入口右侧。
**Architecture:** 两业务页使用相同静态SVG与文字样式，WorkstationHeader添加账号插槽及后台默认账号行为，复用AccountMenu。
**Tech Stack:** Vue、Element Plus、SVG、Playwright。
**Spec:** docs/superpowers/specs/2026-11-06-workstation-brand-design.md

## 任务
- [x] 新增 frontend/tests/workstation-brand.spec.ts：管理员/医生、1440/360宽度验证品牌、位置、菜单及退出；先运行确认失败。
- [x] 新增 frontend/public/aibletech-logo.svg，更新 WorkstationView、DataManagementView、WorkstationHeader、AccountMenu 及 workstation.css；不修改其他业务逻辑。
- [x] 更新现有 ui-design 测试中的头像位置断言与UI规范；运行专项及相关回归，构建、UI检查、桌面测试，检查截图与差异。

## 重点
窄屏Logo不得溢出；管理入口仅管理员可用；后台默认退出处理不得重复；切换业务页后头像始终唯一；菜单可键盘关闭回焦。

## 验证记录

Logo角色/宽窄屏专项4项通过；相关回归54项通过、3项UI规范用例失败，失败均为现有窗口按钮仍携带原生title（本任务未修改其实现）。全量264项启动后按10项失败上限停止：36通过、10失败、218未运行，失败涉及现有采集盒、采集参数、带通方案和面包屑。UI检查、类型检查、前端构建通过；窗口桥测试26项、桌面启动/部署测试16项通过，设计检测无发现、git diff --check通过。只读审查无阻断问题。未执行Windows实机验证，未提交或推送。
