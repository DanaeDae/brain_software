---
name: windows-release-qa
description: Use when preparing or resuming Windows x64 installer QA for the Digital EEG Workstation, including Windows App/RDP access, NSIS installation, installed application launch, or selection of desktop smoke scripts.
---

# Windows 安装版验证

按用户授权的范围推进：连接 → 确认并传输制品（或在 Windows 构建）→ 安装 → 启动 → 按需运行自动化。只准备流程或用户已暂停时，到此为止；只要求安装和启动时，看到登录页即停止，不跑功能冒烟。本技能不定义具体功能验收用例。项目发布、升级与回退要求见 [部署文档](../../../docs/deployment.md)。

## 连接 Windows

1. 确认获准使用的 Windows 测试机、当前局域网 IP 或主机名、系统版本和架构、远程登录权限，以及是否有人正使用该桌面。现场可用 `ipconfig` 查当前网卡 IPv4、`winver` 查版本，并在「设置 → 系统 → 关于」查系统类型、「设置 → 系统 → 远程桌面」确认已启用。打包和安装目标是 Windows 10/11 x64。
2. 在 Mac 上可用 `nc -vz -G 3 <Windows-IP> 3389` 检查默认 RDP 端口；端口连通只代表 TCP 可达。打开 [Windows App](https://learn.microsoft.com/en-us/windows-app/get-started-connect-devices-desktops-apps?tabs=macos-pc)，从「Devices → + → Add PC」填目标 IP 或主机名并连接。确认连接目标，用户直接在客户端输入凭据；遇到需要凭据或无法操作的 UAC 界面，由现场用户在设备上处理。密码不进聊天、命令或脚本。
3. 看到远端桌面后，打开 Windows PowerShell，用 `hostname`、`whoami` 核对主机和账号，再操作文件。连接中断或桌面被接管时，先恢复会话并核对当前窗口和前一条命令的结果，避免重复执行。在 RDP 中逐条执行短命令；输入法或按键映射影响输入时，切到英文键盘，长脚本通过文件传输后再运行。

## 取得并传输安装包

- 优先使用能确认对应目标源码快照的 Windows x64 NSIS 安装程序。记录产品版本、构建来源或快照标识及 SHA-256；版本号相同不能证明代码一致。有未提交改动时，单记 Git 提交也不足以标识快照。
- 从 Mac 传文件时，在该 PC 的连接设置里按 [Windows App 文件夹重定向说明](https://learn.microsoft.com/en-us/windows-app/device-audio-folder-redirection-teams#folder-redirection) 只映射本次传输目录，可设为只读。重连后在 Windows 文件资源管理器的「此电脑」找到映射目录，将文件复制到 Windows 本地测试目录再使用。策略不允许映射时，改用已获准的制品库或共享渠道。Mac 用 `shasum -a 256 "<文件路径>"`，Windows 用 `Get-FileHash -Algorithm SHA256 -LiteralPath '<文件路径>'`；核对两端哈希一致后再解压或安装。
- 没有匹配安装包时，传完整的目标源码快照和锁文件到 Windows 独立工作目录，不覆盖原有 checkout。源码包排除凭据、数据库、采集记录、密钥、`.debug`、`.runtime-tools` 和本机依赖。当前项目的 PyInstaller 后端和 NSIS 安装包要求在 Windows x64 上构建；Mac 不直接运行 Windows 打包命令。

在 Windows 构建机的仓库根目录执行以下命令。构建需要 x64 Node.js 22.12+、npm、Python 3.11+ 和 uv，并能访问依赖来源；每一步成功后再执行下一步。

```powershell
npm ci
npm ci --prefix client
uv sync --project backend --locked
uv pip install --python backend/.venv/Scripts/python.exe pyinstaller==6.22.3
npm run release:check
npm run build:electron-release:win
```

在 `dist/electron/win-x64/` 中选本次生成的 NSIS 安装程序，记录其路径和哈希。`win-unpacked` 中的应用 EXE 不能验证安装器行为。

## 安装和启动

1. 使用专用测试机或快照，确认现有安装和数据情况。升级前按部署文档退出客户端并备份；不要用正式患者数据做测试。NSIS 是按计算机安装，即使之后用隔离数据目录启动，安装器仍会配置共享数据目录。
2. 从 Windows 本地磁盘运行经核对的安装程序，由获准的管理员完成 UAC 和安装向导。记录实际安装目录，确认向导完成和开始菜单快捷方式出现；若向导提供完成后立即运行的选项，取消勾选，以便在下一步明确用普通账号启动。安装后的软件运行不需要 Node.js 或 Python。
3. 使用普通 Windows 测试账号从「开始菜单 → 数字化脑电工作站」启动，等到登录页；通过快捷方式属性确认指向已安装的 `数字化脑电工作站.exe`。默认数据目录为 `%ProgramData%\Aible\DigitalEEG\data`。仅在专用测试环境下走默认目录；如需隔离手工启动，在 Windows PowerShell 给该进程设 `EEG_ELECTRON_DATA_DIR` 指向新的测试目录，再启动实际安装的 EXE。隔离启动不能证明默认目录权限。
4. 后续换启动方式或运行脚本前，从托盘退出本次启动的客户端并等待其后端退出。仅关闭主窗口可能仍留在托盘，单实例锁会阻止再次启动。

隔离手工启动示例（换成实际安装路径，在新的普通用户 PowerShell 窗口运行）：

```powershell
$env:EEG_ELECTRON_DATA_DIR = Join-Path $env:TEMP ("eeg-win-qa-" + [guid]::NewGuid())
Start-Process -FilePath 'C:\实际安装目录\数字化脑电工作站.exe'
Remove-Item Env:EEG_ELECTRON_DATA_DIR
```

## 选择自动化入口

从对应源码快照的仓库根目录运行。只执行本次范围需要的脚本；安装启动检查本身不需要跑下面的功能冒烟。

| 目的 | 入口与边界 |
| --- | --- |
| 发布配置与运行路径 | `npm run release:check`、`npm run test:electron-release`；源码检查，不会安装或启动目标制品。 |
| Windows 平台约束与桌面部署脚本 | `npm run test:windows`、`npm run test:desktop`；源码测试，不验证 Windows 实机安装。 |
| 源码 Electron 冒烟 | 安装根目录及客户端依赖，执行 `uv sync --project backend --locked` 和 `npm run build`，确保未设置 `EEG_PACKAGED_ELECTRON`，再运行 `npm --prefix client test`。用于源码回归。 |
| 已安装 Electron 冒烟 | 仅在获准跑功能冒烟时运行 [client/smoke.cjs](../../../client/smoke.cjs)，以实际安装后的应用 EXE 为目标。 |

已安装版冒烟的测试机需有对应源码、Node.js、`npm ci --prefix client` 安装的 Playwright，以及通过 `uv sync --project backend --locked` 准备的 `backend/.venv/Scripts/python.exe`（脚本用它检查诊断 ZIP；应用使用打包后端）。在交互桌面的 PowerShell 中运行，先确认下面的路径是本次安装的应用，且该应用已从托盘退出：

```powershell
$env:EEG_PACKAGED_ELECTRON = 'C:\实际安装目录\数字化脑电工作站.exe'
try {
    if (-not (Test-Path -LiteralPath $env:EEG_PACKAGED_ELECTRON -PathType Leaf)) {
        throw '找不到已安装的客户端 EXE'
    }
    node client/smoke.cjs
    if ($LASTEXITCODE -ne 0) { throw "安装版冒烟失败，退出码：$LASTEXITCODE" }
} finally {
    Remove-Item Env:EEG_PACKAGED_ELECTRON -ErrorAction SilentlyContinue
}
```

脚本使用临时数据，包含功能操作，会终止自己启动的测试后端；截图在 `.runtime-tools/electron-smoke/`，临时数据路径在输出中。脚本会替换诊断 ZIP 的保存对话框，并且不走默认共享数据目录。脚本通过不能替代原生保存窗口、默认目录权限、安装升级或首次启动失败取件的实机证据。

记录已完成阶段、目标系统和运行账号类型、安装包哈希、实际安装路径、执行的命令及退出码、证据位置和未执行的项目。结束或暂停时停掉本次开启的传输服务或移除本次临时映射，保留需要续测的制品和记录。
