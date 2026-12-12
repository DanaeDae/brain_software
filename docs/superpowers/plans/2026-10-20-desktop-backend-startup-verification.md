# 桌面后端启动验证记录

日期：2026-10-20。对应设计：`../specs/2026-10-20-desktop-backend-startup-design.md`。

## 真实 DragonDesk 109

- 本地 Vue 登录页面自动调用原生 Utils.shell_execute 启动 backend/eeg-backend.exe。
- 原生 key_read 和 file_read 均验证通过，支持中文安装目录和 json: 配置路径。
- 健康校验后进入后端托管的同一登录页，登录按钮启用。
- 测试进程占用 8000 时，客户端实际连接至 54445，admin 登录进入工作站成功。
- 暂时配置不存在的 EXE 时，原生返回 -2，登录保持禁用并显示重试入口；恢复配置并重试后连接成功。
- 验证完成后关闭诊断客户端，使用无调试参数的正常客户端重新启动；19229 调试端口关闭。
- 正常运行后端重新绑定 8000，运行状态和健康身份一致。
- 既有业务数据库保留在 C:\ProgramData\Aible\DigitalEEG\data\app.sqlite3；没有预置或重置账号。

## 冻结 EXE

`scripts/smoke_desktop.py` 已对构建目录和客户端最终 backend 目录分别通过测试：
临时数据库初始化、端口冲突回退、身份校验、健康探测 CORS、前端页面、登录 Cookie、
发布资源和同一数据目录重复启动保护。服务进程 PATH 中不包含 Python。

## 自动化与审查

- 后端：150 passed, 1 skipped。
- 桌面启动/部署 Node 测试：8 passed；窗口桥接 Node 测试：13 passed。
- UI Token 检查、TypeScript 检查和 Vite 构建已通过。
- 删除请求失败与删除成功后列表刷新失败两条浏览器回归均通过。
- 全量最终 npm test：退出码 0，150 项后端通过、1 项跳过，65 项前端 E2E 通过；UI Token/发布清单/窗口桥接测试、类型检查和 Vite 生产构建通过。
- 独立审查提出的删除后刷新错误遗漏已通过失败测试复现并修复，复审无剩余问题。

## 交付边界

关闭/隐藏客户端窗口不停止可复用的后台进程。升级前需要停止旧后端；安装器需配置
ProgramData 数据目录权限并按最终安装目录生成 EEG_BACKEND 配置。
部署备份与业务数据库不应打入正式安装包。
