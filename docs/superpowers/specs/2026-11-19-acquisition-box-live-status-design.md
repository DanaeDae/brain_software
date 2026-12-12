# 采集盒实时连接状态设计

## 意图

依据 `docs/interface/下位机对接接口文档.html`，顶部采集盒状态应反映采集前端是否在线，而不是只反映 HTTP 控制面是否能返回 `/description.xml`。状态探测同时读取 `/all` 的 `board_connected` 和 `/tcp` 的 `connected`；调试接口继续逐次实时读取设备接口，并返回设备本次调用的实际字段。

## 目标

- `/api/settings/acquisition-box/status` 使用 `/all.board_connected` 判定 `online`。
- 状态响应增加 `board_connected` 与 `tcp_connected`，其中 `tcp_connected` 来自实时 `GET /tcp`。
- 顶部绿点依据 `board_connected`，并在状态文案中区分数据通道是否已建立。
- 调试诊断不复用顶部状态或缓存；每次调用仍重新核对身份并读取目标接口。

## 非目标

- 不把空闲时 `tcp_connected: 0` 视为设备离线；数据通道只在采集准备阶段建立。
- 不改变采集会话建立、`POST /tcp`、`/stream/start` 的生命周期。
- 不把 `/description.xml`、`/all` 或 `/tcp` 的原始响应写入日志。

## 方案

保留现有 HTTP 控制面和诊断读取边界，在后端状态探测中增加 `/all` 与 `/tcp` 的实时读取；前端状态对象携带两个细分字段，绿点只由 `board_connected === true` 决定，`tcp_connected` 用于状态文案和后续采集就绪判断。其他方案（仅前端调用诊断接口推断状态、或要求空闲 TCP 已连接才显示绿色）分别会产生状态漂移或把正常空闲状态误报为断开，因此不采用。

## 验收

- HTTP 可达但 `/all.board_connected=false` 时，状态 `online=false`，顶部为断开；诊断 `/overview` 仍返回本次真实的 `board_connected=false`。
- `/all.board_connected=true` 且 `/tcp.connected=0` 时，顶部为绿色但文案说明数据通道未建立。
- `/all.board_connected=true` 且 `/tcp.connected=1` 时，状态同时报告数据通道已建立。
- 设备 HTTP 不可达时，状态按现有 `false/null` 语义返回，诊断调用返回受控网络错误。
