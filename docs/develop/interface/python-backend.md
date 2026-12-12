# Python 后端接口

本文记录当前源码中的公开接口，供前端和桌面宿主调用。以 `backend/src/eeg_backend/api/`、`main.py` 和对应模型为准；源码变动时同步本文。旧协议文档可能包含已移除功能，例如工作方案接口不在当前路由中。

## 访问约定

- Electron 主进程以 `desktop-serve --tls` 启动本机 Python 服务。页面与 API 使用 `https://127.0.0.1:<端口>`，采集流使用同端口的 `wss://`。采集流要求当前桌面 HTTPS Origin，写请求携带 Origin 时也只允许该值。登录 Cookie 启用 Secure。Vite 开发代理、旧 CEF 启动和独立三方接口沿用各自的传输配置。
- 除明确注明的例外，业务接口需要登录 Cookie `eeg_session`；管理员接口还要求 `role=admin` 且已完成首次改密。待改密账号可调用登录、会话查询、修改密码和退出登录，普通业务会被拒绝。
- 非 GET/HEAD/OPTIONS 请求须带 `X-EEG-Client: desktop`；如存在 `Origin`，须位于服务配置的允许列表。这个请求头不是身份认证。前端 `src/api/client.ts` 统一附带请求头、Cookie、超时和错误转换。
- 除文件下载、HEAD、204 和 WebSocket 外，接口通常收发 JSON。时间戳字段一般是 UTC Unix 秒；日期字段为 `YYYY-MM-DD`，患者日期筛选按北京时间处理。

## HTTP 状态与错误码

错误响应通常带有 `detail`。采集、导出、数据库等接口还提供可供程序判断的 `code`。例如当天检查号用尽返回 `409`，同时带有 `code=examination_numbers_exhausted`。FastAPI 参数校验的 `detail` 可以是数组，文件错误响应可能没有 JSON 正文。

| HTTP 状态 | 当前服务中的用途 |
| --- | --- |
| `200` | 成功读取或更新，包含列表查询结果为空、成功复用相同标记创建请求等 |
| `201` | 创建患者、账号、设备或标记成功 |
| `202` | 导出、频谱报告或固件等异步任务已受理，处理结果需要读取任务状态 |
| `204` | 操作成功且无响应体，例如注销和逻辑删除 |
| `206` | 支持 Range 的文件下载返回部分内容 |
| `400` | 已登录用户提供的原密码不正确，或下载的 Range 格式错误 |
| `401` | 登录凭据无效，或会话缺失、失效 |
| `403` | 权限不足、首次改密未完成或客户端来源不受信任 |
| `404` | 指定的患者、检查、文件或接口不存在 |
| `405` | 框架拒绝不受支持的请求方法。桌面静态资源模式的 `/api` 兜底可能返回 `404` |
| `408` | 服务端在规定时间内未接收完固件上传 |
| `409` | 资源状态冲突，例如重复账号、事件版本已变更、采集处于活动状态 |
| `413` / `415` / `416` | 固件过大、固件请求媒体类型不支持、文件下载范围不可满足 |
| `422` | 请求参数或业务输入无效，例如采样点超出记录范围 |
| `424` | 依赖的采集盒设备操作失败 |
| `429` | 登录尝试过多、请求限流或任务并发/队列达到上限 |
| `500` | 服务端内部错误，例如无法执行数据库查询、表结构异常或数据库损坏 |
| `503` | 依赖暂不可用，例如数据库等待连接、数据库忙、健康检查未就绪或版本信息读取失败 |
| `507` | SQLite 执行操作时报告所需存储空间不足 |

