# Windows 后端打包

在 Windows x64 上从仓库根目录执行（需要 uv）：

```powershell
uv sync --project backend --locked
uv run --project backend python scripts/prepare-gmssl.py --platform windows-x86_64
uv pip install --python backend/.venv/Scripts/python.exe pyinstaller==6.22.3
backend/.venv/Scripts/python.exe -m PyInstaller --noconfirm --clean --distpath .runtime-tools/frozen-dist --workpath .runtime-tools/frozen-build backend/packaging/eeg-backend.spec
```

产物为 `.runtime-tools/frozen-dist/backend/`。将整个目录部署到客户端的
`backend/`，必须保留 `_internal`；目标机器不需要单独安装 Python。
配置包含 Alembic 迁移脚本、发布清单及动态导入模块，不包含业务数据库。
全新桌面数据库一次性创建 `admin/admin`，首次登录必须修改密码。
构建环境和目标系统必须匹配，并在目标 Windows 版本上验证依赖兼容性。

```powershell
backend/eeg-backend.exe serve --port 8000
```

客户端通过 `CUtils.shell_execute` 传入 EXE 绝对路径、参数 `serve --port 8000`、
显示模式 `0` 来隐藏控制台。保留控制台构建以支持诊断和 CLI 命令。
启动后检查 `http://127.0.0.1:8000/api/health`；启动调用成功不等于服务就绪。

默认数据库为 `%ProgramData%\Aible\DigitalEEG\data\app.sqlite3`，支持 `EEG_DATA_DIR`
覆盖；安装器需授予运行用户数据目录修改权限。普通 serve 执行数据库迁移；
desktop-serve 在首次装机时创建默认管理员，后续启动不补建账号。
升级前停止旧服务并备份数据库；卸载保留业务数据。当前包只包含 HTTP 后端，
不包含 Vue 前端，也未改变本地页面的来源校验和登录 Cookie 策略。

## DragonDesk 自动启动

前端构建和后端打包完成后，从仓库根目录执行：

```powershell
npm run deploy:desktop -- "D:/客户端目录"
```

部署会备份 iShell.ini，保留原编码和无关配置，发布 frontend 和 backend。
旧文件保存在客户端的 .deployment-* 目录，可供回退；部署前停止要替换的后端。
正式安装器应根据最终安装位置生成 EEG_BACKEND 配置，不能沿用开发机绝对路径。
制作安装包时排除 `.deployment-*` 和 `iShell.ini.backup-*`，这些目录和文件仅供本机部署回退。
运行命令为 desktop-serve --port 8000 --runtime-file ABSOLUTE_PATH --frontend-dir ABSOLUTE_PATH。
状态文件默认位于 %ProgramData%\Aible\DigitalEEG\data\runtime\desktop.json。
8000 被占用时自动绑定其他本机端口；同一数据目录只允许一个桌面实例。

可验证冻结产物（使用临时数据库，不操作业务数据）：

```powershell
backend/.venv/Scripts/python.exe scripts/smoke_desktop.py .runtime-tools/frozen-dist/backend/eeg-backend.exe frontend/dist
```

## 桌面账号管理

首次装机使用 `admin/admin` 登录，必须先设置 8–32 位、同时包含英文字母和数字的新密码，再重新登录。管理员可在工作站顶部进入账号管理，创建、停用、启用医师账号和重置医师密码。新医师账号为 4–20 位字母、数字、下划线或短横线，不能为纯数字或保留名称；密码不能与账号相同。旧数据库升级时已有 `admin` 获得管理员角色，密码与状态不变；若仍使用默认密码，将撤销旧会话并要求改密。其他账号成为医师，旧凭据仍可登录。旧 `bootstrap.ini` 不再读取，已有文件可能包含明文密码，交付维护人员应妥善处理。升级前停止旧服务并备份数据库。

使用临时数据库验证打包后的首次初始化、强制改密和医师账号创建：

```powershell
uv run --project backend python scripts/smoke_bootstrap.py .runtime-tools/frozen-dist/backend/eeg-backend.exe frontend/dist
```

## 离线国密运行库（构建前必备）

构建机先执行 `uv sync --project backend --locked`，再从仓库根目录运行：

```powershell
python scripts/prepare-gmssl.py --platform windows-x86_64
```

macOS Apple Silicon 开发机运行 `python3 scripts/prepare-gmssl.py`。脚本按
`gmssl-manifest.json` 固定官方 GmSSL 3.2.0 发布资产及 SHA256，下载失败自动重试；
只提取目标动态库，不执行安装器、不安装到系统。源包内的运行库生成到
`backend/src/eeg_backend/resources/gmssl/<platform>/3.2.0/`，随源码调试部署复制，
并被 Git 忽略。PyInstaller 显式收集当前平台的动态库、来源摘要、许可证和绑定元数据；
缺失运行库时构建直接失败。运行时核对文件摘要、私有路径、精确版本及 GCM 结构大小，
不下载文件，不回退到系统安装的其他密码库。

隔离构建机可提前复制 `.runtime-tools/gmssl/downloads/` 缓存，再执行上述脚本并添加
`--offline`。离线模式仍验证 SHA256；Python 依赖也应提前通过 `uv` 缓存准备。
目标 Windows 电脑只需要完整安装包，不需要 Python、编译器或互联网。

Python 绑定使用官方仓库固定提交
`ca69e8caa1c5e536e377b4b8d92c783fd3739472`，由 `tool.uv.sources` 与 `uv.lock`
锁定源码归档和 SHA256；它保留上游版本号 2.2.2。
**不能直接安装 PyPI 的 2.2.2 发行轮子替换该提交**：旧发行轮子的 PBKDF2 符号已被
GmSSL 3.2.0 重命名，且其 SM4-GCM 上下文缺少末尾字段，会造成内存越界。
固定的官方提交已修正这两处；本项目没有修改其结构或实现密码算法。
GmSSL 3.1.1 发布版缺少该绑定使用的流式 GCM 接口，也不能替换。

原生代码许可证来自 GmSSL v3.2.0 官方 `LICENSE`，Python 许可证来自官方绑定源码，
均为 Apache-2.0，存放于 `packaging/licenses/` 并复制到运行库资源目录。
`get_gmssl()` 会拒绝与另一个同名 PyPI `gmssl` 包共存。

验证覆盖独立 hashlib PBKDF2-HMAC-SM3/HMAC-SM3 对照、RFC 8998 SM4-GCM
已知答案、认证失败、原生上下文相邻内存保护、缓存摘要和归档路径穿越拒绝。
Windows 资产可在 macOS 上下载校验和解包，但 Windows DLL 执行及完整安装包仍须在
Windows x64 实机完成验收。
