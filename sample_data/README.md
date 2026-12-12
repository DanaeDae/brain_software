# PSD 与标准电极地形图演示数据

`mne-sample-32ch-500hz.edf` 是项目内保存的 EDF 样例。取自用户提供的 MNE 公开样本 `sample_audvis_raw.fif`，选择前 32 个 EEG 通道，重采样至 500 Hz，按本项目 `MONTAGE_ELECTRODES` 顺序将名称写入 EDF 每路信号的 `label` 字段。

**这是用于验证界面、PSD 和地形图链路的演示映射，不代表原始 EEG 编号与标准电极的真实解剖对应关系。** 展示使用项目标准点位示意图；原始实测坐标仅保存在来源文件中供追溯，不用于这份标准名称演示图。波形保持各原始通道顺序，没有交换、混合或重新参考。

- 32 通道，500 Hz，EDF 信号单位 µV。
- 有效样本数每通道 138858，有效时长 277.716 秒。
- EDF 最后一秒数据块含 0.284 秒格式填充，文件总时长为 278 秒；演示适配器依据来源文件中的 `samples` 排除填充。
- `mne-sample-32ch-500hz.provenance.json` 保存源文件与 EDF 的 SHA-256、通道映射、有效样本数和原始坐标。重新导入时会验证 EDF 校验值及通道顺序。

| EDF 通道序号 | 原始名称 | EDF label／项目电极名 |
| --- | --- | --- |
| 1 | EEG 001 | CPz |
| 2 | EEG 002 | Cz |
| 3 | EEG 003 | Fz |
| 4 | EEG 004 | AFz |
| 5 | EEG 005 | C3 |
| 6 | EEG 006 | C4 |
| 7 | EEG 007 | CP3 |
| 8 | EEG 008 | CP4 |
| 9 | EEG 009 | FC3 |
| 10 | EEG 010 | FC4 |
| 11 | EEG 011 | Fpz |
| 12 | EEG 012 | FCz |
| 13 | EEG 013 | T7 |
| 14 | EEG 014 | T8 |
| 15 | EEG 015 | Pz |
| 16 | EEG 016 | Oz |
| 17 | EEG 017 | Fp1 |
| 18 | EEG 018 | Fp2 |
| 19 | EEG 019 | F3 |
| 20 | EEG 020 | F4 |
| 21 | EEG 021 | F7 |
| 22 | EEG 022 | F8 |
| 23 | EEG 023 | FT7 |
| 24 | EEG 024 | FT8 |
| 25 | EEG 025 | TP7 |
| 26 | EEG 026 | TP8 |
| 27 | EEG 027 | P3 |
| 28 | EEG 028 | P4 |
| 29 | EEG 029 | O1 |
| 30 | EEG 030 | O2 |
| 31 | EEG 031 | P7 |
| 32 | EEG 032 | P8 |

安装项目依赖后，在仓库根目录运行（目标演示目录不能已有同名记录或正在运行）：

```powershell
& .\backend\.venv\Scripts\python.exe scripts/prepare_psd_sample.py --input sample_data/mne-sample-32ch-500hz.edf --data-dir .runtime/psd-sample-data
$env:EEG_DATA_DIR = Join-Path (Get-Location) '.runtime\psd-sample-data'
npm run dev
```

登录 `http://127.0.0.1:5173`，演示账号 `psd_demo`、密码 `PsdDemo2026`；在「数据管理」点击 `MNE-PSD-EEG32-500HZ` 的「报告」。后续启动仅需设置上述 `EEG_DATA_DIR` 并执行 `npm run dev`，无需重复导入。

从原始 FIF 重新生成时，使用新的输出文件及数据目录，避免覆盖当前样例：

```powershell
& .\backend\.venv\Scripts\python.exe scripts/prepare_psd_sample.py --input '原始文件路径\sample_audvis_raw.fif' --data-dir .runtime/psd-new-sample --project-electrodes --edf-output sample_data/new-sample.edf
```
