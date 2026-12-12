# 登录接口约定

开发环境：前端 `http://127.0.0.1:5173` 同源代理 `/api` 到本机 Python 服务 `8000`。
请求头 `X-EEG-Client: desktop`；写请求 Origin 必须在 `EEG_ALLOWED_ORIGINS` 中。
不设置 CORS 放行；该请求头用于防范普通跨站请求，不能当作身份认证或抵御本机恶意程序。

| 方法与路径 | 请求 | 成功响应 |
| --- | --- | --- |
| GET `/api/health` | 无 | `200 {"status":"ok"}`，数据库未迁移时为 503 |
| POST `/api/auth/login` | `username`、`password` | 返回 `id`、`username`、`role`、`must_change_password`、`advanced_access: false` 并设置 Cookie |
| GET `/api/auth/me` | 自动携带 Cookie | 返回当前账号、角色、实际强制改密状态及本会话 `advanced_access` |
| PUT `/api/auth/debug-mode` | 已完成首次改密的内置 `admin` 账号会话、`{"enabled": true/false}` | 更新本会话的调试暗门开关并返回当前账号和 `advanced_access` |
| POST `/api/auth/change-password` | `current_password`、`new_password` | 当前待改密账号验证原密码并设置新密码，成功返回 204 并撤销该账号的全部会话 |
| POST `/api/auth/logout` | 自动携带 Cookie | 204，并撤销当前会话和清除 Cookie |
| POST `/api/auth/admin-change-password` | 管理员会话及 `current_password`、`new_password` | 204；验证当前密码后修改自身密码，撤销全部管理员会话，有活动采集返回 409 |
| GET/POST `/api/admin/users` | 管理员会话；POST 仅提交 `username` | 列表包含管理员及医师并返回 `role`，管理员置顶；POST 以账号名作为临时密码创建医师账号，并标记待改密 |
| PUT `/api/admin/users/{id}/active` | 管理员会话及 `active` | 启用或停用医师，停用时撤销会话 |
| POST `/api/admin/users/{id}/reset-password` | 管理员会话，无请求体 | 204；将医师密码重置为账号名、标记待改密并撤销该账号全部会话 |

强制改密条件为数据库 `must_change_password=true`，或内置 `admin` 账号当前密码仍为 `admin`。内置默认密码按当前密码哈希判断，医师账号在后台新建或重置后设置该标记，以账号名作为临时密码。`POST /api/auth/login` 和 `GET /api/auth/me` 的 `must_change_password` 返回合并后的实际状态。待改密账号无法访问普通业务、管理员操作或采集 WebSocket。内置管理员仍使用默认密码时，清除数据库标记也无法解除限制。此时允许通过 `/api/auth/change-password` 验证当前密码并设置合规新密码，成功后撤销全部会话，使用新密码重新登录。

登录时账号支持 1–64 位 ASCII 字母、数字、下划线和短横线，登录密码为 1–128 位 ASCII 字母、数字、下划线和短横线，以兼容已有凭据和临时密码。新建医师账号为 4–20 位 ASCII 字母、数字、下划线或短横线，不能为纯数字或保留名称 `admin`、`root`、`test`（不区分大小写）。账号本人修改时设置的新密码须为 8–32 位 ASCII 字母和数字，且同时包含字母和数字，不得与账号完全相同；系统内置 `admin` 为账号规则例外。敏感词过滤暂未实现。无公开注册或找回密码接口。

401：账号或密码错误／无有效会话；403：请求来源不允许、权限不足或必须先改密；422：输入格式错误；
429：同一有效账号累计 5 次失败后锁定 5 分钟；成功登录清零，锁定到期重新计数。

会话采用 32 字节随机令牌，SQLite 仅保存 SHA-256 摘要，固定 8 小时有效。
Cookie 名 `eeg_session`，HttpOnly，SameSite=Strict，Path=/api。
重复登录轮换当前浏览器会话；退出不影响其他独立会话。
前端不将令牌放进 localStorage/sessionStorage，不读 Cookie；只记住成功登录的账号。

调试暗门在新会话默认关闭。仅已完成首次改密的内置 `admin` 账号（用户名和角色均为 `admin`）可以使用。其他账号的开关请求返回 403，`/api/auth/me` 始终返回 `advanced_access: false`。开关状态随当前会话保留，登出、会话轮换和到期时清除。登录账号的角色和原有业务权限继续生效。

CEF 接入时需先确定可信页面来源、Cookie 行为和桥接方式，再更新来源白名单，
不能简单放行 `null` 或任意 Origin。正式 HTTPS 环境启用 `EEG_COOKIE_SECURE=true`。


密码存储使用官方 `gmssl-python 2.2.2` 与随应用封装的 `GmSSL 3.2.0`，新建账号、初始化账号、改密和重置密码统一生成 PBKDF2-HMAC-SM3。每条记录独立生成 16 字节随机盐，派生 32 字节密钥，保存为 `$pbkdf2-sm3$v=1$i=300000$<32 位小写十六进制盐>$<64 位小写十六进制摘要>`；记录自带版本、算法和迭代次数，长度小于 `password_hash` 的 255 字符上限。校验使用恒定时间摘要比较，解析只接受规范格式及 10,000–1,000,000 次迭代，拒绝未知版本、非规范编码和超界成本。运行库不可用时拒绝执行密码派生，不回退到其他算法。

默认 300,000 次迭代来自本机 macOS arm64、原生 GmSSL 3.2.0 的开发基准：连续 5 次 32 字节派生中位数约 104 ms。这是工程成本选择，不代表特定合规认证或跨算法安全等价；发布目标硬件须复测交互延迟及并发负载。未知账号同样执行当前算法的密码校验，减少直接由缺少密码派生暴露账号是否存在的时间差；新旧算法执行时间不保证完全相同。

已有 Argon2id 仅保留只读校验（版本 19，内存成本最多 262,144 KiB、时间成本最多 10、并行度最多 16），不批量转换或要求重置密码。只有正确密码登录成功，才将该账号迁移至新格式；迁移与登录计数更新在同一条件更新中完成，须仍匹配验证时的原密码哈希、启用状态且未锁定，避免覆盖并发重置或绕过新锁定。失败或锁定登录不迁移；仅格式迁移不撤销其他有效会话，不修改角色和强制改密标记。内置 `admin/admin` 的强制改密判断同时覆盖新旧格式，仍以当前实际哈希为缓存键。
