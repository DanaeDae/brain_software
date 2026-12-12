# macOS 本地打包支持

已确认：保留 build:electron-release 自动选择当前系统，新增 :win / :mac 显式入口。支持 Windows x64 NSIS、macOS 本机 arm64/x64 DMG，分别输出 dist/electron/win-x64、mac-arm64、mac-x64。不做跨架构或 universal 构建。

复用 Vue 构建、PyInstaller spec、现有 GmSSL 平台清单；中间文件按平台架构隔离。正式 macOS 从应用资源启动无扩展名的后端，业务数据位于 ~/Library/Application Support/Aible/DigitalEEG/data，允许显式隔离目录覆盖。Windows 数据目录和安装配置保持不变。

当前范围为本地安装/手工覆盖升级，不接入 updater。优先提供本机构建的未签名 DMG；Developer ID、公证和离线票据的正式分发链路不在本次范围，文档明确限制。现有 POSIX 数据密钥保护仍为开发级文件权限方案，不升级或宣称为 Keychain。

替代方案：单独复制 Windows 脚本容易分叉；本次用一个构建入口与可测试的平台配置模块。Universal 需要合并多套 Python/原生库，暂不引入。
