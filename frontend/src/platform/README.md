# 宿主适配

windows.js 封装 DragonDesk 窗口接口。backend.js 封装后端启动、状态文件读取、
身份健康检查及重试；组件不直接调用 CefClient。

客户端先加载 frontend/index.html#/login。本地登录页使用 iShell.ini 的 EEG_BACKEND
配置，通过 Utils.shell_execute 隐藏启动 desktop-serve，服务就绪后进入后端托管的
同一登录页。业务请求与 Cookie 均保持同源，不在 file 页面提交密码。

配置路径采用 json: 前缀的 ASCII JSON，支持中文和空格安装路径。运行状态为协议 v1，
端口由后端真实绑定并回传；不能仅凭回调或 PID 判定服务就绪。普通浏览器不启动进程，
使用原有同源 API/Vite 代理。后端断开时禁用登录，提供重试连接。
