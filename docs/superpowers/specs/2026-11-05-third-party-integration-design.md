# 三方对接管理（原始设计）

> 更新：账号授权条款已被用户后续要求取消，当前以 [全局 Token 与帮助说明](2026-11-05-integration-global-token-design.md) 为准。现有 Token 不绑定账号，提供全系统已完成检查的读取与标准导出。

仅局域网 HTTP + 独立 Bearer Token，默认关闭。管理员后台在账号管理下新增“三方对接管理”，只提供接口开关、只读可复制地址、实际状态和 Token 管理；不提供网卡、端口、允许 IP 或高级设置。底层固定 IPv4 端口 8765，独立仅包含 /integration/v1 路由的服务，桌面内部 API 保持回环地址。软件后端退出则关闭对接。

Token 使用随机 32 字节以上密钥，仅返回一次，存哈希和可显示标识；每应用授权一个本地账号，可设置过期时间，可编辑名称/授权、启停、轮换。账号停用则拒绝访问。所有读写管理接口必须管理员权限。Token 不能调用内部 API，Cookie 不能调用外部 API。已授权的完整临床文件可能包含患者资料，授权表单须明确提示；不新增科研脱敏格式。

复用现有标准导出（EDF/BDF），不改变原始记录与编号，外部检查 id 使用现有 examination_uid，不暴露磁盘路径。每请求校验开关、Token 和所属账号；导出任务仅创建应用可访问，Token 轮换/停用/授权变更使旧任务不可用；支持 Idempotency-Key。检查仅包括已完成、未删除的已关联采集会话。列出当前格式能力，旧记录不伪装成可导出。状态返回安全错误码。并发、空间、到期清理由现有 ExportManager 约束。

保护采集：独立 HTTP 请求线程/事件循环不阻塞桌面；采集有活动会话时拒绝新的对外生成和下载，已有外部转换请求取消，流式传输分块复核采集/授权/总开关后终止；不新增设备读取者、不更改采样和记录写入。现有内部导出不被清理外部任务时误取消。通过测试验证而非宣称零资源影响。默认并发下载2，单次文件块不超过256KiB，临时任务沿用现有15分钟保留策略，状态接口返回到期信息（如可用）。

UI 直接复用 WorkstationHeader、ElMenu/ElMenuItem、AppIcon(link/user)、AppTable/分页、AppDialog、Element Plus 表单/开关/日期组件及已有 Token。两后台页面共享导航内容（业务组件），不新造公共控件，不重写账号管理。14px 正文，窄屏可操作。

管理契约：GET/PUT /api/admin/integration/config，PUT body {enabled}，响应 {enabled,status:'stopped'|'running'|'error',addresses:string[],error:string|null}。
GET /api/admin/integration/clients -> Client[]；POST 同路径 {name,owner_id,expires_at?:number|null} -> Client & {token:string}（201）。PUT /clients/{id} 同创建体；PUT /clients/{id}/active {active:boolean}；POST /clients/{id}/rotate -> Client & {token}。Client={id:number,name:string,owner_id:number,owner_username:string,token_hint:string,active:boolean,created_at:number,last_used_at:number|null,expires_at:number|null}。owner 下拉用现有 GET /api/admin/users（active账号）。

外部契约：GET /integration/v1/examinations?keyword=&completed_from=&completed_before=&page=1&page_size=20（最大100） -> {items,total,page,page_size}；GET /examinations/{uid}；POST /examinations/{uid}/exports body {format:'edf'|'bdf'} + Idempotency-Key UUID；GET /exports/{id}；GET /exports/{id}/file。每接口有 no-store，错误不泄漏 SQL/路径/堆栈。查询时间含开始不含结束，带时区 ISO8601。调用和管理变更留最小审计，日志禁止原文 Token。

非目标：HTTPS、IP 限制、实时波形、患者修改、采集控制、中心服务、Windows 自动改防火墙、独立 Windows 服务。Windows 防火墙是否允许端口由部署环境管理，运行成功不等于远端一定可达。
