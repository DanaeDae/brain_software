# 数字化脑电工作站部署文档

本文面向部署和维护人员，说明 Windows Electron 客户端的构建、安装、升级与检查、macOS 本地安装包构建，以及开发环境启动方法和远程 Linux Web 部署（第 8 节）。以当前仓库实现为准；正式交付前需在目标环境完成安装和业务验收。

## 1. 部署方式

| 方式 | 用途 | 数据目录 | 目标机器是否需要 Python |
| --- | --- | --- | --- |
| macOS Electron 本地包 | 本地安装验证（未配置签名公证） | `~/Library/Application Support/Aible/DigitalEEG/data` | 不需要 |
| Windows Electron 安装包 | 面向交付的客户端 | 默认 `%ProgramData%\Aible\DigitalEEG\data` | 不需要 |
| Electron 本机调试 | 开发机调试 | 仓库下 `.debug/data` | 需要本机基础 Python |
| 前后端源码启动 | 开发和接口调试 | Windows 默认 `%ProgramData%\Aible\DigitalEEG\data`；其他系统默认用户目录下 `.digital-eeg-demo` | 需要 |
| Linux Web 服务 | 远程浏览器访问 | `/opt/digital-eeg/data` | 脚本安装独立 Python |

本系统由 Electron 客户端、Vue 前端、Python 后端和 SQLite 数据库组成。桌面部署由 Electron 拉起本地后端；远程 Web 部署由 systemd 启动后端，通过 Nginx 提供页面与接口。

## 2. Electron 安装包构建

### 2.1 Windows 构建环境

- Windows 10/11 x64 构建机；安装 Node.js 22.12 或以上版本、npm、Python 3.11 或以上版本及 uv。
- 可访问项目依赖来源，且已取得完整源码和锁文件。
- 打包前确认 `release.json` 中的版本信息。该文件是版本唯一手工维护来源；如需更改，修改后运行 `npm run release:sync` 和 `npm run release:check`，不要手工修改生成文件。

### 2.2 Windows 构建步骤

在仓库根目录打开 PowerShell，依次执行：

```powershell
npm ci  # 按锁文件安装根目录及前端依赖
npm ci --prefix client  # 按锁文件安装 Electron 客户端依赖
uv sync --project backend --locked  # 按锁文件安装后端依赖
uv pip install --python backend/.venv/Scripts/python.exe pyinstaller==6.22.3  # 安装指定版本的后端打包工具
npm run release:check  # 检查发布版本信息及生成文件是否一致
npm run build:electron-release  # 构建前端、打包后端并生成 Windows 安装程序
```

构建脚本会检查发布信息、构建前端、冻结后端并生成 Windows x64 NSIS 安装程序，产物位于 `dist/electron/win-x64/`。安装包包含前端及后端运行依赖，不包含业务数据库或 `.debug` 数据。

`dist/electron/` 是本次构建输出目录，不纳入 Git，也不作为正式发布的长期归档位置；后端冻结中间产物仍位于 `.runtime-tools/`。验收通过后，将实际验收的安装包连同校验值、发布说明和构建信息（产品版本、Git 提交及构建标识）归档到独立制品存储，按版本及平台区分，禁止以重新构建的文件覆盖同一正式发布版本。离线交付和后续回退均使用已归档的安装包。

构建完成后应核对安装包版本和来源。签名证书由交付方配置；未签名的安装包可能触发 Windows 提示。

### 2.3 macOS 本地安装包构建

在目标架构的 Mac 上构建：Apple 芯片使用 arm64 Node.js/Python，Intel 使用 x64 Node.js/Python。暂不支持跨平台、跨架构和 universal 构建；构建前会验证 Python 与 Node.js 架构一致。安装 Xcode Command Line Tools、Node.js 22 LTS（22.12+）、Python 3.11+ 和 uv。本次使用 Node.js 22 验证；Node.js 26 在本机出现 Electron 解压不完整的问题，macOS 打包请使用 Node.js 22 LTS。

```bash
npm ci
npm ci --prefix client
uv sync --project backend --locked
uv pip install --python backend/.venv/bin/python pyinstaller==6.22.3
npm run release:check
npm run build:electron-release:mac
```

`npm run build:electron-release` 自动按当前系统构建；`:win` / `:mac` 显式指定系统，错误系统会在构建前报错。Windows 原有构建命令继续有效，也可使用 `npm run build:electron-release:win`。

macOS 输出位于 `dist/electron/mac-arm64/` 或 `dist/electron/mac-x64/`，交付本地安装使用其中的 DMG；其中的 `.app` 已包含 Vue 页面、Python 后端及原生依赖，运行不需要 Python。首次构建需要联网下载构建依赖。 打包阶段复用 `client/node_modules/electron/dist`，预先检查该运行时的平台、架构与版本，不重复下载 Electron；本地安装不完整时立即报错，需使用 Node.js 22 LTS 重新执行 `npm ci --prefix client`。electron-builder 的其他辅助工具首次使用时仍可能下载。后端中间产物位于 `.runtime-tools/release-backend/<平台架构>/`。

