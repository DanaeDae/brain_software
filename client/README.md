# Electron 客户端验证工程

Electron 外壳源码位于本目录。它从同一仓库的 `frontend/dist` 加载页面，并通过 `backend/.venv` 中的 Python 直接运行 `backend/src` 源码。运行数据默认位于 `.runtime-tools/electron-data`，仅供本地验证。

## 启动

先确保项目根目录已安装前端依赖，`backend/.venv` 已按项目文档配置。安装 Electron 依赖：

```powershell
cd client
npm install
```

双击 `启动验证版.bat` 会先构建仓库的前端，再启动 Electron。命令行也可以在项目根目录执行：

```powershell
npm run build --workspace frontend
npm --prefix client start
```

改动前端后需重新构建；改动 Python 后端后重新启动客户端。首次使用独立数据目录时以 `admin` / `admin` 登录并按提示设置新密码。旧 Electron-Client 的数据没有自动迁移。

关闭主窗口会隐藏到托盘，双击托盘恢复。采集中从托盘退出时，需先停止并保存。实时采集需连接已配对的 AB-32 采集盒。

## 自动测试

根目录 `npm test` 在构建前端后运行 Electron 单元测试和冒烟测试。单独验证 Electron 时，在项目根目录执行：

```powershell
npm run build --workspace frontend
npm run test:electron
```

只运行客户端单元测试时，使用 `npm --prefix client run test:unit`。前端构建就绪后，可用 `npm --prefix client run test:smoke` 单独运行桌面冒烟。

冒烟测试使用新的系统临时目录、虚构患者和测试专用的历史检查，运行实际 Electron 和 Python 后端。覆盖 HTTPS 登录、首次改密、拒绝其他回环证书、系统信息、后台隐藏导航、诊断包与审计、患者建档、已登录的 WSS、历史回放、EDF+/BDF+ 和批量 ZIP 导出，以及频谱报告经原生另存为写入 PDF。测试使用自动选择的保存路径，验证覆盖、取消、断连与下载中止行为。真实 AB-32、长时间采集、正式安装和升级在目标环境验证。

兼容桥只支持业务当前使用的一部分窗口接口；真实设备、自动更新、外部协议和跨产品数据迁移需要单独验证。

## 本地 debug 部署

在项目根目录执行 `npm run deploy:electron-debug`：构建当前前端，并把 Electron、前后端源码、前端构建结果及本机运行依赖部署到 `.debug/app`。完成后双击 `.debug/启动客户端.bat`。`.debug/data` 是独立调试数据库和运行日志，首次使用按提示设置账号密码；与正式数据和旧验证目录分开。`.debug/` 已加入 Git 忽略。

每次修改源码后重新执行部署命令。更新前请从托盘退出调试客户端；部署会替换应用快照并保留 `.debug/data`。该目录面向当前电脑的本地调试，Python 虚拟环境仍依赖本机安装的基础 Python，不是可移交给其他电脑的正式安装包。

## Windows 正式安装包

支持目标为 Windows 10/11 x64，构建机需要 Node.js、npm、uv、已安装项目依赖和 PyInstaller 6.22.3。项目根目录执行：

```powershell
npm ci --prefix client
uv sync --project backend --locked
uv pip install --python backend/.venv/Scripts/python.exe pyinstaller==6.22.3
npm run release:check
npm run build:electron-release
```

构建先校验 `release.json`，再构建前端、冻结后端并生成 NSIS 安装程序，Windows 输出到 `dist/electron/win-x64/`。打包后的 Electron 使用安装包内的前端和后端，不依赖目标电脑安装 Python；`.debug/` 和数据库不会进入安装包。安装程序需要管理员权限，将数据目录 `%ProgramData%\Aible\DigitalEEG\data` 授予本机 Users 组修改权限，数据库仍位于本机共享路径，但患者个人/临床字段已使用 SM4-GCM 加密，密钥由首次初始化的当前 Windows 用户 DPAPI 保护；其他 Windows 用户不能直接解密这些字段。同一 Windows 用户下的软件账号按原有权限使用。账号、元数据和其他表未因此获得整库加密，数据目录访问权限仍须按交付要求控制。

首次空库初始化后使用 `admin/admin`，登录时需要修改密码。安装升级前先退出客户端并备份该目录（包括 SQLite 数据库和原始记录），并按 [数据保护说明](../docs/develop/data-protection.md) 单独导出和验证密钥恢复包；安装和卸载不应删除该数据目录。当前流程不自动备份或迁移其他产品的数据，升级及卸载保留数据必须在独立测试环境核验。证书需要由交付方配置；无签名证书的构建产物未签名，可能触发 Windows 提示。正式交付前还应验证安装、升级、卸载、数据库迁移、真实设备及采集导出的完整链路。

装机时间由 NSIS 安装程序在安装末尾写入安装目录的 `installation.json`（UTC，精确到秒），再次安装或升级记录本次安装时间，启动不改写，卸载时删除。“设置 → 系统”中系统信息的“装机时间”和版本信息的“更新时间”共用此安装记录，均按北京时间显示。调试客户端、浏览器及没有有效记录的旧安装显示“非Windows客户端环境，暂无数据”。

## macOS 本地打包

在 Mac 上运行 `npm run build:electron-release:mac`（仓库根目录），或使用自动识别系统的 `npm run build:electron-release`。先安装 client 依赖以及 backend 虚拟环境中的 PyInstaller 6.22.3，完整步骤见 [部署文档](../docs/deployment.md#23-macos-本地安装包构建)。

仅构建当前 Node/Python 架构的 DMG：输出 `dist/electron/mac-arm64/` 或 `dist/electron/mac-x64/`。Windows 显式命令为 `npm run build:electron-release:win`。`npm run test:electron-release` 验证平台选择、构建配置与正式运行路径。

macOS 业务数据在 `~/Library/Application Support/Aible/DigitalEEG/data`，不在应用内；密钥在同级 `.digital-eeg-keys/`。本次提供未配置 Developer ID 签名/公证的本地验证包，密钥仍使用现有 POSIX 文件权限保护，未接入 Keychain，正式交付前必须另行完成安全适配与签名公证验收。

实际安装包可通过 `EEG_PACKAGED_ELECTRON` 指向 `.app/Contents/MacOS/数字化脑电工作站` 后运行 `node client/smoke.cjs` 验证。脚本在隔离数据目录执行同一组功能检查，包括诊断 ZIP 和后台强制退出后取件。测试通过仓库的 `backend/.venv` 生成测试专用历史记录，正式应用使用包内后端执行回放和导出。

打包前会运行本地 Electron 校验平台、架构及版本，并通过 `electronDist` 直接复用已安装的分发目录，避免在 packaging 阶段重新访问 GitHub 下载 Electron。本地 Electron 不完整时先使用 Node.js 22 LTS 执行 `npm ci --prefix client`；其他打包辅助工具首次使用仍可能联网。

## 发布包图标检查

- Windows 应用程序、安装器、卸载器和托盘共用 `icon.ico`。安装后检查桌面和开始菜单快捷方式、任务栏与托盘，在 100%、125%、150% 和 200% 缩放下确认脑形轮廓清楚。图标更新时用全新测试环境或新建快捷方式检查，避免 Windows 图标缓存干扰。
- macOS 应用和 DMG 使用 `icon.icns`。挂载 DMG 后检查卷图标，以及 Finder 列表和大图标两种显示大小。启动应用后检查 Dock，并在浅色和深色菜单栏中确认 `trayTemplate.png` 及其 Retina 版本可辨认。
