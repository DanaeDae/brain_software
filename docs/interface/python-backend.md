# Python 后端接口

本文记录当前源码中的公开接口，供前端和桌面宿主调用。以 `backend/src/eeg_backend/api/`、`main.py` 和对应模型为准；源码变动时同步本文。旧协议文档可能包含已移除功能，例如工作方案接口不在当前路由中。

## 访问约定

- Electron 主进程启动本机 Python 服务，前端加载服务提供的页面；开发环境通常由 Vite 将 `/api` 代理至本机后端。实际地址和端口以运行状态及 `/api/health` 为准。
- 除明确注明的例外，业务接口需要登录 Cookie `eeg_session`；管理员接口还要求 `role=admin` 且已完成首次改密。待改密账号可调用登录、会话查询、修改密码和退出登录，普通业务会被拒绝。
- 非 GET/HEAD/OPTIONS 请求须带 `X-EEG-Client: desktop`；如存在 `Origin`，须位于服务配置的允许列表。这个请求头不是身份认证。前端 `src/api/client.ts` 统一附带请求头、Cookie、超时和错误转换。
- 常见状态：200 成功、201 创建、202 任务已接收、204 成功无响应体；400 输入/操作错误、401 未登录或凭据错误、403 权限/来源不符、404 不存在、409 冲突、422 格式或验证错误、429 登录锁定、503 服务不可用。实际可用状态取决于接口。错误通常为 `{"detail":"说明"}`；采集和导出错误还可能包含 `code`。不要将响应体当成固定字符串格式。
- 除文件下载、HEAD、204 和 WebSocket 外，接口通常收发 JSON。时间戳字段一般是 UTC Unix 秒；日期字段为 `YYYY-MM-DD`，患者日期筛选按北京时间处理。

## 服务与认证

| 方法和路径 | 请求 / 行为 | 成功响应与权限 |
| --- | --- | --- |
| GET `/api/health` | 无 | `status`、`database_path`、`backend_url`；桌面上下文额外带 `product`、`protocol`、`instance_id`。数据库未就绪返回 503；无需登录 |
| POST `/api/auth/login` | `username`、`password` | 用户 `id`、`username`、`role`、`must_change_password`；设置 HttpOnly、SameSite=Strict、Path=/api 的 Cookie |
| GET `/api/auth/me` | Cookie | 返回当前用户，允许待改密账号调用 |
| POST `/api/auth/change-password` | `current_password`、`new_password` | 204；仅允许须强制改密的当前账号，成功撤销其全部会话，需要重新登录 |
| POST `/api/auth/admin-change-password` | `current_password`、`new_password` | 204；已登录管理员修改自己的密码，撤销管理员全部会话，活动采集返回 409 |
| POST `/api/auth/logout` | Cookie | 204，撤销当前会话；普通用户有活动采集时返回 409 |

登录账号兼容 1–64 位 ASCII 字母、数字、`_`、`-`，登录密码兼容 1–128 位 ASCII 字母、数字、`_`、`-`。新设密码为 8–32 位 ASCII 字母和数字，须同时包含两者且不能与账号相同。锁定策略等见 `contracts/auth.md`。

## 医师账号管理

以下均要求管理员会话。账号对象为 `{id, username, active, role}`，列表包含管理员和医师，管理员置顶；创建、重置和启停仍只针对医师。

| 方法和路径 | 请求 / 行为 | 成功响应 |
| --- | --- | --- |
| GET `/api/admin/users` | 无 | 200，管理员与医师账号数组 |
| POST `/api/admin/users` | 仅 `{username}` | 201，账号对象，初始密码为账号名，首次登录须改密。重名 409 |
| PUT `/api/admin/users/{user_id}/active` | `{active: true/false}` | 204；停用会撤销该账号会话 |
| POST `/api/admin/users/{user_id}/reset-password` | 无请求体 | 204；密码重置为该账号名，清除登录锁定，标记待改密并撤销该账号的全部会话 |

新账号为 4–20 位 ASCII 字母、数字、下划线或短横线，不允许纯数字、句点及保留名 `admin`、`root`、`test`（大小写不敏感）；不支持敏感词过滤。密码规则同上。

## 患者与记录

| 方法和路径 | 请求 / 行为 | 成功响应 |
| --- | --- | --- |
| GET `/api/patients` | 可选 `keyword`（姓名或患者 ID）、`patient_id`、`name`、`created_from`、`created_to`、`assessment_from`、`assessment_to`、`page`、`page_size` | `{items,total,page,page_size}` |
| POST `/api/patients` | 必填 `name`、`birth_date`、`sex`；可选 `disease_type`、`onset_date`、`clinical_notes`；支持 `X-Idempotency-Key` UUID 和 `confirm_duplicate=true` | 201，患者详情；同名需确认时返回 409；相同请求键和内容返回原结果 |
| POST `/api/patients/delete` | `{ids:[患者ID,...]}`，1–100 条 | 204，逻辑删除 |
| GET `/api/patients/{patient_id}` | 患者 ID | 200，患者详情 |
| GET `/api/patients/records` | 可选 `patient_id`、`patient_name`、`eeg_number`、`device_name`、`recorded_from`、`recorded_to`、`page`、`page_size` | 分页记录 `{items,total,page,page_size}` |
| GET `/api/patients/{patient_id}/records` | 患者 ID | 200，记录数组 |
| GET/HEAD `/api/patients/{patient_id}/records/{record_id}/download` | GET 下载；HEAD 检查 | 文件响应；HEAD 无文件内容 |
| DELETE `/api/patients/{patient_id}/records/{record_id}` | 记录 ID | 204，逻辑删除 |
| GET `/api/patients/{patient_id}/records/{record_id}/configuration` | 查询历史检查配置 | `device_id`、`device_snapshot`、`legacy_device_name`、`channel_count`、`sample_rate` |