当前 macOS 包明确关闭 Developer ID 签名与公证，仅用于本地安装验证，Gatekeeper 可能阻止运行；本次不提供正式分发签名链路，也不指导关闭系统安全功能。正式交付需要后续配置 Developer ID、Hardened Runtime、签名、公证与离线公证票据，并验证签名过程中 GmSSL 来源校验值的一致性。

打开 DMG，将应用拖入 Applications 后运行。数据默认位于 `~/Library/Application Support/Aible/DigitalEEG/data`，可通过 `EEG_ELECTRON_DATA_DIR` 指向隔离目录；它与开发数据和 Windows 数据不自动迁移。密钥位于 data 同级 `.digital-eeg-keys/`，现有 POSIX 实现仅以文件权限保护，未接入 macOS Keychain，不应作为已完成生产安全适配的版本。

本地升级时停止采集、等待保存和导出、彻底退出应用，备份 data 与同级密钥目录，再用新版 `.app` 替换原应用。替换应用不会主动清理上述数据；数据库迁移后若要回退，仍须恢复匹配版本的备份。不要将正式数据用于打包或自动化测试。

验证范围包括隔离后端启动、登录、患者和历史记录、回放导出、Dock/菜单栏行为；真实设备、目标 macOS 版本、Intel 包和正式签名公证需分别实机验收。

## 3. 首次安装与启动

1. 确认目标机器为 Windows 10/11 x64，准备管理员权限，并检查剩余磁盘空间。
2. 运行经确认的安装程序，按安装向导选择目录并完成安装。安装程序创建桌面和开始菜单快捷方式。
3. 启动“数字化脑电工作站”，等待本地服务就绪并显示登录页。
4. 全新空数据库首次启动后，使用 `admin` / `admin` 登录，按提示修改密码，再用新密码重新登录。管理员可创建和管理医师账号。
5. 在系统设置中填写机构和科室信息，按现场要求配置其他已支持的选项。
6. 使用测试数据执行第 6 节的验收，确认后再投入现场使用。

默认数据目录为 `%ProgramData%\Aible\DigitalEEG\data`，数据库文件为该目录下的 `app.sqlite3`。安装程序会将此目录的修改权限授予本机 Users 组，同一电脑的 Windows 用户共享数据；可访问该目录的用户能够直接读取或修改其中的数据，应按现场要求管理 Windows 账号和访问权限。

关闭主窗口可能将客户端隐藏到系统托盘；需要彻底退出时，从托盘菜单退出。如正在采集，应先按提示停止并保存。

## 4. 数据备份、升级和回退

1. 提前确认当前软件版本、安装包版本、数据目录和回退方案。停止采集，从托盘退出客户端，确认后台服务已停止。
2. 将整个数据目录备份到受控位置，包括 SQLite 数据库、原始采集记录及其他业务文件；记录备份时间和版本。不要只复制数据库而遗漏原始记录。
3. 运行新安装包，在替换确认页核对当前版本、目标版本、产品规格和只读安装路径，再点击「替换安装」。同版本重装和不同产品规格之间的替换沿用原目录。若原目录已删除且所在磁盘可写，安装器会在原路径重建。磁盘离线、目录不可写或尝试降级时，安装器会停止。启动客户端后检查登录、患者资料、历史记录及回放／导出。启动过程可能执行数据库迁移。
4. 在独立测试环境验证升级、卸载及数据保留行为。安装与卸载设计为保留数据目录，但不能以此替代备份和现场验证。
5. 如升级失败，停止客户端并保留故障日志。恢复旧版本前先评估数据库迁移兼容性；必要时将整个数据目录恢复至升级前备份，并使用与备份匹配的旧版本。恢复会丢失备份之后新增的数据，应先确认影响。

本流程不自动迁移其他产品的数据。切勿使用测试数据库覆盖正式数据库。

## 5. 开发与调试部署

### 5.1 源码启动

准备 Node.js 22.12+、Python 3.11+、uv。推荐先设置隔离的数据目录，再在仓库根目录执行：

```powershell
$env:EEG_DATA_DIR = 'D:\Aible\EEGDevData'  # 指定隔离的开发数据目录
npm run setup:demo  # 安装依赖并初始化数据库
uv run --project backend python -m eeg_backend.cli create-user technician  # 交互式创建登录账号
npm run dev  # 启动本地前端与后端服务
```

打开 `http://127.0.0.1:5173`。`create-user` 交互式设置账号密码，已有可用账号时可直接登录。`setup:demo` 安装开发依赖并迁移指定的开发数据库。开发服务仅监听本机，按 Ctrl+C 停止。

