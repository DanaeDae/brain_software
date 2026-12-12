# 脑电工作站打包工具使用手册

使用打包工具，从选定的工作站源码生成 Windows `.exe` 安装包或 macOS `.dmg`。本手册以 Windows 为例。

## 1. 准备构建环境

- 构建 Windows 安装包使用 Windows 10/11 x64。准备 x64 Node.js 22.12 或以上版本、npm、Python 3.12 和 uv，并确认 `node`、`npm`、`uv` 能从终端运行。
- 准备要发布的源码及锁文件。项目目录应是直接包含 `release.json` 和 `scripts/build-electron-release.mjs` 的仓库根目录，并支持从工具传入输出目录。使用分支打包时，还需将 Git 加入 PATH，并选用可信仓库与分支。
- 使用「当前工作区」打包时，在该项目根目录打开 PowerShell，依次执行以下命令准备依赖。选择分支打包时，工具会在临时工作树内根据该分支的锁文件准备依赖并复用下载缓存。首次下载依赖或打包辅助工具需要访问依赖来源。

```powershell
npm ci
npm ci --prefix client
uv sync --project backend --locked --python 3.12
uv pip install --python backend/.venv/Scripts/python.exe pyinstaller==6.22.3
```

构建 macOS `.dmg` 时，在相应架构的 Mac 上打开打包工具 `.app`，按 [macOS 构建环境说明](../../docs/deployment.md#23-macos-本地安装包构建) 准备依赖。当前 macOS 包供本地安装验证。

## 2. 打开工具并填写参数

双击仓库下 `tools/release-packager/dist/win-x64/脑电工作站打包工具.exe`。如果拿到的是 Windows ZIP，先解压到一个目录，再打开其中的工具 EXE。

| 界面字段 | 怎么填写 |
| --- | --- |
| 项目目录 | 工具会尝试识别项目，并显示完整路径。确认路径对应要打包的源码。需要更换时，点击「选择项目目录」，选择仓库根目录。 |
| Git 分支 | 默认使用当前工作区，包含本地改动。选择本地或已获取的远端分支时，按其提交打包。更新远端分支列表可先在项目目录执行 `git fetch`，再重新选择项目目录。 |
| 软件版本 | 只读显示所选源码 `release.json` 中的 `product_version`，例如 `V1.0.2-rc.1`。 |
| 产品规格 | 默认采用项目配置，可为本次构建选择规格，例如 `NS-M0801`。「全量」支持 8、16、32 通道配置。历史项目的构建脚本若不支持临时规格参数，请使用其发布清单中的规格。 |
| 版本说明 | 只读显示 `release.json` 中与当前版本对应的说明。安装后的「设置 → 系统 → 版本信息」沿用该顺序。 |
| 目标平台 | 在 Windows 上选择「Windows · .exe」，在 Mac 上选择「macOS · .dmg」。 |
| 安装包文件名 | 默认由规格和版本组成，例如 `NS-M0801-1.0.2.exe`。可修改扩展名前的部分，扩展名由目标平台自动添加。 |
| 输出目录 | 默认使用当前账号的「下载」目录。点击「选择输出目录」可以改到其他可写目录，例如 `D:\EEG-Builds`。 |

## 3. 开始打包并取件

1. 核对项目路径、Git 分支、版本、规格和输出目录，点击「开始打包」。工具从所选源码的 `release.json` 同步并校验生成的版本信息。
2. 查看进度和「构建日志」。分支构建会记录分支和提交，任务结束时清理临时工作树。等待界面显示「打包完成，安装包已保存到输出目录」。
3. 点击「打开输出目录」，取出本次生成的工作站安装包。例如，选择 `NS-M0801`、`V1.0.2` 和 `D:\EEG-Builds` 时，默认生成 `D:\EEG-Builds\NS-M0801-1.0.2.exe`。

正式交付前，在目标环境完成安装和启动验证，并按 [部署文档](../../docs/deployment.md) 记录版本、源码提交和安装包 SHA-256。Windows 构建未配置签名证书时，生成的安装包未签名。

## 4. 常见问题

| 界面提示或现象 | 处理方法 |
| --- | --- |
| 找不到项目，或提示选择包含发布配置的目录 | 点击「选择项目目录」，选择同时包含 `release.json` 和打包脚本的仓库根目录。 |
| 项目版本已变更 | 重新选择该项目目录，读取当前的版本信息，再核对本次填写的参数。 |
| 所选 Git 分支已更新或删除 | 重新选择分支。分支列表变化时，重新选择项目目录以加载最新列表。 |
| 找不到 Node.js、npm 或 Python 依赖 | 检查构建环境，回到选定的项目根目录执行准备命令。安装 Node.js 或更新 `PATH` 后，重新打开工具。 |
| 输出目录已有同名安装包 | 更换输出目录或修改文件名，然后重新打包。 |
| 提示需在另一平台构建 | 在目标系统的构建机打开工具，并选择对应平台。 |
| 后端锁定依赖同步失败 | 打包优先复用本机环境和 uv 缓存。若仍需下载并出现 GmSSL Python 绑定获取超时，在构建机恢复对 `github.com` 和 `codeload.github.com` 的访问后，按第 1 节准备后端依赖并重试。 |
| 打包失败 | 查看「构建日志」中最先出现的错误。依赖缺失时，补齐所选项目的依赖。下载超时时，确认构建机可访问对应依赖来源，再重试。 |

## 构建工具本身

在项目根目录运行 `npm run build:release-packager`。Windows x64 生成便携 EXE，macOS 生成本地签名的 APP。产物按平台存放在 `tools/release-packager/dist/` 下。需要 Windows 解压版时，运行 `npm run build:release-packager -- --windows-archive`。该参数只构建打包工具本身的 Windows ZIP。可以通过 `EEG_PACKAGER_ELECTRON_DIST` 指定与客户端 Electron 版本一致的 Windows x64 分发 ZIP。

开发时可运行 `npm run open:release-packager` 快速启动工具。测试运行 `node --test tools/release-packager/build-job.test.cjs`。