患者 `sex` 取 `male`、`female` 或 `unknown`；`name` 长度 1–64；出生日期不能在未来，发病日期不能早于出生或晚于今天。分页从 1 开始，默认每页 20，最大 100。患者 ID 由服务端分配。记录包含设备名、脑电图号、起止时间、时长、通道数、采样率、文件名、大小与可用状态；内部存储路径不在记录对象中暴露。采集产生的记录下载/删除还会校验所属账号。

## 设备

| 方法和路径 | 请求 / 行为 | 成功响应 |
| --- | --- | --- |
| GET `/api/devices` | 可选 `include_disabled=true`，默认不返回停用设备 | 200，设备数组 |
| POST `/api/devices` | 设备输入 | 201，设备对象 |
| PUT `/api/devices/{device_id}` | 完整设备输入 | 200，更新后的设备对象 |

设备输入必填 `name`、`device_type`、`channel_count`、`default_sample_rate`；可选 `serial_number`、`ip_address`、`disabled`。通道数和采样率为正整数，IP 须为有效 IPv4/IPv6。输出包含 ID、创建/更新时间、停用时间以及 `connection_supported=false`、`connection_status=not_connected`。此接口维护设备档案，不能证明硬件已连接。

## 采集会话

接口前缀 `/api/acquisition/sessions`。除 `exit-status` 外需有效登录并校验会话归属。

| 方法和路径 | 请求 / 行为 | 成功响应 |
| --- | --- | --- |
| POST 前缀本身 | 必填 `patient_id`、`request_key`（UUID）、`channel_count`、`sample_rate_hz`、`gain`、`reference`。选填参数见[采集会话接口](../develop/interface/python-backend.md#采集会话) | 201，`preparing` |
| GET `/active` | 无 | 当前账号活动会话或 `null` |
| GET `/exit-status` | 无 | `{active:boolean}`，非身份信息；待首次改密账号返回 403 |
| GET `/{session_id}` | 会话 ID | 会话状态 |
| POST `/{session_id}/start` | 开始采集 | 会话状态 |
| POST `/{session_id}/stop` | 停止采集或取消准备 | 活动会话先返回 `stopping` |
| POST `/{session_id}/markers` | `{value: 非零有限数字}` | 204 |
| WebSocket `/{session_id}/stream` | 合法 Origin、Cookie 和会话归属 | 持续推送 descriptor、state、preview |

会话对象包括 `id`、`state`、`patient_id`、`descriptor`、`snapshot`、`sample_count`、`started_at`、`ended_at`、`error`、`source_type`；状态包括 `preparing`、`ready`、`recording`、`stopping`、`completed`、`cancelled`、`failed`、`interrupted`。WebSocket 消息格式为 `{schema_version:1,session_id,type,payload}`，无效身份或来源以 1008 关闭。预览可能跳批。实时采集需要已配对的 AB‑32，采集类型为 `ab32_test`。

## 导出任务

| 方法和路径 | 请求 / 行为 | 成功响应 |
| --- | --- | --- |
| POST `/api/patients/{patient_id}/records/{record_id}/exports` | `{format:"edf"或"bdf", request_key: UUID}`；format 默认 edf | 202，导出任务 |
| GET `/api/exports/{job_id}` | 查询当前用户的任务 | 200，任务状态 |
| DELETE `/api/exports/{job_id}` | 取消任务 | 200，任务状态 |
| GET `/api/exports/{job_id}/download` | 下载已就绪结果 | 文件响应 |

支持导出已完成的 AB‑32 测试记录和旧版 `synthetic` 内部记录。详见[导出任务接口](../develop/interface/python-backend.md#导出任务)。

## 系统和设置

| 方法和路径 | 请求 / 行为 | 成功响应 |
| --- | --- | --- |
| GET `/api/settings/institution` | 读取机构设置 | `institution_name`、`department_name`、`updated_at`、`updated_by` |
| PUT `/api/settings/institution` | `{institution_name,department_name}`，各最多 128 字符 | 更新后的机构设置 |
| GET `/api/system/info` | 读取产品发布信息 | `product_version`、`released_at`、`components`（frontend、backend、desktop 的版本） |
| GET `/api/system/controls` | 读取系统控制状态 | `platform`、`volume`、`displays`、`brightness_reason` |
| GET `/api/system/controls/information` | 读取系统信息 | CPU、内存、分辨率、系统、计算机名、网络信息及 `reason` |
| GET `/api/system/controls/disk` | 数据目录所在磁盘 | `total_bytes`、`used_bytes`、`available_bytes` |
| PUT `/api/system/controls/volume` | `{value,device_id}` | 音量实际读回状态 |
| PUT `/api/system/controls/brightness` | `{value,display_id}` | 显示器亮度实际读回状态 |

音量/亮度 `value` 为 0–100 整数；不支持、设备变化和读取失败不能当成成功，具体返回状态参照 `contracts/system-controls.md`。Electron 环境的系统信息和磁盘容量优先由 Electron 读取，失败或字段缺失时回退以上 Python 接口。

## 代码与协议参考

- 服务入口：`backend/src/eeg_backend/main.py`；接口实现：`backend/src/eeg_backend/api/`；模型：`backend/src/eeg_backend/domain/`。
- 前端封装：`frontend/src/api/`；系统信息适配：`frontend/src/platform/systemInformation.ts`。
- 更详细的输入及行为：`contracts/auth.md`、`contracts/patients.md`、`contracts/system-controls.md`。历史文档与现行代码冲突时应以代码和测试为准。
- FastAPI 默认提供 `/openapi.json` 和 `/docs`；实际可访问性取决于运行模式与前端静态资源挂载，不能替代部署环境的访问控制。
