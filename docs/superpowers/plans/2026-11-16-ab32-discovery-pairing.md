# AB-32 Discovery and Pairing Implementation Plan

**Goal** 支持局域网搜索、手动地址查询和单设备本机配对。

**Architecture** FastAPI 使用 AB-32 网络适配器读取设备信息，应用服务通过 SQLite 事务更新设备档案和配对。Vue 复用采集盒设置页面和现有弹窗。

**Spec** [AB-32 设备搜索与配对](../specs/2026-11-16-ab32-discovery-pairing-design.md)

- [x] 用模拟 SSDP/HTTP 响应验证设备来源、标识、控制端口和空电量。实现 Python 适配器。
- [x] 验证接口登录、搜索只读、配对身份复核、替换冲突、档案保留和离线。接入设置路由、事务和审计。
- [x] 验证浏览器自动搜索、手动查询、确认替换及详情电量。接入设置页与接口类型。
- [x] 同步接口文档并运行受影响的后端、前端和桌面自动化验证。