`.env.example` 仅为环境变量示例，不会自动加载。需要自定义目录时，应在初始化和启动前使用相同的 `EEG_DATA_DIR`。

### 5.2 Electron 本机调试

在仓库根目录执行：

```powershell
npm ci  # 安装根目录及前端依赖
uv sync --project backend --locked  # 按锁文件安装后端依赖
npm ci --prefix client  # 安装 Electron 客户端依赖
npm run deploy:electron-debug  # 构建并部署本机调试版
```

双击 `.debug/启动客户端.bat` 启动。更新源码后，从托盘退出调试客户端并重新执行部署命令；部署替换应用快照，保留 `.debug/data`。该目录依赖本机 Python 环境，仅用于当前电脑调试，不是可交付安装包。

开发时也可参考 [Electron 客户端说明](../client/README.md)。源码启动、Electron 验证和 `.debug` 各自的数据目录不同，不会自动迁移彼此数据。

## 6. 部署后检查

使用隔离测试数据，至少检查以下项目：

- 客户端正常启动，本地服务就绪，登录、首次修改密码及退出正常。
- 机构设置可保存；患者建档、查询、编辑及历史记录列表正常。
- 对已支持的数据，检查回放和 EDF+/BDF+ 导出，确认文件能保存并由独立工具读取。
- 如交付范围包含实时采集，使用指定的 AB-32 和固件验证配对、连接、开始采集、停止保存、断连处理及已声明的阻抗能力。
- 在目标 Windows、显示器及权限环境下检查窗口、显示校准、托盘退出，以及升级前后业务数据完整性。

