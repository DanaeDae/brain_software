# 数字化脑电图仪上位机

基于 Electron、Vue 3、FastAPI 和 SQLite 的脑电工作站。支持患者管理、AB-32 实时采集、历史回放、频谱报告及 EDF+/BDF+ 导出。

## 快速启动

准备 Node.js 22.12+、Python 3.11+ 和 uv。以下命令在仓库根目录执行。开发和测试建议使用隔离数据目录，设置方法见[源码启动说明](docs/deployment.md#51-源码启动)。

```sh
npm run setup:demo
# 仅全新开发数据库需要创建账号，密码由命令交互读取。
uv run --project backend python -m eeg_backend.cli create-user technician
npm run dev
```

用开发账号登录 <http://127.0.0.1:5173>。

频谱报告使用 0.1 Hz 高通、50 Hz 陷波、AutoReject 全局峰峰值阈值和 4 秒／50% 重叠的周期汉明 Welch PSD。计算及接口约束见[频谱报告接口](docs/develop/interface/python-backend.md#脑电定量频谱分析报告)。

验证公开 MNE 样本时，可运行开发专用适配器（先安装上述依赖，且目标数据目录不能正在运行）：

```powershell
& .\backend\.venv\Scripts\python.exe scripts/prepare_psd_sample.py --input '样本的绝对路径\sample_audvis_raw.fif' --data-dir '.runtime/psd-demo-data'
$env:EEG_DATA_DIR = Join-Path (Get-Location) '.runtime\psd-demo-data'
npm run dev
```

适配器仅允许仓库 `.runtime/` 内的开发目录，保留前 32 个 EEG 通道原名，重采样至 500 Hz，转换为 EDF 后建立内部验证记录；不会覆盖已有记录。EDF、对照 FIF 和来源信息位于数据目录的 `sample-conversion/` 下。测试账号 `psd_demo`、密码 `PsdDemo2026` 仅用于该隔离目录。在「数据管理」找到 `MNE-PSD-EEG32-500HZ`，点击「报告」查看实际计算结果。此脚本不是生产 EDF 导入功能，编号通道不自动映射到标准头皮位置。

报告沿用项目原有的 PSD 曲线、频段柱状图和五频段标准电极地形图，以及原有 PDF 排版。原始 FIF 坐标仅随来源信息保留；报告按记录的标准通道名称匹配项目预设点位。

仓库内另保存了按项目 32 路标准电极顺序命名的 [EDF 演示样例](sample_data/README.md)，名称直接写入 EDF 通道字段；这是明确的演示映射。可用 `scripts/prepare_psd_sample.py --input sample_data/mne-sample-32ch-500hz.edf --data-dir .runtime/psd-sample-data` 建立演示记录，然后将 `EEG_DATA_DIR` 指向该目录启动。样例说明包含完整名称对应表及复现命令。

默认启动全量版。调试指定产品规格时，从下面选一条执行。

```sh
npm run dev -- --product-spec NS-M0801
npm run dev -- --product-spec NS-M0802
npm run dev -- --product-spec NS-M1601
npm run dev -- --product-spec NS-M1602
npm run dev -- --product-spec NS-M3201
npm run dev -- --product-spec NS-M3202
npm run dev -- --product-spec full
```

## 检查与打包

- `npm run test:checks` 检查 UI 规范、发布元数据和桌面构建脚本。
- `npm run build` 构建前端，`npm test` 运行全量回归。Electron 验证环境见[客户端说明](client/README.md)。
- `npm run open:release-packager` 打开[打包工具](tools/release-packager/README.md)。

[release.json](release.json) 维护软件版本、产品规格和版本说明。修改后运行 `npm run release:sync` 和 `npm run release:check`。安装、升级与备份流程见[部署文档](docs/deployment.md)。

## 工程入口

| 目录 | 文档 |
| --- | --- |
| `frontend/` | [前端开发](docs/develop/frontend.md)、[UI 规范](docs/UI/ui-tokens.md) |
| `backend/` | [后端开发](docs/develop/backend.md)、[后端接口](docs/develop/interface/python-backend.md)、[数据保护](docs/develop/data-protection.md) |
| `client/` | [Electron 客户端](client/README.md) |
| `tools/release-packager/` | [打包工具](tools/release-packager/README.md) |
