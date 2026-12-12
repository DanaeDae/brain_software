# Electron 客户端开发约束

## 开发约束
- 开发时必须参考实际Electron框架的使用文档，目录：`https://www.electronjs.org/zh/docs/latest/`，禁止凭空想象 API 接口。
- 需要给前端调用的接口必须同步到`docs/develop/interface/electron-bridge.md`中

## 调试约束
- `.debug/` 为 Git 忽略的本机生成目录，不直接修改或提交其中的源码；源码位于 `client/`、`frontend/` 和 `backend/`。
- 需要验证客户端时，先从托盘退出调试客户端，在仓库根目录运行 `npm run deploy:electron-debug`，再使用 `.debug/启动客户端.bat`；部署必须保留 `.debug/data`。
- `.debug` 仅供本机调试，依赖本机 Python 环境，不作为跨电脑交付物；自动化测试使用独立临时数据。
- 开发完成后，询问我是否要整体部署到 `.debug/`下，以便于调试