可使用 [Electron 冒烟测试](../client/README.md#自动测试) 验证安装版读取已完成的检查和导出结果。真实设备、无线链路、阻抗精度、目标屏幕物理尺寸及安装包行为按实际交付组合验收。

## 7. 常见问题

| 现象 | 检查方法 |
| --- | --- |
| 客户端提示本地服务启动失败或超时 | 按下方「收集诊断日志」取件，并检查数据目录权限、磁盘空间及是否已有实例。桌面服务优先使用 8000 端口，冲突时可能选择其他本机端口。 |
| 登录失败 | 确认使用正确的数据目录及账号；新空库首次使用默认管理员并按提示改密，已有数据库的账号密码不会因升级重置。 |
| 看不到已有患者或记录 | 先确认是否启动了正式版、源码版或 `.debug`，再核对各自的数据目录；不要直接用其他数据库覆盖。 |
| 导出后找不到文件 | 检查浏览器或客户端的保存对话框和目标路径，并以实际落盘文件为准。 |
| 设备无法搜索或连接 | 检查 AB-32 的供电和网络。确认采集盒与工作站网络可达，并在「采集盒设置」核对配对状态。 |

### 收集诊断日志

- 软件可打开时，由管理员进入「管理后台 → 日志管理 → 系统日志」，选择故障前后的时间，点击「导出诊断包」并保存 ZIP。导出包含所选时段的全部运行事件和本地性能摘要。
- 软件无法打开时，复制下表目录中形如 `client-YYYY-MM-DD-000000.jsonl` 和 `backend-YYYY-MM-DD-000000.jsonl` 的文件，包括同日期的其他轮转段。向维护人员提供故障发生的大致时间和页面错误提示。

| 环境 | 日志目录 |
| --- | --- |
| Windows 安装版 | `%ProgramData%\Aible\DigitalEEG\data\logs\` |
| macOS 本地安装包 | `~/Library/Application Support/Aible/DigitalEEG/data/logs/` |
| 本机 `.debug` 调试版 | 仓库下 `.debug/data/logs/` |
| Linux Web | `/opt/digital-eeg/data/logs/`，提供 `backend-*.jsonl` |

设置了 `EEG_ELECTRON_DATA_DIR` 时，在指定的数据目录下找 `logs/`。日志最多保留最近 14 个自然日，客户端和后端各最多 32 MiB，达到容量上限时最旧的归档会先清理。目录不存在或无法读取时，先检查剩余磁盘空间和当前系统用户的访问权限，并保留现场错误提示。

升级前已有的 `backend.log` 继续保留。日常取件仅使用上面的 ZIP 或指定 JSONL 文件，数据库、患者记录、密钥和历史原始日志均应留在受控位置。更多后端独立打包及旧 DragonDesk 宿主部署方式见 [后端打包说明](../backend/packaging/README.md)。

### 安全审计与消息中心

管理后台的「安全审计」可查询操作并按条件导出 CSV。「消息中心」显示磁盘空间、本地服务和审计异常。审计写入失败时，业务按原有鉴权和错误处理继续执行。请按消息提示核查故障时段的审计覆盖。

Windows 审计库位于当前运行账号的 `%LOCALAPPDATA%\Aible\DigitalEEG\audit\<数据目录标识>\`。应使用固定 Windows 账号运行，并在交付时核对审计目录 ACL 和该账号的密钥访问。开发环境的审计库位于运行数据目录的 `audit/`。消息数据库独立保存于运行数据目录。审计库和 CSV 都包含访问记录，售后诊断 ZIP 不包含这些文件。一期暂不自动归档或清理。

`EEG_DISK_WARNING_BYTES` 控制剩余空间预警，默认 2 GiB。根据工作站采集时长和数据盘容量确定交付值。实际无法写入时仍按业务错误提示。审计链能发现中间缺失或修改，整库回滚和尾部截断需要外部留存证据才能可靠判定。

## 8. 远程 Linux Web 部署

浏览器部署不需要 Electron。服务器提供统一页面和 API 地址；患者、历史记录和回放使用服务器数据目录。窗口置顶、托盘、访问电脑的系统音量/亮度等桌面能力不属于 Web 部署范围。未迁移本地业务数据时，服务器不会显示本地患者记录。

### 一键部署

本机准备 Node.js 22.12+、npm、Python 3.11+ 和 uv，服务器需为 x86_64/aarch64 Linux、glibc 2.17+、systemd，具有 root 或免密 sudo 权限。服务器需能访问 conda-forge 和 Python 包源。部署复用 Nginx 并生成项目专属的 TLS 配置。

```bash
npm run deploy:linux -- --host eeg.example.com \
  --tls-cert /etc/digital-eeg/web/fullchain.pem \
  --tls-key /etc/digital-eeg/web/privkey.pem
```

未传入的 SSH 主机和账号可交互输入。使用 SSH 私钥时可另传 `--key`，否则交互输入密码。证书及 Web 私钥需事先放在服务器上，私钥应由 Nginx 主进程读取并使用受限文件权限。部署工具只传递证书文件路径。

```bash
npm run deploy:linux -- --host 172.30.91.13 --user root --key ~/.ssh/id_ed25519 \
  --origin https://eeg.example.com:8092 \
  --tls-cert /etc/digital-eeg/web/fullchain.pem --tls-key /etc/digital-eeg/web/privkey.pem
```

- 默认访问 `https://<服务器主机>:8092/#/login`，Nginx 使用 TLS 1.2 或以上版本，后端回源仅监听 `127.0.0.1:18092`。TLS 1.3 取决于 Nginx 链接的 OpenSSL 版本。可通过 `--port`、`--backend-port` 和 `--ssh-port` 修改端口。
- 新数据库创建 `admin / admin`，首次登录要求修改密码；重复部署不重置账号和数据。
- `--origin` 指定浏览器实际访问的 HTTPS 地址。证书 SAN 应包含该地址的域名或 IP。使用内部 CA 时，部署机、服务器和浏览器均需信任该 CA。如果保留上游反代，应配置其通过 HTTPS 回源、验证上游证书并传递外部 Host。
- 第三方对接端口有独立的 HTTPS 配置，参见 [第三方对接部署](develop/interface/third-party-integration.md#部署与复用边界)。
- 应用放在 `/opt/digital-eeg/releases/`，当前版本由 `/opt/digital-eeg/current` 指向；业务数据位于 `/opt/digital-eeg/data/`。
- 独立 Python 3.11 运行环境位于 `/opt/digital-eeg/runtime/`。CentOS 7 使用已验证的 `scripts/linux/requirements-x86_64-manylinux_2_17.txt`，兼容旧 glibc，不替换系统 Python。其他平台按目标架构解析二进制依赖。兼容清单独立于桌面 `backend/uv.lock`，更新后需在目标 Linux 上重新验收。
- 部署包采用白名单，仅上传后端源码、构建页面、版本元数据及部署运行脚本，不上传本地 `.env`、数据库、原始记录、虚拟环境或 Electron 文件。
- 重复部署在迁移前停止本项目服务并备份 SQLite；新版本启动失败时尝试恢复原版本及数据库。备份位于 `/opt/digital-eeg/backups/`；长期备份仍需同时保留整个 data 目录。
- 默认仅放行本项目访问端口；上游安全组、网络 ACL 或 VPN 限制需要在对应网络环境配置。

### 运维与验证

```bash
systemctl status digital-eeg-web
journalctl -u digital-eeg-web -n 100 --no-pager
systemctl restart digital-eeg-web
curl https://eeg.example.com:8092/api/health
```

本地部署工具验证：`npm run test:linux-deploy`；上线后验证登录、患者查询、历史检查和回放。脚本完成时会检查本机访问服务的实际外部地址。服务以独立的 `digital-eeg` 系统账号运行，数据目录跨发布保留；单 worker 沿用现有 SQLite 与采集/导出管理器约束。
