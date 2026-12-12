# 局域网三方文件接口 v1

2026-11-06：本阶段仅提供“按检查号获取 EDF/BDF 文件”一个对外业务接口。先前分步查询、详情、申请导出、任务状态和任务下载接口已删除，旧路径返回 404。

## 唯一对外接口

```http
GET /integration/v1/files?examination_code=<检查号>&format=edf
Authorization: Bearer <TOKEN>
```

- `examination_code` 必填，1～64字符，精确匹配软件显示的检查号，由软件使用方提供。
- `format` 必填，仅 `edf` 或 `bdf`，对应 EDF+、BDF+。
- 有效应用 Token 可获取全系统支持导出的已完成检查；不绑定本地账号。
- HTTP 200 直接返回二进制附件；`Content-Disposition` 提供文件名，`Content-Length` 提供字节数，`X-Checksum-SHA256` 提供 SHA-256。收到并校验完整文件后才保存为正式结果。
- 请求内部等待生成，最长900秒；无需外部轮询、任务标识或幂等键。示例读取超时960秒。
- 每次调用创建独立内部任务，受现有单转换池、临时空间和任务数量限制；请求结束即回收本次任务和文件，避免占满后续调用配额。忙碌时返回409，稍后用相同检查号和格式重试。
- 等待与传输期间复核 Token、采集和记录状态；断连/超时取消本次未完成任务并释放槽位，已开始下载后的失效通过截断传输处理，客户端必须校验。
- 每秒全局60次请求、同时最多2个文件请求（包含等待与传输）。

错误 JSON 为 `{code,detail}`。401：Token无效；404：检查不存在/删除/未完成；409：采集忙碌、转换忙碌、来源不支持、生成失败/取消、空间不足或完整性问题；422：参数错误；429：频率或并发过高；503：服务关闭或异常；504：生成超时。

## 软件内文档及导出

“三方对接管理 → 三方接口调用帮助”显示唯一接口功能、地址、参数、响应、错误及 Python 3.8+/Java 17+ 调用示例，可复制示例、导出 Word（.docx）与 PDF。

`application/integration_documentation.py` 是内容唯一来源；帮助 JSON、Word、PDF 均使用该模型。文档包含当前服务地址（未开启时提供占位）、版本和上海日期；仅使用 Token/检查号占位符，不嵌入真实密钥或患者数据。文件导出依赖生产包 python-docx 与 ReportLab，不需要目标机器安装 Word、LibreOffice 或浏览器打印组件。

| 本机管理员接口 | 内容 |
| --- | --- |
| GET `/api/admin/integration/documentation` | 统一说明模型 |
| GET `/api/admin/integration/documentation/file?format=docx` | Word附件 |
| GET `/api/admin/integration/documentation/file?format=pdf` | PDF附件 |
| GET/PUT `/api/admin/integration/config` | 读取/修改开关 |
| GET/POST `/api/admin/integration/clients` | 列出/创建应用Token |
| PUT `/api/admin/integration/clients/{id}` | 名称和到期时间 |
| PUT `/api/admin/integration/clients/{id}/active` | 启用/停用 |
| POST `/api/admin/integration/clients/{id}/rotate` | 重新生成Token |

管理员接口只接受原有本机管理员会话，不能使用三方 Token。完整 Token 仅创建或重新生成时显示一次；停用、到期、轮换后失效。修改有效期使原授权代次失效。

## 部署与复用边界

独立对接服务随工作站运行，默认关闭。启用时仅使用 HTTPS 和 TLS 1.2 或以上版本，固定 IPv4 端口 8765。管理后台展示可复制的 HTTPS 地址。第三方程序使用受信 CA 验证证书，访问名须匹配证书的 SAN。应用 Token 应单独交付。

| 启动环境变量 | 配置 |
| --- | --- |
| `EEG_INTEGRATION_TLS_CERT` | PEM 证书链的绝对路径，叶证书在前 |
| `EEG_INTEGRATION_TLS_KEY` | 无口令的 PEM 私钥绝对路径，使用文件权限保护，供工作站运行账号读取 |
| `EEG_INTEGRATION_BIND` | 指定本机的一个 IPv4 地址，默认 `127.0.0.1`。跨机对接设置为对接网络上的本机 IPv4 |
| `EEG_INTEGRATION_HOSTNAME` | 可选，发布给调用方的域名或 IPv4，默认使用绑定地址。域名应解析到对接地址 |

工作站启动时读取上述配置。Windows 可在启动工作站的 PowerShell 会话中设置 `$env:EEG_INTEGRATION_TLS_CERT` 等变量，也可为运行账号持久配置后重启。只在 Windows 本机调用时，可将 `EEG_INTEGRATION_HOSTNAME` 设为 `localhost`，使用 SAN 包含 `localhost` 的证书。Linux Web 部署在 `/etc/digital-eeg/integration.env` 写入上表所需的变量，例如 `EEG_INTEGRATION_TLS_CERT=/etc/digital-eeg/integration/fullchain.pem`。证书应可由 `digital-eeg` 服务账号读取，私钥仅给予必要的文件读取权限。更新环境变量后重启工作站或 Linux 服务，再在管理后台启用对接。仅更换同路径证书时，关闭并重新启用接口即可重新加载。

缺少证书或证书、私钥加载失败时，接口保持关闭并在管理后台提示启动失败。升级前已启用的接口按同样规则启动，原 Token 可以继续使用。旧调用方应将地址改为 `https://` 并配置证书信任。局域网部署应在主机防火墙中只放行已授权的调用方及 TCP 8765。

复用现有 ExportManager、pyEDFlib 导出及核验和下载租约，导出完整时段、全部实际记录通道及事件注释。第三方接口的读取范围为符合条件的旧版 `synthetic` 内部记录。临时文件沿用现有清理机制。