独立的三方接口还有 `504 export_timeout` 的文件生成超时约定。客户端在三方文件生成期间断开时，服务将 `499 download_cancelled` 用于内部结果及审计。三方接口的状态和错误响应参见[三方对接 v1](third-party-integration.md)。HTTP 状态定义参见 [IANA 注册表](https://www.iana.org/assignments/http-status-codes/http-status-codes.xhtml)、[RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html#section-15)、[RFC 4918](https://www.rfc-editor.org/rfc/rfc4918.html#section-11.5) 和 [RFC 6585](https://www.rfc-editor.org/rfc/rfc6585.html#section-4)。

### 数据库查询与写入

列表或搜索没有匹配项时返回 `200` 和空数组。指定单条资源不存在时返回 `404`。已识别且调用者可处理的唯一性冲突、记录版本冲突沿用业务 `409`。

工作站 HTTP 接口按以下规则处理传到接口边界的数据库异常，响应为 `{"detail":"提示","code":"机器可读错误码"}`。

| 实际情况 | HTTP 状态 | `code` |
| --- | --- | --- |
| SQLite 忙或锁冲突，含 `SQLITE_BUSY`、`SQLITE_LOCKED` 的扩展码 | `503` | `database_busy` |
| SQLAlchemy 等待数据库连接池超时 | `503` | `database_timeout` |
| SQLite 无法打开数据库，或 SQLAlchemy 已将连接标记为失效 | `503` | `database_unavailable` |
| SQLite 返回 `SQLITE_FULL` | `507` | `database_storage_full` |
| SQL 执行、表结构、未知约束、数据库损坏或其他内部错误 | `500` | `database_error` |

数据库错误响应仅提供提示和分类码，处理器日志仅记录分类码和异常类型。`/api/health` 供启动阶段判断就绪，数据库检查失败时返回 `503` 和 `{"status":"unavailable"}`。独立审计存储、三方服务和后台任务各有响应或任务状态约定。数据库错误分类依据 [SQLite 结果码](https://www.sqlite.org/rescode.html)、[Python sqlite3 异常](https://docs.python.org/3/library/sqlite3.html#sqlite3.Error.sqlite_errorcode) 和 [SQLAlchemy 异常](https://docs.sqlalchemy.org/en/20/core/exceptions.html)。错误信息披露参见 [RFC 9457 安全注意事项](https://www.rfc-editor.org/rfc/rfc9457.html#section-5)。

### 请求等待与本地进程

前端对普通业务请求的等待上限为 10 秒，自发送请求起计入等待响应头和读取响应内容的时间。超时触发红色「服务请求超时」提示，前端内部记为 `status=0`。连接失败或请求在发送前被拦截时也可能记为 `status=0`。这些场景没有收到 HTTP 响应时没有服务端状态码。具有专门等待时限的采集盒操作和长时间文件传输按各自约定处理。写请求遇到通信失败或超时时，客户端提示核对操作结果后再重试。

工作站启动时检查本地服务就绪状态。桌面客户端以主进程确认已就绪的后端子进程意外退出为依据，通过红色 AppMessage 展示「本地服务异常，请重新打开工作站」。收到数据库错误响应时，共用请求封装按已知 `code` 提供对应的提示文案。`408` 用于服务端接收请求超时，`504` 按 HTTP 标准用于网关等候上游服务超时。参见 [RFC 9110 §15.5.9](https://www.rfc-editor.org/rfc/rfc9110.html#section-15.5.9) 和 [RFC 9110 §15.6.5](https://www.rfc-editor.org/rfc/rfc9110.html#section-15.6.5)。

## 服务与认证

文件地址接口返回系统配置的固定位置。记录、密钥和日志按目录返回，无需读取文件内容或枚举目录，目录可能在首次写入时创建。

| 方法和路径 | 请求 / 行为 | 成功响应与权限 |
| --- | --- | --- |
| GET `/api/health` | 无 | `status`、`database_path`、`backend_url`；桌面上下文额外带 `product`、`protocol`、`instance_id`。数据库未就绪返回 503；无需登录 |
| GET `/api/heartbeat` | 无 | `status: "ok"` 和当前 `instance_id`。异步返回进程内状态，无需访问数据库或登录 |
| GET `/api/admin/local-service/file-addresses` | 管理员读取当前运行实例的存储位置 | 绝对路径对象，包含 `data_directory`、`database`、`records`、`messages`、`logs`、`exports`，以及可解析时的 `audit`、`keys`。桌面运行时可包含 `desktop_state`，Electron 可包含 `electron_profile`。未登录返回 401，其他账号或待改密返回 403 |
| POST `/api/auth/login` | `username`、`password` | 用户 `id`、`username`、`role`、`must_change_password`、`advanced_access: false`；设置 HttpOnly、SameSite=Strict、Path=/api 的 Cookie |
| GET `/api/auth/me` | Cookie | 返回当前用户、实际强制改密状态及本会话 `advanced_access`，允许待改密账号调用 |
| PUT `/api/auth/debug-mode` | 已完成首次改密的内置 `admin` 账号会话、`{"enabled": true/false}` | 更新当前会话开关，返回与 `/api/auth/me` 相同的会话信息。未登录返回 401，待改密或其他账号返回 403 |
| POST `/api/auth/change-password` | `current_password`、`new_password` | 204；仅允许须强制改密的当前账号（含默认密码且标记为 false 的内置管理员），成功撤销其全部会话，需要重新登录 |
| POST `/api/auth/admin-change-password` | `current_password`、`new_password` | 204；已登录管理员修改自己的密码，撤销管理员全部会话，活动采集返回 409 |
| POST `/api/auth/logout` | Cookie | 204，撤销当前会话；普通用户有活动采集时返回 409；状态检查与撤销共用采集锁，和新建采集互斥 |

强制改密条件为数据库 `must_change_password=true`，或内置 `admin` 账号当前密码仍为 `admin`。内置默认密码按当前密码哈希判断，医师账号在后台新建或重置后设置该标记，以账号名作为临时密码。`POST /api/auth/login` 和 `GET /api/auth/me` 的 `must_change_password` 返回合并后的实际状态。待改密账号无法访问普通业务、管理员操作或采集 WebSocket。内置管理员仍使用默认密码时，清除数据库标记也无法解除限制。此时允许通过 `/api/auth/change-password` 验证当前密码并设置合规新密码，成功后撤销全部会话，使用新密码重新登录。

登录账号兼容 1–64 位 ASCII 字母、数字、`_`、`-`，登录密码兼容 1–128 位 ASCII 字母、数字、`_`、`-`。新设密码为 8–32 位 ASCII 字母和数字，须同时包含两者且不能与账号相同。锁定策略等见 `contracts/auth.md`。

仅内置 `admin` 账号（用户名和角色均为 `admin`）可使用调试暗门。开关随当前会话保留，开关操作计入审计，新会话默认关闭。其他账号的 `advanced_access` 始终为 `false`。`advanced_access` 控制高级工具和后台入口的显示，原有账号角色和业务授权继续生效。

## 医师账号管理

以下均要求管理员会话。账号对象为 `{id, username, active, role}`，列表包含管理员和医师，管理员置顶；创建、重置和启停仍只针对医师。

| 方法和路径 | 请求 / 行为 | 成功响应 |
| --- | --- | --- |
| GET `/api/admin/users` | 无 | 200，管理员与医师账号数组 |
| POST `/api/admin/users` | 仅 `{username}` | 201，账号对象，初始密码为账号名，首次登录须改密。重名 409 |
| PUT `/api/admin/users/{user_id}/active` | `{active: true/false}` | 204；停用会撤销该账号会话 |
| POST `/api/admin/users/{user_id}/reset-password` | 无请求体 | 204；密码重置为该账号名，清除登录锁定，标记待改密并撤销该账号的全部会话 |

新账号为 4–20 位 ASCII 字母、数字、下划线或短横线，不允许纯数字、句点及保留名 `admin`、`root`、`test`（大小写不敏感）；不支持敏感词过滤。密码规则同上。

## 安全审计与管理员消息

以下接口均要求已完成首次改密的管理员会话。

| 方法和路径 | 请求 / 行为 | 结果 |
| --- | --- | --- |
| GET `/api/admin/audit/events` | 可按 `from`、`to`、`actor`、`source`、`action`、`object_id`、`result` 筛选，支持 `page`、`page_size` | `items`、`total`、`coverage_from`、`status` |
| GET `/api/admin/audit/export` | 同一组筛选条件，最多 20,000 条 | 经过完整性校验的 UTF-8 CSV |
| POST `/api/admin/audit/verify` | 核验本机审计链 | `healthy`、`first_invalid` |
| GET `/api/admin/messages` | `page`、`page_size`、`active_only`，可选 `active`、`read`、`kind` | `items`、筛选后的 `total`、全局 `unread` |
| PUT `/api/admin/messages/{message_id}/read` | 标记已读 | 204。故障是否恢复由检测结果决定 |

审计时间使用带时区的 ISO 8601 值。导出使用同一数据库读取快照，并转义表格公式。读取不到审计库或导出无法通过完整性检查时返回 503。文件审计区分请求开始、服务端发送完成、请求范围已发送和中断。发送完成仅表示服务端观察到的响应结果。

`POST /api/auth/logout` 可带 `X-EEG-Logout-Reason: idle` 以记录前端空闲退出。其余情况按主动退出记录。

## 患者与记录

患者七项个人/临床字段由后端 SM4-GCM 保护落库，API 字段和业务响应保持原有明文契约；姓名查询使用带密钥检索索引。密钥缺失、用户不匹配或密文认证失败返回 `503`，不回退明文。口令新格式为 PBKDF2-HMAC-SM3，正确登录可迁移旧 Argon2id。维护、版本边界及备份恢复见 [数据保护](../data-protection.md)。

| 方法和路径 | 请求 / 行为 | 成功响应 |
| --- | --- | --- |
| GET `/api/patients` | 可选 `keyword`（最长 80 字符，按真实姓名、患者 ID 或患者编号的字面子串搜索，也支持输入完整的带序号显示姓名）、`patient_id`、`name`、`created_from`、`created_to`、`assessment_from`、`assessment_to`、`page`、`page_size` | `{items,total,page,page_size}` |
| POST `/api/patients` | 必填 `name`、`birth_date`、`sex`、`disease_type`、`onset_date`；可选 `clinical_notes`；支持 `X-Idempotency-Key` UUID 和 `confirm_duplicate=true` | 201，患者详情；同名需确认时返回 409；相同请求键和内容返回原结果 |
| POST `/api/patients/delete` | `{ids:[患者ID,...]}`，1–100 条 | 204，逻辑删除 |
| GET `/api/patients/next-id` | 无 | `{id}`，北京时间日期+四位当日次序预览，不占号，保存时以事务分配结果为准 |
| PUT `/api/patients/{patient_id}` | 与建档相同的六个业务字段，ID不可编辑 | 200，更新后的患者详情；无效/删除患者404，校验422 |
| GET `/api/patients/{patient_id}` | 患者 ID | 200，患者详情 |
| GET `/api/patients/records` | 可选 `keyword`（检查号或患者姓名包含匹配，最长 64 字符，忽略首尾空格，`%`/`_` 按字面匹配）、`patient_id`、`patient_name`、`eeg_number`、`device_name`、`recorded_from`、`recorded_to`、`page`、`page_size` | 分页记录 `{items,total,page,page_size}`，`patient_name` 为显示姓名。keyword 内部为 OR，与其他条件为 AND。日期按北京时间筛选检查起止时间，检查须在起始日零点及之后开始，在结束日次日零点之前结束。结果按开始时间、记录 ID 倒序。 |
| GET `/api/patients/{patient_id}/records` | 患者 ID | 200，记录数组 |
| GET/HEAD `/api/patients/{patient_id}/records/{record_id}/download` | GET 下载；HEAD 检查 | 文件响应；HEAD 无文件内容 |
| GET `/api/patients/{patient_id}/records/{record_id}` | 检查详情 | `RecordSummary` 全部字段及 `file_path`（实际本地存储地址，可为空）；内部记录沿用采集会话所有者权限 |
| DELETE `/api/patients/{patient_id}/records/{record_id}` | 记录 ID | 204，逻辑删除 |
| GET `/api/patients/{patient_id}/records/{record_id}/configuration` | 查询历史检查配置 | `device_id`、`device_snapshot`、`legacy_device_name`、`channel_count`、`sample_rate` |

患者写入 `sex` 取 `male`、`female`（旧数据读取保留 `unknown`）；`name` 为真实姓名，长度1–64；`display_name` 为持久化显示姓名，有效同名按建档时间/ID升序加1、2等后缀，唯一时使用真实姓名，新增、改名、删除事务内重算，不受筛选分页影响；疾病类型必填且最多20个字符，发病日期必填，临床意见选填且最多150个字符，超限返回422；出生日期不能在未来，发病日期不能早于出生或晚于今天。分页从 1 开始，默认每页 20，最大 100。患者 ID 由服务端分配。记录包含设备名、脑电图号、起止时间、时长、通道数、采样率、文件名、大小与可用状态；内部存储路径不在记录对象中暴露。采集产生的记录下载/删除还会校验所属账号。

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
| POST 前缀本身 | `{patient_id,request_key,channel_count,sample_rate_hz,gain,reference,source_type?,device_id?,duration_minutes?,preview_filters?,custom_reference?}`；`request_key` 为 36 位 UUID 形式字符串 | 201，返回 `preparing`，准备完成后经会话状态同步 `ready` |
| GET `/active` | 无 | 当前账号活动会话或 `null` |
| GET `/exit-status` | 无 | `{active:boolean}`，非身份信息；待首次改密账号返回 403 |
| GET `/{session_id}` | 会话 ID | 会话状态 |
| POST `/{session_id}/start` | 开始采集并冻结检查号，重试沿用同号 | 会话状态，含 `examination_code`、`examination_uid` |
| POST `/{session_id}/stop` | 停止采集或取消准备 | 活动会话先返回 `stopping`，清理与保存结果经会话状态同步 |
| POST `/{session_id}/markers` | `{marker_uid,event_uid,event_version}` 或原有 `{value: 非零有限数字}` | 201 确认落点和事件快照，数值请求返回 204 |
| WebSocket `/{session_id}/stream`（Electron 使用 WSS） | 合法 Origin、Cookie 和会话归属 | 持续推送 descriptor、state、preview、markers 或滤波预览二进制窗口 |

`duration_minutes` 为空时手动停止，自动采集传入 1–99 的整数分钟，由采集进程在启动后独立计时。

会话对象包括 `id`、`state`、`patient_id`、`descriptor`、`snapshot`、`sample_count`、`started_at`、`ended_at`、`error`、`source_type`；状态包括 `preparing`、`ready`、`recording`、`pausing`、`paused`、`resuming`、`stopping`、`completed`、`cancelled`、`failed`、`interrupted`。`paused_at` 是当前暂停开始的 Unix 秒时间，`paused_seconds` 是已恢复的暂停时长之和，`pause_revision` 随暂停状态切换递增。WebSocket 消息格式为 `{schema_version:1,session_id,type,payload}`，无效身份或来源以 1008 关闭。连接后从最新预览批次开始，按批次顺序推送缓存中的后续数据。客户端持续落后超出缓存容量时可能跳批，原始样本由采集进程单独保存。若已保存的 AB‑32 会话未能确认清理，状态仍为 `completed`，`error.code` 为 `cleanup_failed`。

`POST /api/acquisition/sessions/{session_id}/pause` 和 `POST /api/acquisition/sessions/{session_id}/resume` 无请求体，返回会话对象。仅会话所属用户可以操作，重复请求同一已生效状态返回当前会话，无效状态返回 409。暂停会停流并读取停流前的尾部样本，保留设备连接和原记录。续采重新校验配对、设备身份和连接归属，使用同一检查号和采集配置。暂停时间不计入采集时长或定时截止，暂停期间采集事件不可提交，也可直接停止并保存。配对变更时会话保持暂停。采集盒未能重新推流时返回 `resume_failed`，已有有效样本时保存为同一条检查。暂停和继续操作纳入安全审计。

停流前读取设备身份时，如果通信中断或超时，会再读取一次。设备身份和连接归属校验通过后才发送停流指令。暂停时仍无法确认停流或无法读完尾部数据，已有有效样本时会按原检查号保存该段记录，暂停请求返回 409 `pause_failed`。设备清理未确认时附带提示。

`GET` 和 `PUT /api/acquisition/sessions/{session_id}/channel-inputs` 仅供开启调试暗门的会话所属用户在 `paused` 状态下使用。`PUT` 请求体为 `{"input_types":["normal","test",…]}`，按物理通道顺序列出当前采集的全部通道。两种操作均返回 `input_types` 和 `confirmed`。新采集默认全部为 `normal`。采集进程核对设备和数据连接归属后复用 `POST /command`，将通道设置的输入源字段编码为 `0` 或 `5`。增益和参考位沿用 AB-32 采集配置。设备命令未确认时返回 409，下次发送重新下发完整配置，确认前保持暂停。应用 Test 的会话须开启调试暗门才能续采，测试信号随续采写入当前记录。停止采集时沿用现有清理流程恢复正常输入。发送操作纳入安全审计。

### 采集盒阻抗检测

- `POST /api/settings/acquisition-box/impedance` 接收 `{"device_id": 数字, "session_id": UUID}`，返回 202。后端核对采集盒配对、直连网段及设备身份，读取 `GET /impedance` 记录初始窗口，再通过 `GET /excitation?on=1` 开启激励。采集、固件操作和阻抗检测互斥。设备正在推流或已有激励时，检测会话返回 409。
- 客户端每 500 ms 查询 `GET /api/settings/acquisition-box/impedance/{session_id}`，同时续期该会话。后端独立按约 500 ms 轮询采集盒，发布有效的新窗口。首个窗口就绪前返回 `{"reading":null}`，之后返回 `reading` 中的 `window_seq`、32 项 `kohm` 和 32 项 `state`。仅会话所属用户可读写该会话。
- `DELETE /api/settings/acquisition-box/impedance/{session_id}` 等待后端通过 `GET /excitation?on=0` 确认关停，成功返回 204。连续约 3.5 秒缺少新结果、采集盒状态异常、客户端约 8 秒未继续查询或服务退出时，后端也会尝试关停。未确认关停时返回 424，弹窗保留并提示检查设备，可重试关闭。
- 检测期间退出状态接口返回 `{"active":true,"impedance":true}`。桌面端等待检测结束后才允许退出。

### AB‑32 采集

实时采集使用本机当前已验证配对的 AB‑32。`source_type` 省略时默认为 `ab32_test`，传入时仅接受该值。传入 `device_id` 时须为已配对设备。必填 `channel_count`（8、16、32）、`sample_rate_hz`（250、500、1000）、`gain`（1、2、4、6、8、12、24）和 `reference`（`ears`、`cpz`、`average`、`custom`）。`custom` 需带 `custom_reference`。参考选项随快照保存，硬件依协议固定 `SRB2=0`、`SRB1=1`。

1. 准备时用 HTTP 80 的 `GET /description.xml` 和 `GET /tcp` 核对配对身份及数据通道空闲，并在通往采集盒的本机网卡上监听 TCP 7000。`GET /stream/stop` 停流，`GET /excitation?on=0` 关闭阻抗激励。
2. 依次 `POST /command`，JSON 为 `{"command":"…"}`。采样率 250/500/1000 Hz 对应 `~6/~5/~4`，8/16/32 路对应 `M0/M1/M2`。按 `x<ch><pd><gain><src><bias><srb2><srb1>X` 设置选中的物理通道，每次最多 8 条。驱动固定使用 ×12 增益，`pd=0`、`src=0`（正常电极输入）、`bias=1`。例如通道 1 发送 `x1050101X`。
3. `GET /all` 校验采样率和启用通道增益，再确认 TCP 空闲。`POST /tcp` 发送 `{"ip":"本机直连网卡 IPv4","port":7000,"latency":10}`，接受已配对地址的原始数据回连后发布 `ready`。收到会话开始请求后重新确认身份与连接归属，再 `GET /stream/start`。每个采样点读取四个 33 字节帧并按通道模式取样，将有符号 24 位读数按固定的 ×12 增益换算为 µV。
4. 手动停止、定时到期或取消时释放本次会话建立的设备连接。正常停止先 `GET /stream/stop` 并读完尾部样本，再 `DELETE /tcp` 并将已配置通道逐批恢复为 `src=0`。完成的 AB‑32 记录保留在本机历史，可回放和导出。第三方读取接口按记录来源校验读取资格。原始时间戳表示主机收到数据的时间，同批样本可以相同。回放及标准导出的波形按已收到的样本排列，不补造丢失的样本。原始记录保留丢样位置和数量，标准文件在相应位置加入 `AB32_MISSING_SAMPLES` 注释。

`preview_filters` 接受 `{notch,low_hz?,high_hz?,bandpass_order?}`。有效截止频率范围为 0.01–100 Hz，并受当前产品规格限制。提供两个截止频率时，`low_hz` 必须小于 `high_hz`。只提供 `low_hz` 时使用高通，只提供 `high_hz` 时使用低通。省略或传入 `null` 表示关闭对应截止频率。至少一个截止频率开启时，`bandpass_order` 接受 1–4 的整数，默认 4 阶。新采集请求仅可在已开启调试暗门的内置管理员会话中使用单侧截止或 1–3 阶，其他会话提交这些参数返回 403。配置随会话冻结在 `snapshot.preview_filters`，未设置的截止频率和阶数在快照中省略，旧记录继续使用当时保存的配置。

启用滤波时按研实版 OpenBCI GUI 的顺序调用 BrainFlow。`narrow50` 先应用 4 阶 48–52 Hz Butterworth 带阻，随后按配置的阶数应用 Butterworth 高通、低通或带通。`power50` 在截止频率滤波之后调用 `remove_environmental_noise(FIFTY)`，`off` 跳过陷波。计算窗口为最近 22 秒，启动阶段用零填充窗口左侧。后端每 100 ms 最多发送一次最新窗口，包含最近 20 秒内实际采到的滤波样本。后续窗口可更新前后向滤波的重叠部分。

滤波窗口为 WebSocket 二进制消息。16 字节小端头依次为 `uint64 first_sample_index`、`uint32 sample_count` 和 `uint32 channel_count`，其后为按通道排列的 `float32` 样本，单位 µV。含采集缺样的窗口先发送 `type: "preview_gaps"` 的 JSON 消息，`payload` 为后续二进制窗口内断线处的已接收样本索引数组。同一连接的状态和事件也使用 JSON。两种滤波都关闭或省略整个配置时，原始预览继续使用 JSON 批次。原始记录和导出保留未施加预览滤波的样本，回放读取原始样本后应用采集快照的滤波设置。

`type: "preview_pauses"` 的 `payload` 是近期续采起点的已接收样本索引数组。列表变化时，消息在对应的 JSON 批次或二进制窗口之前发送。重连可从后续预览取得仍在缓存范围内的接缝。逐周期测量用它限制估频和选区，避免把暂停两侧的数据当作连续信号。

FFT Plot 客户端可在已授权的采集连接发送 `{"type":"fft","enabled":true}` 订阅，发送 `enabled:false` 或断开取消。采集进程收到活动订阅时按最新样本更新频谱，间隔至少 200 ms。服务端只向订阅连接发送 `type:"fft"` 消息。其 `payload` 含 `end_sample`（排他）、`window_size`、`raw`，以及启用采集滤波时的 `filtered`。两种谱均为通道 × 正频率幅值，含 DC 与 Nyquist，单位 µV，第 k 项频率为 k × 采样率 / 窗口点数。无完整连续窗口或暂时无法取得该路数据时返回 null。缺少 `filtered` 表示滤波关闭，可使用 `raw`。FFT 处理失败时附带 `unavailable:true`。频谱沿用本次采集快照的滤波配置，已知丢样点后的频谱从该点重建滤波历史。

实时预览使用约 200 ms 的显示缓冲。客户端按实际采样率逐帧推进波形与事件标记，缓冲耗尽后暂停推进并等待新样本。续采时，实时波形沿用暂停前的滤波窗口，按实际采到的样本顺序接着绘制。采集缺样在原有样本索引上断线显示。暂停时长和位置随记录保存，实时 FFT 在续采后重新累积连续样本。

暂时未读到完整样本时，采集计时继续，恢复后在同一次检查中追加样本。连续超过 5 秒未读到完整样本时，后端记录 `acquisition_read_timeout`，停止计时并执行正常停流和尾部读取。有有效样本时保存为 `completed`，零样本时返回 `failed` 且不创建历史检查。这两种超时结果的 `error.code` 均为 `read_timeout`，波形页只显示「采集已停止」。若还有独立的设备清理问题，`error.cleanup_warning` 提供原有警告内容。

命名标记仅在采集中可提交。后端校验会话归属和事件版本，保存当时的事件名称、编码、颜色及实际采样点，`markers` 消息推送已确认的命名标记。相同 `marker_uid` 和载荷在活动会话内重试时复用落点。检查保存时一并创建可编辑的回放标记，回放移动或删除会更新回放标记及账号记录。原始采集落点和标准文件里的采集事件注释保留采集时内容。

## 导出任务

| 方法和路径 | 请求 / 行为 | 成功响应 |
| --- | --- | --- |
| POST `/api/patients/{patient_id}/records/{record_id}/exports` | `{format:"edf"或"bdf", request_key: UUID}`；format 默认 edf | 202，导出任务 |
| POST `/api/exports/batch` | `{records:[{patient_id:string,record_id:positive integer}],format:"edf"或"bdf",request_key:UUID}`；2–100 条不同检查，format 默认 edf | 202，一个 ZIP 导出任务 |
| GET `/api/exports/{job_id}` | 查询当前用户的任务 | 200，任务状态 |
| DELETE `/api/exports/{job_id}` | 取消生成或丢弃已完成结果 | 200，`cancelled` 任务状态；已失效返回 404 |
| GET `/api/exports/{job_id}/download` | 一次性下载已就绪结果 | 文件响应；下载结束或断开后任务失效 |

导出源支持已保存的旧版软件模拟记录及已完成的 AB‑32 记录。任务字段包括 `job_id`、`record_id`（批量时为首条记录）、`format`、`record_count`（默认 1）、`completed_count`（默认 0）、`current_record_id`（当前处理检查 ID，就绪时为 null）、`state`、`stage`、`progress`（0–1）、文件名和大小、`warnings`、`error`。状态包括 `validating`、`scanning`、`writing`、`verifying`、`packing`、`ready`、`failed`、`cancelled`；`packing` 仍是运行中状态，路径和患者字段不包含在公开任务对象中。

单条端点继续生成一个 EDF+/BDF+ 文件。批量端点按提交顺序在同一工作进程中逐条调用已有标准转换及读回验证，随后有界流式打包为一个 ZIP，复用相同查询、取消和一次性下载接口；批量不会建立多个下载任务。ZIP 建议文件名为 ASCII `EEG-export-YYYYMMDD-HHmmss.zip`；内部文件按检查号命名，清除路径、控制字符和 Windows 保留名，保留 AB32-TEST 标识，大小写无关重名时追加序号，ZIP 中不包含目录项。批量开始前检查全部父子记录关系、删除状态和原始文件合法性；发布、状态查询及下载再次检查全部源记录。任务仍归创建账号所有。

同账号请求键跨单条和批量共用既有 desktop 命名空间；相同有序记录集及格式重试返回原任务，更换顺序、记录集、格式或单条/批量类型返回 `request_key_conflict`。记录重复、数量越界、非正整数记录 ID、无效格式或 UUID 返回 422；任一记录不存在或已删除返回 404，且不启动进程。全局同时仅运行一个转换进程。临时空间预算覆盖 ZIP、当前标准成员和 partial 文件，打包后立即删除成员；取消或失败不会发布部分 ZIP。批量创建审计使用 `export.request` 和不透明任务 ID，不记录请求体内的患者信息。

桌面导出结果仅服务本次保存。首次下载响应结束（包括客户端断开）即令任务失效，后续状态查询和新下载返回 404；已经取得的流式下载租约仍可完成，工作进程退出且全部租约释放后立即删除临时结果，无须等待缓存过期。`DELETE` 同时适用于生成中、就绪及失败任务，立即撤销访问并返回不含文件元数据的 `cancelled` 状态，文件删除仍遵循上述进程和租约保护。保存成功、取消保存或写入失败后，前端均以尽力方式调用 `DELETE` 清理未下载结果；已失效任务的 404 可忽略。再次导出需创建新任务及请求键，不提供交互式临时文件重复下载；超时清扫仅用于遗留任务保护。此生命周期只适用于 desktop namespace，外部集成的私有下载及显式 discard 流程保持原有约定。所有清理仅作用于受控的导出临时目录，不修改原始检查文件。

## 系统和设置

| 方法和路径 | 请求 / 行为 | 成功响应 |
| --- | --- | --- |
| GET `/api/settings/institution` | 所有已登录账号可读取机构设置 | `institution_name`、`department_name`、`updated_at`、`updated_by` |
| PUT `/api/settings/institution` | 仅 admin 管理员可修改，其他账号返回 `403`；`{institution_name,department_name}`，各最多 128 字符 | 更新后的机构设置 |
| GET `/api/settings/bandpass-presets` | 登录后读取本工作站共用的带通方案 | `[{id,name,low_hz,high_hz,bandpass_order}]` |
| POST `/api/settings/bandpass-presets` | 登录后提交 `{name,low_hz,high_hz,bandpass_order?}`。名称去除首尾空格后为 1–20 字符。频率满足 `0.01 ≤ low_hz < high_hz ≤ 100`，阶数接受 1–4 的整数，旧请求省略时沿用 4 阶。同名同参数返回原方案，同名不同参数或超出 10 个方案返回 `409` | 201，`{id,name,low_hz,high_hz,bandpass_order}` |
| GET `/api/settings/montages` | 登录后读取已保存的导联方案，返回标准大小写的电极名。旧标签 `FC7`、`FC8` 按原位置返回为 `FT7`、`FT8` | 导联方案列表 |
| PUT `/api/settings/montages/{scheme_id}` | 保存名称、通道数、参考方式、参考电极、按通道排列的 `electrodes` 和 `version`。8、16、32 通道方案均从全部 32 个标准点位中选取对应数量的不同电极。电极名按标准拼写保存，兼容旧标签和大小写。新增使用 `version:0`，编辑传已读取的版本。名称跨通道数唯一，「内置方案」保留给客户端内置项。重名或版本冲突返回 `409` | 保存后的导联方案 |
| DELETE `/api/settings/montages/{scheme_id}?version={version}` | 登录后按 UUID 和版本删除自定义方案。版本过期返回 `409`。重复删除已不存在的方案返回 `204` | `204`，无响应体 |
| GET `/api/system/info` | 读取产品发布信息 | `product_version`、`released_at`、`components`（frontend、backend、desktop 的版本）、`update_history`（每条包含 `version`、可空的 `released_at`、`changes` 文本列表） |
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

### 检查回放（内部已完成采集记录）

- `GET /api/patients/{patient_id}/records/{record_id}/playback`：返回 `record_id`、`patient_name`、`eeg_number`、`descriptor`（通道有序名称/单位、`sample_rate_hz`）、`gain`（缺失为 null）、`sample_count`、`first_timestamp`（首个采样点的 Unix 时间戳，单位秒）、`duration_seconds`、`missing_sample_count`（丢失采样点数）和 `preview_filters_active`（采集快照启用了带通或陷波时为 true）。
- `GET /api/patients/{patient_id}/records/{record_id}/playback/samples?start_sample=0&count=5000`：返回 `first_sample_index`、实际 `sample_count`、`eeg`（通道×样本，µV）。实际窗口包含采集丢样时，另返回 `break_samples`，每项为缺口后第一个已接收样本的绝对索引。起点必须位于记录内；count 为正整数且最多 20 秒/20000 样本，尾段返回剩余样本。不重采样、不乘硬件增益。
- 样本窗口可附加 `format=binary` 获取 `application/octet-stream`。前 4 字节为小端无符号元数据长度，其后为 UTF-8 JSON，含 `channel_count` 和 JSON 响应中的其他元数据字段。将头部填充至 8 字节边界后，按通道连续存放小端 float64 样本。默认返回 JSON，两种格式共用权限、输入校验和窗口上限。二进制响应禁止缓存。
- 含主动暂停的窗口另返回 `pauses`（`sample_index` 和 `duration_seconds`）及适用的 `paused_seconds_before`（窗口前已发生的有效暂停时长）。断开的续采位置也列入 `break_samples`，暂停时长不计入丢失样本数和回放进度，自然时间显示会计入段间暂停。滤波与 FFT 不跨主动暂停接缝。EDF+/BDF+ 以 `ACQUISITION_PAUSE` 注释保留暂停时长。
- `GET /api/patients/{patient_id}/records/{record_id}/playback/fft?end_sample=5000&source=filtered`：返回 `end_sample`、`window_size` 和 `amplitudes`，采用与实时 FFT 相同的布局和单位。结束点排他，可为 0 至记录样本总数。默认 `filtered` 使用该记录的采集滤波快照，`raw` 使用原始样本。滤波关闭或缺少配置时两路相同；样本不足或窗口跨越丢样或暂停接缝时幅值为 null。接缝后返回 `continuity_start`，供客户端重置平滑和频谱图历史。响应不缓存。
- 回放波形和滤波频谱沿用该记录采集时冻结的带通和陷波设置。滤波处理区间按连续记录段的样本索引固定划分，使用有界的前后样本作为上下文，并在相邻区间的重叠部分平滑衔接。同一采样点的滤波结果与显示时间窗及读取顺序无关。缺样及主动暂停两侧分别处理。旧记录缺少滤波设置或采集时关闭了滤波时，播放原始样本。记录文件与下载、EDF+/BDF+ 导出仍使用未滤波数据。
- 回放接口沿用登录、患者与检查有效性校验；会话须 `completed`，记录来源 `synthetic` 或 `ab32_test` 须与原始记录一致。越权 403，不存在/删除 404，损坏或不支持 409，位置/数量非法 422。
- 首次访问验证内部记录完整性，以有界内存缓存保存文件指纹及最近使用的滤波块；窗口每次核对文件指纹与权限。前端按窗口读取，不能一次请求完整长记录。
- 回放测试使用已初始化、包含启用账号的独立测试数据目录。停止使用该目录的后端，将 `EEG_DATA_DIR` 指向测试目录，在仓库根目录运行 `uv run --project backend python -m backend.tests.playback_fixture --owner <测试账号>`。夹具写入已完成的 SIMPLAY 检查，供回放和导出自动化读取。


检查详情的 `device_name` 使用采集时冻结的设备序列名称（`device_snapshot.serial_number`），缺失时依次使用快照名称和历史 `device_name`，不读取当前连接设备。

检查详情的 `file_path` 仅在详情接口返回，列表不返回。地址从配置数据目录内的合法相对存储键解析；越界、绝对键、符号链接或不可解析地址返回 null。文件缺失保留合法预期地址并返回 available=false，内部采集记录的地址是原始记录目录，非临时标准导出路径。患者/检查删除返回404；内部会话非当前用户返回403。

## 当前编号规则

患者 ID 由服务端按北京时间建档日期 YYYYMMDD＋当天四位流水号分配，从0001开始；每日最多9999个，不回收已删除编号。

新检查号采用 `EX-YYYYMMDD-NNNN`，日期取北京时间开始采集时刻；所有患者及信号来源共用该工作站当天流水，从0001开始，每天重新计数。准备/取消准备不发号；开始请求在 `BEGIN IMMEDIATE` 事务内分配并保存号码、检查 UUID 和开始时间，提交后才向采集进程发送命令。重复开始请求沿用原号，跨日结束不改号，失败、删除及重启不回收已分配号码；历史同格式号码（含软删除检查、失败会话）亦不会重复使用。超过当天9999号返回409、`code=examination_numbers_exhausted`，不记录开始时间或启动记录。

会话的 `examination_code`、保存后的 `eeg_number`、回放及三方查询使用同一检查号。新编号的原始下载名为 `<检查号>.eegrecord.zip`，EDF/BDF 文件名为 `<检查号>.edf|bdf`，标准文件的 admincode 与结构化注释中的 `examination_code` 保存该号码。已保存的 `synthetic` 和 `ab32_test` 记录保留原有 `source_type` 及标准文件来源标识。检查详情显示采集设备。检查 UUID 和会话 UUID 仍用于内部关联与存储，原始记录存储键仍为会话 UUID。

旧的机构/工作站前缀统一编号方案未启用，不提供编号设置接口和数据合并维护命令。本次仅复用0012兼容迁移中已有的工作站 UUID、每日序列和会话检查号字段；不新增迁移，不改写已有ID、历史检查号和存储路径。历史会话缺少新检查号时，恢复保存仍沿用旧的 `SIM-<会话UUID>` / `AB32-TEST-<会话UUID>` 回退；历史已导入原始记录的患者键映射继续支持读取、回放和导出。

## 局域网三方检查数据对接

管理员通过 `/api/admin/integration` 管理对接服务。独立 HTTPS 服务仅公开 `/integration/v1`，固定端口 8765，默认关闭。服务配置证书后默认绑定本机，跨机对接需指定 IPv4。应用使用独立 Bearer Token 读取全系统符合条件的已完成检查，桌面内部接口继续使用工作站会话。完整接口与证书配置见 [三方对接 v1](third-party-integration.md)。

## 共用事件定义与脑电回放标记

事件库、已保存检查及其回放标记跨账号共享，均要求有效且已完成首次改密的登录会话；写请求沿用桌面客户端请求头和来源校验。服务端从登录态填写创建、修改、删除账号，客户端不得传入这些字段。采集控制和导出任务凭据仍受其原有账号/namespace 限制。检查详情、回放、原文件下载、逻辑删除和为已保存检查创建导出不再按采集创建账号过滤；父子路径、文件完整性、记录状态等校验保留。

事件定义保存于 `event_definitions`，以 UUID `event_uid` 为主键。回放标记保存于 `examination_event_markers`，`examination_uid` 关联 `examinations.examination_uid`，`event_uid` 关联事件定义，账号字段关联 `users.id`。均使用逻辑删除和递增 `version`，时间字段为整数 Unix 秒。标记以 `sample_index` 保存记录内的绝对采样点，不保存屏幕坐标、通道或第二份浮点秒数。

| 方法与路径 | 请求 | 成功响应 |
| --- | --- | --- |
| `GET /api/settings/events` | 无 | 未删除事件数组 |
| `POST /api/settings/events/batch` | `{created:[],updated:[],deleted:[]}` | 事务提交后的未删除事件数组 |
| `GET /api/patients/{patient_id}/records/{record_id}/markers` | 查询范围、分页参数 | `{items:[],next_cursor:null}` |
| `POST .../markers` | `{marker_uid,event_uid,event_version,sample_index}` | 201 标记；相同创建请求重放为 200 |
| `PATCH .../markers/{marker_uid}` | `{version,sample_index}` | 200 更新后的标记 |
| `DELETE .../markers/{marker_uid}` | JSON 请求体 `{version}` | 204 |

事件新增项包含 `event_uid,name,code,color`，修改项另含当前 `version`，删除项为 `{event_uid,version}`。同批 UID 不得重复。名称去首尾空格后 1–64 字符；编码 1–64 字符。分类编码支持 2–3 位大写字母加连字符，序号为 01–99 或 100–999。原有的大写字母、数字和下划线组合仍可使用，且须包含至少一个大写字母；颜色为 `#RRGGBB`，返回统一大写。活动名称、编码和颜色分别唯一，颜色不区分大小写，合法的同批交换和删除后复用支持原子提交，任一冲突则全部回滚。设置客户端收到409后支持刷新并保留草稿，按原基线、本地修改和服务器最新值合并；同字段冲突须明确选择保留本地或采用最新，远端已删除的本地修改可另存为新事件。`type` 为服务端只读 `preset/custom`。

事件读取字段包含 `event_uid,name,code,color,type,version,created_by,created_at,updated_by,updated_at,deleted_by,deleted_at`。预置事件创建账号为 null；普通新增关联当前账号。初始事件按 Wiki 附件的顺序预置 7 类共 22 项，编码前缀为 `EYE`、`FAC`、`RES`、`LIM`、`STA`、`TEC`、`CTL`。类别、英文标记名和说明作为预置来源信息保存在数据库中。颜色沿用现有通道配色。[事件标记规则及常规事件](https://yf2ljykclb.xfchat.iflytek.com/wiki/JDDAwcG1biMXpAkLR7XrifKdzRe?fromScene=spaceOverview)

`0020_event_preset_keys` 为可确认的预置事件补充库内唯一标识 `preset_key`，眨眼为 `blink`、注视为 `fixation`、按键为 `button`。原始记录与未经编辑就软删除的原始记录均可补标识。无法确认的记录保留空值。迁移只更新标识列，保留 `event_uid`、编辑和删除状态及历史标记；`preset_key` 仅供数据库迁移使用。

`0021_wiki_event_presets` 一次性软删除旧预置项并写入新字典。既有检查标记的事件 UID 与快照保持原样。自定义事件继续有效，若名称或编码与新预置冲突，仅在冲突字段追加自定义后缀，并递增该事件版本。升级后用户仍可编辑或删除预置项，重新启动时延续已保存的设置。如需回退，使用升级前的数据库备份。

`0022_unique_event_colors` 校验活动事件的颜色唯一性。升级遇到重色时，优先保留自定义项使用的颜色。同类型重色时保留较早创建的项，其余项分配未使用的颜色。历史标记的颜色快照继续使用创建时的值。

标记返回 `marker_uid,examination_uid,event_uid,sample_index,event_name_snapshot,event_code_snapshot,event_color_snapshot,version,created_by,created_at,updated_by,updated_at,deleted_by,deleted_at`。事件名称、编码、颜色在创建时取快照；之后定义改动或删除均不修改历史标记，历史标记仍可移动、删除。250Hz 下 `sample_index=3084` 对应记录内 12.336 秒。初始创建摘要仅用于内部幂等判断，不返回前端。

范围查询使用包含起点的 `start_sample` 和不包含终点的 `end_sample`，须满足 `0 ≤ start_sample ≤ end_sample ≤ 原始记录实际采样点数`；空范围返回空数组。`limit` 默认 200，最大 500。按 `(sample_index,marker_uid)` 排序，`next_cursor` 为不透明游标，仅可沿用在同一检查和相同起止范围；不要自行构造游标。前端完整读取当前可视范围，去重时保留较高版本；可见回放每 3 秒及聚焦时刷新，页面隐藏或回放关闭停止读取。

同一检查、同一事件、同一采样点的活动标记唯一，不同事件允许同点。创建的 `marker_uid` 由客户端生成并在网络失败重试时复用；服务端比较首次创建负载及创建账号。即使之后已移动，原始请求重放仍返回当前行；已逻辑删除的重放返回带 `deleted_at` 的当前行，客户端不能重新显示。相同 UID 更换负载或账号为 409。移动、删除带当前版本，以原子条件更新避免覆盖其他账号的修改。

常见错误：匿名 401；记录或标记父子不匹配 404；记录损坏/状态不支持、重复标记、过期定义和版本竞争 409；字段、采样范围或游标非法 422。409 后刷新数据再决定操作，网络失败不得提示已保存。请求额外字段（如伪造账号、快照、类型、时间）返回 422。

本功能标记只写入数据库，暂不合并进原始 ZIP 或 EDF/BDF 注释，不改变原始采集事件流。开启标记工具自动暂停回放，与测量互斥，连续添加所选同类事件；关闭工具后历史线保留为只读。

## 本机共享设置持久化（2026-11-05）

所有已登录账号共用本机配置。修改人从当前会话取得，用于追踪。全部接口要求登录，写请求检查 X-EEG-Client 与 Origin。额外字段和非法类型返回 `422`，数据库异常按[数据库查询与写入](#数据库查询与写入)的规则返回状态和错误码。修改时间使用服务端 Unix 秒。

| 方法与路径 | 请求与返回 |
| --- | --- |
| GET `/api/settings/screen-calibrations` | 返回 `ScreenCalibrationInfo[]`，无记录返回 `[]` |
| PUT `/api/settings/screen-calibrations` | 请求 `{context_key,horizontal_px_per_mm,vertical_px_per_mm}`，按上下文新增或更新，返回已提交记录 |
| POST `/api/settings/screen-calibrations/import` | 请求 `{items: ScreenCalibrationInput[]}`（单批最多 256 条），整批事务；已有上下文不覆盖，返回全部校准记录；可安全重试 |
| GET `/api/settings/acquisition-box` | 返回本机单例配置 |
| PUT `/api/settings/acquisition-box` | 请求 `{search_ip,search_port}`，仅保存搜索目标，返回已提交配置，不建立配对 |
| POST `/api/settings/acquisition-box/search` | `{ip_address,connection_port}`。IP 为空时执行 SSDP，填写 IPv4 时查询该设备，端口缺省为 80。返回经过设备标识校验的候选列表 |
| POST `/api/settings/acquisition-box/pairing` | `{ip_address,connection_port,serial_number,udn,expected_paired_device_id}`。后端复核标识并提交单设备配对，再读取电量，返回 `{settings,device,battery_pct}`。电量无法读取时返回 null，配对仍成功。初次配对的预期设备 ID 为 null |
| DELETE `/api/settings/acquisition-box/pairing` | 清除配对，保留搜索配置和设备档案。可携带查询参数 `expected_paired_device_id`，防止解除其他窗口新配对的设备。返回配置 |
| POST `/api/settings/acquisition-box/status` | `{include_battery,confirm_only,probe_id}`，两个布尔值缺省 false，`probe_id` 为可选的 32 位小写十六进制诊断标识。返回 `{device_id,online,board_connected,tcp_connected,battery_pct}`。校验配对身份后从 `GET /all` 获取 `board_connected`，`online` 与其一致。`confirm_only:true` 读取在线状态后直接返回，`tcp_connected` 和 `battery_pct` 均为 null。常规探测从 `GET /tcp` 获取数据通道状态，按需读取电量。身份或在线状态暂时无法确认时，相应状态为 null。首次检查发现目标不在直连网段或身份不符时，`online` 为 false |

`ScreenCalibrationInfo` 包含 `context_key`、`horizontal_px_per_mm`、`vertical_px_per_mm`、`updated_at`、`updated_by`。上下文为 JSON 数组 `[screen.width,screen.height,availLeft,availTop,DPR]`，前四项为整数、宽高及 DPR 大于零，后端规范化 JSON 以防等价上下文重复。上下文字符串最长 256 字符；不代表硬件显示器唯一标识。每轴比例可为 null（未校准），非空值为有限数字，范围 `96/25.4×0.7` 至 `96/25.4×4` CSS px/mm；更新同时提交两轴，单轴操作需保留另一轴。

采集盒配置返回 `{search_ip,search_port,paired_device_id,paired_at,updated_at,updated_by}`。存储接口继续兼容旧 IPv4/IPv6 搜索目标与端口值。首次配置全部为 null。采集盒设置中只编辑搜索 IP，填写有效 IP 后自动保存端口 80，清空 IP 时同时清空端口。实际 AB-32 搜索使用直连私网 IPv4 和设备 HTTP 端口 80。SSDP 仅主动搜索，候选返回 `{name,device_type,ip_address,connection_port,serial_number,udn}`，搜索不写数据库。

采集盒设置默认进入静态连接。提交 IP 后，前端查询目标设备并直接提交已校验的设备标识。进入动态连接页签时触发一次 SSDP 搜索，也可以手动重新搜索。两个模式共用配对和后续的状态、电量查询接口。同一设备保持连接时，电量缺失沿用当前连接中上次有效读数。断开连接或更换设备时清除读数。

直接读取遇到传输错误或超时可重试一次，单次尝试最多 2 秒，单个接口的读取预算为 3.25 秒，电量为 4.25 秒。状态探测共用 7 秒总预算和同一个已验证的直连源地址。操作系统网卡查询返回后，如预算已耗尽，探测直接返回。响应体提前结束且不足声明长度时按传输错误处理。传输错误后如预算允许，等待 150 ms 再重试。重试前重新检查直连网段，源地址变化时结束本次探测，由下一次探测重新验证身份。同一目标通过同一本地地址并发读取同一个设备描述或电量接口时，共用正在进行的读取，各自按剩余预算等待。手动连接在确认在线后由后台刷新数据通道和电量。登录中的工作站全局每 5 秒探测已连接设备，重新打开页面可见时也会探测。连续两次明确离线后同步首页和设置状态，并提示设备断开。连接持续无法确认约 20 秒后显示「正在确认连接」，继续探测至约 60 秒。配对设备变化时立即清除在线状态。

`POST /api/settings/acquisition-box/diagnostics/{operation}` 仅限管理员。后端从已验证配对取得目标，并重新核对直连网段和设备身份。接受 `firmware`、`description`、`overview`、`wifi`、`board`、`battery`、`device_log`、`tcp_status`、`version` 和 `registers`。版本和寄存器读回分别使用固定命令 `V`、`K`。成功返回 `{operation,elapsed_ms,data}`，数据使用字段白名单，设备日志最多返回 2 KiB 文本并屏蔽含凭据标识的行。前端调试面板仅保留上述只读诊断操作。

手动电量诊断、其他手动诊断、状态探测和配对分别写入 `acquisition_box_battery_diagnostic`、`acquisition_box_diagnostic`、`acquisition_box_status` 和 `acquisition_box_pairing` 文件日志。状态探测分段记录网卡选择 `details.route`、身份校验 `details.identity`、`/all` 的 `details.overview`、`/tcp` 的 `details.tcp_status` 和电量 `details.battery`。网卡选择耗时也计入发起它的读取段。手动诊断使用 `details.diagnostic` 记录目标读取。每段包含耗时 `elapsed_ms`、重试次数 `retry_count` 和按发生顺序保存的 `timeout_phases`。超时阶段包括请求前 `before_request`、等待共享读取 `shared_read_wait`、TCP 建连 `tcp_connect`、发送 `request_send`、等待响应头 `response_headers` 和读取响应体 `response_body`。共用正在进行的读取时记录 `shared_read: true`。手动诊断也记录操作名及结果原因，设备拒绝固定诊断命令时记录 `device_command_rejected`。

配对以序列号及已验证 UDN 核对现有 `devices` 档案，同一个事务提交档案与 `acquisition_box_settings`。设备身份变化、型号冲突、档案停用或当前配对与预期不一致时返回 409。手动搜索或配对的地址不在直连私网时返回 422，无法完成下位机查询时返回 424，设备查询资源繁忙时返回 429。在线状态和电量用于展示，无数据库写入。设备地址变化后可重新搜索并配对回原设备档案。配对和解除配对记录到审计。

采集盒固件维护使用 `/api/admin/acquisition-box-firmware`，要求管理员登录并完成首次改密。

| 路径 | 请求与结果 |
| --- | --- |
| `GET /targets/wifi` | 返回可升级的 Wi-Fi 采集盒标识列表 `[{id}]`。当前配对设备排在前面，换盒前已验证的设备仍可选择，手动解除配对或停用的设备不在列表中。 |
| `GET /target/{mode}` | `mode` 为 `wifi` 或 `usb`。返回 `null` 或 `{id, version, message}`。Wi-Fi 可传 `target` 读取指定配对设备的当前版本及构建时间，无参数时读取当前配对设备，明确指定的设备已失效时返回 409。Type-C 只枚举连接，读取版本需单独发起任务。 |
| `POST /version/usb?target=...` | 返回 202 和版本读取任务。设备短暂进入维护模式并重启，版本来自经校验的启动分区。 |
| `POST /jobs/{mode}?target=...` | 请求体为 `application/octet-stream` 的原始 AB-32 C5V2 固件文件，上限 `0x330000` 字节。设备必须与指定的 `target` 匹配。返回 202 和任务状态。 |
| `GET /job` | 返回 `null` 或工作站最近一次任务。字段为 `id`、`mode`、`target`、`operation`、`phase`、`progress`、`version`、`message`。终态为 `success`、`failed` 或 `uncertain`。成功的 `version` 对象包含 `version` 和 `build_time`。 |

任务在本机服务运行期间保留，离开页面后仍可查看。采集期间或已有固件任务时返回 409。固件任务期间，`GET /api/acquisition/sessions/exit-status` 返回 `{active: true, firmware: true}`，客户端等待任务结束再退出。升级审计记录操作人、目标和结果。Wi-Fi 升级授权码仅用于访问已配对设备，不进入工作站响应、审计或日志。

迁移 `0026_firmware_pairing` 保留当前已验证设备的固件升级资格。旧设备档案无法区分更换与手动解除配对，旧档案需重新配对一次才会出现在列表中。后续手动解除配对会在同一事务撤销该设备的升级资格，重新配对后恢复。版本查询和任务提交都会核对资格，任务受理时再次核对设备档案。

迁移 `0024_ab32_device_identity` 给设备档案添加可空的 `ab32_udn` 和唯一约束。旧档案保留原数据。旧配对可以重新搜索并验证设备，验证成功后以序列号及 UDN 判定在线。通用设备接口返回 `ab32_udn`，已验证设备的序列号及型号由设备身份校验保护。

现有设备新增/编辑及列表接口增加可空 `connection_port`（1–65535）。旧客户端编辑未携带此字段时保留原端口，显式 null 才清空；历史检查设备快照不变。迁移 `0016_local_settings` 添加设备端口、`screen_calibrations`、`acquisition_box_settings` 及约束；不修改旧设备数据、账号、患者或检查快照。

前端仅在数据库读取/导入成功后展示已加载状态，提交成功才更新内存并通知消费者。旧浏览器校准 v1 仅迁移纵向，v2 分别迁移两轴；合法上下文和比例才导入，已有数据库记录优先，完成后清理旧数据。新设置不再写入 localStorage；跨窗口失效通知不携带配置值，通知不可写仍可保存并通过轮询同步。读取失败通过 AppMessage 提示并禁用保存，确保已有校准配置保留在数据库中。

三方管理状态查询 `GET /api/admin/integration/config` 读取地址缓存，不等待主机名解析。地址在后台每 30 秒刷新，优先发布路由地址；主机名解析失败不影响路由地址。首次探测完成前回退到 `127.0.0.1`，停止时地址列表为空。

2026-11-06：对外业务接口收敛为 `GET /integration/v1/files?examination_code=<检查号>&format=edf|bdf`，直接返回文件及长度/SHA-256；旧五个外部路由删除。新增本机管理员 `GET /api/admin/integration/documentation` 与 `GET /api/admin/integration/documentation/file?format=docx|pdf`，分别用于软件帮助及文档导出。详情见 [三方文件接口](third-party-integration.md)。

### 全部日志

管理员可通过 `GET /api/admin/logs/events` 查询两类日志。参数 `from`、`to` 为带时区的 ISO 8601 起止时间，包含起点，范围最长 15 天。沿用系统日志的 `page` 和 `page_size`。响应包含按时间倒序合并的 `items`、`total`、`missing_sources` 和 `audit_incomplete`。每行由 `kind`（`behavior` 或 `system`）和 `event` 组成。行为日志列表只返回时间、操作者、来源、动作及结果，系统日志沿用已有摘要字段。

`GET /api/admin/logs/bundle` 使用相同时间范围导出 `eeg-all-logs.zip`，内含已通过完整性校验的 `eeg-audit.csv`、`events.jsonl` 和 `manifest.json`。行为日志超过 20000 条或 ZIP 超过 70 MiB 时返回 422。系统日志缺失沿用诊断包头部和清单标识。行为日志可能缺失时响应包含 `X-EEG-Audit-Incomplete: 1`，清单包含 `audit_incomplete`。合并查询和导出使用现有审计动作。

### 本地系统日志

以下接口在 Electron 桌面服务、通过 `eeg_backend.cli serve` 启动的本机服务及 Linux Web 服务启用，要求管理员已登录。查询参数 `from` 和 `to` 为带时区的 ISO 8601 时间，区间含开始、不含结束，最长 15 天。Linux Web 提供后端来源。

- `GET /api/admin/diagnostics/events` 支持 `source`（`client` 或 `backend`）、`level`（`info`、`warning` 或 `error`）、`page` 与 `page_size`。返回按时间倒序排列的 `items`、`total`、`missing_sources`、`coverage_from` 和 `coverage_to`。事件摘要含时间、来源、级别、中文摘要和可选保存结果。
- `GET /api/admin/diagnostics/bundle` 以同一时段的全部来源及级别生成 ZIP，包含 `events.jsonl` 和 `manifest.json`。响应头 `X-EEG-Diagnostics-Missing-Sources` 列出读取不完整的来源。生成繁忙时返回 429，日志全部不可读时返回 503。

后端诊断事件带有发生时的 `build.id`，Git 提交可识别时同时提供 `build.git_revision`。`manifest.json` 的 `builds` 列出包内的构建身份。可用构建 ID 在打包工作区的 `.runtime-tools/diagnostic-builds/<构建 ID>.zip` 查找对应的后端 Python 源码快照。源码运行时也在工作区归档启动时的代码。诊断 ZIP 中只包含定位用的构建身份，历史事件可在同一 ZIP 里读取。

同一次采集的故障和 `acquisition_ended` 使用相同的 `acquisition_diagnostic_id`。故障的 `details.fault` 提供失败阶段、可用的异常类型和系统错误码，以及最多四个项目内栈帧。栈帧使用相对源码路径、函数名和行号。

结束记录提供 `end_reason`、`received_samples`、`saved_samples` 和 `save_result`。保存样本数取已完成刷盘的样本前缀，恢复时取通过记录校验的样本数。`recording_finalized` 和 `index_committed` 分别表示记录文件完成校验、检查索引提交成功。采集进程意外退出时，无法确认的计数可省略，重启恢复记录补充经校验的保存样本数。

#### 一期性能记录

诊断 ZIP 的 `events.jsonl` 同时容纳历史日志和性能记录。耗时是同一运行时测得的整数毫秒。字段缺失表示该阶段尚无可用数据。

| 事件 | 新增字段与口径 |
| --- | --- |
| `backend_connected`、`backend_connect_failed` | Electron 每次后端启动或重连尝试的 `elapsed_ms`，到通过本机实例核验或确认失败为止。 |
| `backend_ready`、`backend_start_failed` | 后端可提供就绪或失败耗时。Linux Web 在首次成功通过现有健康检查后记录就绪耗时。 |
| `client_resources`、`backend_resources` | 约每 60 秒按 `process_role` 记录可取得的 `cpu_percent`、`rss_bytes`。后端同时复用数据盘检查的 `disk_free_bytes`。CPU 的首个未完成采样间隔可省略。 |
| `acquisition_first_sample`、`acquisition_ended` | 记录开始命令到收到首个已进入记录路径的样本回执的耗时。终态的 `save_ms` 到检查索引提交或终态失败为止，`device_missing_samples` 以采样点计，`preview_skipped_batches` 以预览批次计。 |
| `export_completed`、`export_failed`、`export_cancelled` | 总耗时 `elapsed_ms`，受理到首个进程进度 `worker_start_ms`，该进度到终态 `execution_ms`。失败可附固定原因。`export_diagnostic_id` 关联客户端最终保存摘要。 |
| `browser_performance` | 页面提交的窗口、实际绘制间隔、回放首帧、导出受理或保存摘要。 |

`POST /api/diagnostics/performance` 接收已登录并完成改密的客户端同源 JSON，沿用工作站的 `Origin` 和 `X-EEG-Client` 边界。成功返回 204。每请求最多 1 KiB，每分钟最多每会话 60 条、每服务 240 条。无会话返回 401，来源不受信任返回 403，正文超限返回 413，非 JSON 媒体类型返回 415，字段非法返回 422，限流返回 429。接收超时返回 408。

| `operation` | 其余字段 |
| --- | --- |
| `playback_window`、`playback_first_frame`、`playback_seek_frame` | `elapsed_ms`，依次表示回放打开至首窗就绪、播放至首次画出样本、定位至画出当前样本。 |
| `live_preview` | `window_ms`、`frames`、`max_frame_gap_ms`、`buffer_wait_ms`。在前台采集中观察，有效波形绘制按位置更新计数。 |
| `export_admission` | `elapsed_ms`、`retry_count`、`outcome`，结果为 `accepted`、`cancelled` 或 `failed`。 |
| `export_save` | `elapsed_ms`、`export_diagnostic_id`、`outcome`，结果为 `saved`、`cancelled` 或 `failed`。诊断标识为导出任务随机 UUID 的诊断用途 SHA-256 截断值。 |

性能取件使用系统日志包，新增内容限上表中的时间、状态、数量及诊断标识。管理员诊断查询权限与现有行为审计权限各自适用。

### 采集盒离线诊断

常规状态探测及电量、设备概况等只读诊断共用日志采样规则。后端按采集盒和探测项分别记录首次正常结果，此后同一项至少间隔 1 小时才再次记录。自动探测读取的电量随状态探测一起记录，手动电量诊断单独计时。未配对状态也按此间隔记录。仅确认在线的探测逐次记录，可用 `probe_id` 关联连接结果。设备离线、探测异常及电量无效时，每次结果立即进入诊断日志队列。队列拥挤时优先保留失败结果。设备在线时，空闲的采集 TCP 通道属于正常状态。

桌面客户端和通过 `eeg_backend.cli serve` 启动的本地服务将采集盒诊断事件写入数据目录的 `logs/backend-*.jsonl`，以带时区的本机时间记录。沿用系统日志轮转，每个分段最多 8 MiB，后端日志最多保留 14 天、合计 32 MiB。按测试时间查找搜索、连接登记、状态探测、界面连接变化和忽略设备事件。探测日志包含结果原因和耗时，读取电量失败时单独记录原因。日志字段采用白名单，接受固定的状态与原因、探测模式、探测标识、目标 IPv4、设备档案 ID、数量、分段计时和电量百分比。设备描述原文、名称、序列号、UDN、账号口令和患者数据均不写入这些事件。

`POST /api/settings/acquisition-box/connection-event` 要求本地会话已登录。请求体包含正整数 `device_id`、`state` 和可选 `probe_id`，成功返回 204。`state` 取值为 `connected`、`connect_failed`、`manual_disconnect`、`probe_failed`、`probe_recovered`、`probe_lost` 或 `pairing_changed`。手动连接的结果使用与状态探测相同的 `probe_id`。前端在状态变化时提交诊断事件，页面操作无需等待日志请求完成。本地服务不可达时，诊断请求可能无法送达。

### 脑电定量频谱分析报告

- `GET /api/patients/{patient_id}/records/{record_id}/spectral-report-options` 返回历史记录可用通道、采集时长、默认分析区间、固定 4 秒窗、50% 重叠、`qc_method="autoreject"`、`flat_threshold_uv=0.5` 和固定滤波参数。分析范围以实际样本数和采样率核算。默认从记录起点分析到结束，`analysis_seconds` 和 `duration_limit_seconds` 均等于 `duration_seconds`。
- `POST /api/patients/{patient_id}/records/{record_id}/spectral-reports` 接收 `request_id`、`start_seconds`、`analysis_seconds`、`channels`、`window_seconds=4`、`overlap_percent=50`。不再接收手动 `artifact_threshold_uv`；旧窗口参数或多余字段返回 422。请求可以指定记录内的子区间，越界或不足一个从记录起点按 2 秒步长排列的完整 4 秒窗口返回 422。202 返回任务 `id` 及状态。相同会话、记录、请求键和参数可重试，同键异参返回 409。
- 32 通道记录的第 23、24 路在分析选项和报告中使用 `FT7`、`FT8`。请求里的旧标签 `FC7`、`FC8` 指向相同的采样通道。
- 报告使用移植的 `portable_welch_psd` 算法：完整连续段先做 MNE IIR 50 Hz 陷波、再做 0.1 Hz 高通，不叠加采集快照中的预览滤波。按 1 秒完整块检查所有选中通道，从整场完整且非平坦的块中均匀选择最多 256 块，使用 AutoReject 全局 EEG 峰峰值阈值和最多 5 折交叉验证；不足两块时失败，不回退固定阈值。固定随机种子为 0。
- 任一选中通道峰峰值严格大于学习阈值，或峰峰值小于等于 0.5 µV，整秒标坏。暂停和设备缺样处按内部存储样本索引切开滤波，将边界样本视为不可用，并使所在 1 秒块标坏；末尾不足 1 秒同样标坏。内部记录完整性校验继续执行，不容许损坏文件进入分析。
- PSD 窗固定从记录样本 0 起，每 2 秒取完整 4 秒窗，只有与坏样本重叠数为 0 的窗口进入统计。每窗去均值、使用周期汉明窗，以 SciPy `periodogram(scaling="density")` 求谱，再逐通道等权平均。输入计算单位 V，报告输出 µV²/Hz；绘图转换为 dB。子区间请求仍从整场学习阈值及滤波，仅统计区间内完整窗口。保留按通道分批读取，不写波形临时文件。
- 报告参数显示实际学习阈值、平坦阈值、校准块数／折数、有效及剔除完整窗数。剔除窗比例是剔除完整窗占候选完整窗的比例，不是污染时间比例。无合格窗口时返回受控失败。PSD、频带功率及比值、脑区统计全部使用同一组保留窗口；实时／回放 FFT 路径不受影响。
- 报告沿用原有绘图器和 PDF 排版，图像仍为 `psd`、`relative`、`topography` 三项。地形图按标准通道名称匹配项目预设点位，不自动推断编号通道的位置，不新增电极位置图。`sample_data` 的 EDF 通道字段采用显式标准名称演示映射，来源和完整对应表随 EDF 保存。
- `GET /api/spectral-reports/{report_id}` 返回 `pending`、`ready` 或 `failed` 及整数 `progress`。进度按记录校验、读取、频谱计算、制图和报告就绪分配，在 `ready` 时到达 100。就绪后返回带编号的报告基础信息、参数、统计及三组 PNG 图表；`DELETE` 幂等取消并释放本会话的结果。
- `POST /api/spectral-reports/{report_id}/pdf` 接收 `institution`、`comment`、`doctor`，长度分别为 128、300、64 字以内。预览和导出 PDF 均要求 `comment`、`doctor` 去除首尾空白后有内容，校验失败返回 422。成功返回 `url`。`GET /api/spectral-reports/{report_id}/pdf/{artifact_id}/download` 返回一次排版的 PDF 字节、附件名和长度。
- 操作要求有效登录和匹配的患者检查记录。结果绑定发起会话，分析全局单任务，最多保留 4 项，完成后 15 分钟失效。任务连续 120 秒无处理进展或内存不足时返回失败。请求与响应沿用同源校验及 `Cache-Control: no-store`。分析参数和报告结果的 `source_label` 对 AB‑32 设备记录返回「AB‑32 采集盒」，其余返回 `null`，预览和 PDF 仅显示已提供的标签。行为日志记录生成、下载账号和报告编号。
