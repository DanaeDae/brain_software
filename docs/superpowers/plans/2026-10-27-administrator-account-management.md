# 管理员账号与医生账号管理实施计划

**目标：** 全新桌面安装首次强制修改管理员密码，管理员通过工作站管理医生账号。

**架构：** 扩展现有 SQLite 用户、登录会话和 FastAPI 权限依赖；Vue 根据会话角色与改密状态控制导航。后端始终独立执行权限校验。

**技术：** Python、FastAPI、SQLAlchemy、Alembic、Vue、Element Plus、Playwright。

**设计：** `docs/superpowers/specs/2026-10-27-administrator-account-management-design.md`。

## 全局约束

- 保留工作区现有未提交修改；沿用项目 UI token 和视觉规范。
- 本地离线运行；既有数据库不得重置账号、密码或业务数据。
- 默认密码仅用于全新桌面数据库的一次初始化；管理员密码恢复与医生自行改密不在范围。
- 所有新增或变更的接口均应遵守现有本地来源校验，密码不得写入日志或配置。

## 重点验证

1. 数据库迁移遇到已禁用、已锁定的 `admin`：只赋予角色，其余状态不变。
2. 空账号表、重启及并发启动：完成过初始化的数据库不会重新创建默认账号。
3. 待改密管理员直接调用 HTTP、WebSocket 及子窗口：业务和管理操作被拒绝。
4. 停用或重置医生密码后：已有会话失效，重置和使用会话并发时不能继续授权。
5. 浏览器在窄视口、长账号或错误消息下：改密和管理界面可操作，弹层符合视觉契约。

## 任务 1：账号模型与安全初始化

**文件：** `backend/src/eeg_backend/infrastructure/persistence/models.py`、`backend/src/eeg_backend/infrastructure/persistence/migrations/versions/0009_account_management.py`、`backend/src/eeg_backend/application/bootstrap_accounts.py`、`backend/src/eeg_backend/runtime/desktop.py`、相关迁移和桌面启动测试。

- [ ] 先写并运行失败测试：全新安装只创建一次待改密 `admin/admin`；已有数据库将准确的 `admin` 赋予管理员角色，其他账号为医生，保留密码及状态；空账号表和并发重启不得再次创建默认账号。
- [ ] 增加持久角色、改密状态、装机完成标记及审计记录结构；定义迁移，使已有数据库与新数据库的装机状态可区分。
- [ ] 在桌面启动的受控事务中完成一次性初始化，移除从 `bootstrap.ini` 自动补建账号的行为；不以数据库文件不存在作为唯一的安全判断。
- [ ] 运行迁移、启动和旧账号兼容性测试，确认全部通过。

## 任务 2：认证、强制改密和管理接口

**文件：** `backend/src/eeg_backend/application/auth.py`、`backend/src/eeg_backend/api/auth.py`、`backend/src/eeg_backend/api/acquisition.py`、新建账号管理 API 与服务模块、`backend/src/eeg_backend/main.py`、相关后端测试。

- [ ] 先写并运行失败测试：待改密会话只能查询会话、改密、退出及健康检查；HTTP 和 WebSocket 业务路径拒绝；错误当前密码不得改变数据；成功改密撤销所有会话。
- [ ] 在会话返回对象中包含角色与改密状态；分离允许待改密会话的认证依赖和普通业务认证依赖，WebSocket 使用相同规则。
- [ ] 先写并运行失败测试：匿名和医生不能管理账号；管理员可创建、列出、启用、停用、重置医生；重复账号及无效密码报错，停用或重置撤销会话，管理员账号受保护，审计不含密码。
- [ ] 实现管理服务和 `/api` 路由；对敏感更新采用事务并校验调用者当前权限，审计成功及失败，不输出密码。
- [ ] 运行认证、管理、采集和桌面 API 测试及后端 lint。

## 任务 3：改密与管理界面

**文件：** `frontend/src/types/auth.ts`、`frontend/src/api/auth.ts`、`frontend/src/stores/auth.ts`、`frontend/src/app/router.ts`、`frontend/src/views/LoginView.vue`、`frontend/src/views/WorkstationView.vue`、新增改密和管理视图及相关样式、规范和视觉契约测试。

- [ ] 先写并运行失败浏览器测试：首次管理员登录进入强制改密，无法导航到业务页面；成功改密后重新登录；医生不显示管理员入口且无权访问管理路由。
- [ ] 实现改密表单、会话状态、路由守卫及工作站管理员入口；错误信息明确，密码字段不保留或泄露。
- [ ] 先写并运行失败浏览器测试：管理员创建、启用、停用、重置医生账号并看到结果；覆盖校验失败、长内容、窄视口与弹层。
- [ ] 实现管理后台；同步 UI 规范正文、组件样式和视觉契约测试，修改 token 后运行 `npm run ui:sync`。

## 任务 4：文档与最终验证

**文件：** `README.md`、`backend/packaging/README.md`、必要的开发及部署文档。

- [ ] 更新全新安装、默认密码立即修改、现有数据库迁移与旧 `bootstrap.ini` 的处理，不描述尚未实现的恢复能力。
- [ ] 运行 `npm run ui:check`、前端构建、后端测试和 lint、相关浏览器测试；全局 UI 改动运行全量前端 E2E。
- [ ] 验证打包桌面首次启动与既有数据库升级；如真实 DragonDesk 或目标 Windows 环境不可用，明确记录未验证范围。
