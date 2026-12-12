# 日志管理实施计划

**目标** 在管理后台提供一个日志管理入口，默认展示行为日志，并在桌面端按时间导出系统日志 ZIP。

**设计** [日志管理设计](../specs/2026-11-17-log-management-design.md)

1. 更新 `frontend/tests/system-logs.spec.ts` 和 `frontend/tests/security-audit.spec.ts`，覆盖导航、默认页签、返回已有筛选、旧路由、管理员限制和自定义导出时间。先在旧实现上运行测试。
2. 在 `frontend/src/views` 组合现有两页的内容。由新页面负责后台布局和 `ElTabs`，保留各页的查询、弹窗和导出逻辑。更新管理导航和路由，使用 `/admin/logs` 作为入口，`?tab=system` 定位系统日志。
3. 更新 `client/smoke.cjs` 中的入口并核对实际写出的诊断 ZIP。运行日志和后台相关 E2E、UI Token 检查、前端构建和桌面测试。
