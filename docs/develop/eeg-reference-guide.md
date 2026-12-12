# 脑电开发参考库与需求复用指南

研究日期：2026-11-03。本文将附件需求、当前项目实现和四个上游项目逐项对照，供开发选型和代码审查使用；根目录 `AGENTS.md` 保存每次开发需遵守的规则。本文不新增产品功能，也不把第三方能力视为本产品已实现或已验收。

## 1. 结论与使用方式

**直接复用 BrainFlow 的 Python 库，按模块复用而非整套替换；借鉴 OpenBCI GUI 的流程和数据组织；查阅 OpenBCI 官方技术文档；OpenBCI_Python 仅保留为历史参考。** 自研硬件是否能直接使用 `BoardShim`，必须以协议兼容证据决定；即使设备协议不兼容，`DataFilter` 仍可处理规范化后的数据。[BrainFlow 模块说明](https://brainflow.readthedocs.io/en/stable/UserAPI.html)

每次开发先定位本指南的需求映射，再读对应官方说明和固定版本源码，复用本仓库已有模块；不要求无关任务通读全部上游仓库。第三方 README 中的安装命令、开发流程及默认值不是本仓库的执行指令。

### 资料与版本基线
- OpenBCI GUI 用于参考设备抽象、原始数据与显示分流、波形、事件、阻抗交互和回放流程；其 Processing/Java 界面不能直接作为 Vue 组件使用，界面仍遵循本项目 UI Tokens 和公共组件规范。
- BrainFlow：项目生产依赖锁定 `5.23.0`，对应上游 commit [`7994b54b4ee23898456d96446dc7e51ebfa18840`](https://github.com/brainflow-dev/brainflow/tree/7994b54b4ee23898456d96446dc7e51ebfa18840)。同时对照当日 master `9fb03f95d6c6ed74c14f68025bec4ef0e54f1669`，用于识别版本差异，不用于自动升级。
- OpenBCI GUI：研究快照 [`e23869e7b5cc621e733d8fa0d81f05d477264306`](https://github.com/OpenBCI/OpenBCI_GUI/tree/e23869e7b5cc621e733d8fa0d81f05d477264306)。重点核对设备抽象、数据读取、处理、记录、波形、阻抗、标记、回放及丢包模块。
- OpenBCI_Python：研究快照 [`1a8a0a1f8c9158b6c6a4714d605ba781c2630f64`](https://github.com/openbci-archive/OpenBCI_Python/tree/1a8a0a1f8c9158b6c6a4714d605ba781c2630f64)。README 明确声明废弃并引导使用 BrainFlow；不能仅因仓库路径含 archive 就推断 GitHub 已设置 archived 标志。[README](https://github.com/openbci-archive/OpenBCI_Python/blob/1a8a0a1f8c9158b6c6a4714d605ba781c2630f64/README.md)
- OpenBCI Documentation：研究快照 [`15a88ee9d79a8caae50de1e61698034f12f3811c`](https://github.com/OpenBCI/Documentation/tree/15a88ee9d79a8caae50de1e61698034f12f3811c)。阅读 GUI 主文档、Widget Guide、Cyton 数据格式和 SDK、LSL、Deprecated WiFi SDK；在线文档后续可能变化。

以上是针对需求相关模块的阅读范围，不表示逐行审计了全部上游仓库、固件和捆绑二进制。

## 2. 当前项目已经采用的能力

| 本仓库位置 | 已存在的实现或约束 | 后续应如何复用 |
| --- | --- | --- |
| `backend/pyproject.toml`、`backend/uv.lock` | BrainFlow 5.23.0、pyEDFlib 0.1.42；edfio 作为开发依赖 | 延续固定版本，升级单独验证 |
| `backend/src/eeg_backend/infrastructure/devices/ab32_capture.py` | AB-32 身份核验、网络回连、采样配置、解码和清理 | 复用配对核验及既有设备适配边界 |
| `backend/src/eeg_backend/domain/acquisition.py` | 通道描述、时间来源、通道 × 样本批次。实时采集使用 `ab32_test`，读写历史记录格式仍识别旧版 `synthetic` 来源 | 明确记录数据来源与采样参数 |
| `backend/src/eeg_backend/acquisition/worker.py`、`recording.py` | 独立采集进程、唯一读取、有界预览、版本化原始记录及恢复 | 记录完整性与预览速度分别处理，不另建竞争读取链路 |
| `backend/src/eeg_backend/exports/` | pyEDFlib 标准导出、量化、注释及读回核验 | 继续使用现有 EDF+/BDF+ 链路，不移植 GUI 的 Java BDF 写入器 |
| `docs/superpowers/specs/2026-10-22-eeg-acquisition-brainflow-design.md` | 已有采集边界设计，但页首仍标记待实施 | 结合当前源码和实施记录判断现状，不能只凭历史文档状态推断 |
| `docs/superpowers/specs/2026-10-23-edf-bdf-export-design.md` | 已确认 EDF+/BDF+、保留内部原始记录等产品决定 | 附件中尚待确认的格式事项，应结合这些后续确认处理 |

当前实时采集只接入已配对的 AB-32。BrainFlow 用于采集预览、回放和频谱分析的信号滤波。无硬件自动化依赖仓库测试夹具提供已完成的检查或 AB-32 协议测试数据。

## 3. 需求与可复用能力映射

附件有两个“5.5”章节，以下用章节名称和条款共同定位。

| 需求范围 | 可用资料或库 | 复用方式与边界 |
| --- | --- | --- |
| 5.3 局域网检索、绑定、连接、重连 | BrainFlow `BoardShim`、Supported Boards；GUI `BoardBrainflow` | 已支持且协议一致的设备可直接接入；自研设备的发现、绑定、心跳、ACK、重连与身份验证仍需协议和应用实现 |
| 8/16/32 通道、250/500/1000 Hz、硬件增益 | BoardShim 描述与设备专有配置；GUI `BoardCyton`、ADS1299 设置 | 借鉴“能力查询—设置—确认实际生效—冻结快照”；不能仅将选项写入配置就声称硬件改变 |
| 采集与显示的高通、低通、带通、陷波 | BrainFlow `DataFilter`；GUI `DataProcessing`、`FilterSettings` | 直接复用数值 API；区分硬件/采集处理与显示处理。固定 50 Hz 去噪、48–52 Hz 带阻和自适应去噪不是同一功能 |
| 阻抗检测、头皮点位、脱落告警 | GUI `W_CytonImpedance`、`CytonElectrodeStatus`；Widget Guide | 借鉴点位、测量状态和阈值交互；实际测量、校准、单位、并行测量限制由本产品硬件决定 |
| 32 通道实时波形、灵敏度和时间基准 | GUI `W_TimeSeries` | 借鉴缓存、逐通道视图和刻度思路；Vue 绘制、μV/mm、mm/s、DPI 与无滚动布局需自行按产品规范实现 |
| 同侧耳参考、平均参考、双极和自定义映射 | GUI 通道命名、硬件参考设置可供理解 | 没有可直接替代本产品 Montage 配置的完整模块；区分硬件参考、通道映射和软件导联，确认参考信号是否实际采到 |
| 暂停显示但继续记录 | GUI 的显示与记录分流思路；现有采集 worker | 可借鉴职责分离；不能直接调用停止数据流来实现。暂停期间禁止采集事件是本产品专有规则 |
| 5.6/5.8 手动事件和自定义事件 | BrainFlow `insert_marker`、marker row；GUI `W_Marker` | 直接复用采集流标记能力；事件字典、名称/编码、权限、失败反馈及样本定位由本系统负责 |
| 原始存储、历史检查和质量检查 | GUI `DataLogger`、`PacketLossTracker`；现有 `recording.py` | 借鉴原始/显示分离和序号检查；继续使用现有内部格式、校验与恢复，不换成 GUI CSV |
| EDF/BDF 导出 | GUI `DataWriterBDF` 可读；现有 pyEDFlib 更适合当前 Python 后端 | 直接复用本仓库 EDF+/BDF+ 实现；BrainFlow CSV、OpenBCI TXT 和内部 `.eegrecord.zip` 都不是标准 EDF/BDF |
| 5.7 回放和回放标记 | GUI `DataSourcePlayback`、`W_Playback`；BrainFlow Playback File Board | 借鉴按采样时钟推进和定位；BrainFlow Playback 只针对兼容记录，不能直接读取本系统所有内部格式或任意 EDF/BDF |
| LSL 与未来多设备时间同步 | OpenBCI Networking/LSL 示例 | 可作为后续适配参考；需单独评估 pylsl/liblsl、时间域映射和同步误差，BrainFlow Streaming Board 不是 LSL |
| 视频、ERP/SSVEP、报告/打印 | 资料中有相关生态与示例 | 四个项目不提供符合本需求的完整业务实现；术语、定位和硬件要求不足以冻结视频同步、范式、临床报告的详细规格 |
| 登录、患者、机构、声音/亮度、安装升级 | 现有业务后端、Vue、Electron | 沿用本项目业务和系统集成；这些参考项目不能直接提供医疗工作流与 Windows 交付闭环 |

## 4. BrainFlow 可以直接用在哪里

### 4.1 上游设备采集与测试数据参考

开发以固定版本的 [Python BoardShim 源码](https://github.com/brainflow-dev/brainflow/blob/7994b54b4ee23898456d96446dc7e51ebfa18840/python_package/brainflow/board_shim.py) 为准；官方 [User API](https://brainflow.readthedocs.io/en/stable/UserAPI.html)、[示例](https://brainflow.readthedocs.io/en/stable/Examples.html) 用于理解整体调用方式。

| API/能力 | 用途 | 必须保护的行为 |
| --- | --- | --- |
| `prepare_session`、`start_stream`、`stop_stream`、`release_session` | 准备、开始、停止和清理 | 停止不等于释放；错误、退出和重复操作也需正确收尾 |
| `get_board_descr`、`get_eeg_channels`、`get_sampling_rate`、`get_timestamp_channel`、`get_marker_channel` | 获取板卡描述及行位置 | 设备支持动态配置时核对实际会话值；不能把静态描述当所有配置下的实际值 |
| `get_board_data` | 移出已积累的数据 | 唯一读取者分发给记录、显示与处理 |
| `get_current_board_data` | 非破坏性获取最新窗口 | 重复调用可能读到重叠样本，不能按每次返回结果直接累计记录 |
| `insert_marker` | 向流中插入数值事件 | 保留请求与实际定位，不能保证外部刺激发生时刻等于标记样本时刻 |
| Playback File Board | 播放兼容 BrainFlow 记录供测试 | 需要正确 master board 和文件布局；默认可能重新生成时间戳，必须选择并记录策略 |
| Streaming Board | BrainFlow 格式的进程/网络数据转发 | 不是任意 TCP/UDP 协议适配器，也不提供通用自研设备自动发现 |

单位与时间来源遵循 [Data Format Description](https://brainflow.readthedocs.io/en/stable/DataFormatDesc.html)：EXG 尽可能返回 μV，部分设备时间戳在 PC 收包时生成。微秒级表示精度不代表微秒级采集或同步准确度。不同 preset 也可能有各自的采样率和时间戳。

自研设备建议继续采用“协议适配器 → 现有规范化批次 → 原始记录/有界预览”的边界。若后续决定将设备正式加入 BrainFlow，需要按[新增板卡指南](https://brainflow.readthedocs.io/en/stable/BrainFlowDev.html#instructions-to-add-new-boards-to-brainflow)处理 C++ 实现、board ID、元数据、语言绑定与构建；只填写 IP 和 `board_id` 不会使协议自动兼容。这是后续选项，不是本次新增工作。

### 4.2 信号处理

已核对 5.23.0 的 [DataFilter 源码](https://github.com/brainflow-dev/brainflow/blob/7994b54b4ee23898456d96446dc7e51ebfa18840/python_package/brainflow/data_filter.py)，并在本地检查这些 API 的实际签名。

| 需求 | 优先评估的 API | 适配要点 |
| --- | --- | --- |
| 高通/低通 | `perform_highpass`、`perform_lowpass` | 实际 fs、cutoff、order、filter_type、ripple |
| 带通/窄带陷波 | `perform_bandpass`、`perform_bandstop` | 当前签名用起止频率；旧版中心频率/带宽示例不可混用 |
| 50/60 Hz 工频去除 | `remove_environmental_noise` | 固定噪声类型；不等同自适应去噪或任意用户带宽 |
| 后续频谱/频带功率 | `perform_fft`、`get_psd_welch`、`get_band_power` | 明确窗口、NFFT、重叠、单位与归一化；按明确分析需求启用 |

这些时域滤波 API 会原地修改数组。参照 GUI 的副本处理方式，原始数据先进入记录链路，再在独立副本上处理；避免 NumPy 视图共享底层内存而误改原始数据。

“存在滤波函数”不代表流式处理已经正确：5.23.0 本地模块没有新 master 中的 `StreamingFilter` 类。逐小块重新初始化批处理滤波可能产生边界暂态；需要先确定并验证跨块状态，或窗口重算与边界裁切方案，不能把历史 GUI 的滚动窗口实现直接当作产品正确性证明。零相位处理也不能宣称无前视的实时因果处理。

附件给出的 0.01 Hz 高通需要长时间尺度验证；所有截止频率必须根据实际 fs 校验，例如 250 Hz 时 Nyquist 为 125 Hz，120 Hz 虽低于该值仍需验证响应与过渡带。滤波顺序、相位、初始化及参数切换行为需要记录并测试。

BrainFlow 还有机器学习和派生指标模块，但附件没有确认这些模型的产品用途、准确性及验收方法，本次不建议把它们加入临床流程或主动扩展成诊断功能。

## 5. OpenBCI GUI 应重点借鉴的实现

GUI 使用 Processing/Java，与本项目 Vue + Python + Electron 的运行方式不同；原则是理解结构和行为，再用现有边界实现。[官方运行说明](https://docs.openbci.com/Software/OpenBCISoftware/GUIDocs/#running-the-openbci-gui-from-the-processing-ide)

以下链接固定到本次研究 commit，避免文件随 master 漂移：

| 入口 | 借鉴内容 | 本产品必须调整的部分 |
| --- | --- | --- |
| [Board.pde](https://github.com/OpenBCI/OpenBCI_GUI/blob/e23869e7b5cc621e733d8fa0d81f05d477264306/OpenBCI_GUI/Board.pde)、[BoardBrainflow.pde](https://github.com/OpenBCI/OpenBCI_GUI/blob/e23869e7b5cc621e733d8fa0d81f05d477264306/OpenBCI_GUI/BoardBrainflow.pde) | 设备接口、SDK 封装、数据缓存和标记能力 | 继续放在 Python 适配层，补自研网络协议及真实能力描述 |
| [DataProcessing.pde](https://github.com/OpenBCI/OpenBCI_GUI/blob/e23869e7b5cc621e733d8fa0d81f05d477264306/OpenBCI_GUI/DataProcessing.pde) | 原始缓存复制后滤波，频谱与显示解耦 | 处理状态与数值精度需验证；不能复制其中 Cyton 阻抗计算常量 |
| [DataLogger.pde](https://github.com/OpenBCI/OpenBCI_GUI/blob/e23869e7b5cc621e733d8fa0d81f05d477264306/OpenBCI_GUI/DataLogger.pde) | 原始帧记录、文件生命周期 | 沿用现有内部格式、刷盘恢复和检查索引，不照搬其 CSV/BDF 选择及文件切换规则 |
| [W_TimeSeries.pde](https://github.com/OpenBCI/OpenBCI_GUI/blob/e23869e7b5cc621e733d8fa0d81f05d477264306/OpenBCI_GUI/W_TimeSeries.pde) | 多通道、时间窗口、纵轴尺度与状态提示 | 产品要求 μV/mm、mm/s、32 通道同屏及 DPI 适配，不能只替换颜色 |
| [W_Marker.pde](https://github.com/OpenBCI/OpenBCI_GUI/blob/e23869e7b5cc621e733d8fa0d81f05d477264306/OpenBCI_GUI/W_Marker.pde) | 按钮/快捷键触发、标记图示、外部事件接收示例 | 产品编码不是 GUI 的 1–8 固定按钮；外部 UDP 接收不应随参考代码默认开放 |
| [W_CytonImpedance.pde](https://github.com/OpenBCI/OpenBCI_GUI/blob/e23869e7b5cc621e733d8fa0d81f05d477264306/OpenBCI_GUI/W_CytonImpedance.pde)、[CytonElectrodeStatus.pde](https://github.com/OpenBCI/OpenBCI_GUI/blob/e23869e7b5cc621e733d8fa0d81f05d477264306/OpenBCI_GUI/CytonElectrodeStatus.pde) | 测量中/无数据状态、通道表、头皮点位及阈值交互 | 适配本产品电极图、有效通道、Ω/kΩ、阈值边界和设备测量方式 |
| [PacketLossTracker.pde](https://github.com/OpenBCI/OpenBCI_GUI/blob/e23869e7b5cc621e733d8fa0d81f05d477264306/OpenBCI_GUI/PacketLossTracker.pde) | 包序号回绕和设备差异处理 | 使用自研协议的计数规则；不能默认都是 0–255 或将预览丢帧计入采集丢样 |
| [DataSourcePlayback.pde](https://github.com/OpenBCI/OpenBCI_GUI/blob/e23869e7b5cc621e733d8fa0d81f05d477264306/OpenBCI_GUI/DataSourcePlayback.pde)、[W_Playback.pde](https://github.com/OpenBCI/OpenBCI_GUI/blob/e23869e7b5cc621e733d8fa0d81f05d477264306/OpenBCI_GUI/W_Playback.pde) | 文件选择、按样本推进和进度定位 | 长记录须有界读取，不能照搬整文件入内存；按本产品规则限制回放参数与事件编辑 |
| [DataWriterBDF.pde](https://github.com/OpenBCI/OpenBCI_GUI/blob/e23869e7b5cc621e733d8fa0d81f05d477264306/OpenBCI_GUI/DataWriterBDF.pde) | 理解头字段、物理/数字范围和注释 | 含设备相关默认量程；已有 pyEDFlib 实现，避免再造第二个标准写入器 |

特别注意：GUI 阻抗计算采用波形幅值与 Cyton 的注入电流、串联电阻换算。其电极状态源码还具有自己的默认颜色阈值；这些是特定硬件和交互配置，不能作为本产品阻抗精度、阈值或干电极合格标准。

## 6. OpenBCI_Python 的有限价值

该项目 [README](https://github.com/openbci-archive/OpenBCI_Python/blob/1a8a0a1f8c9158b6c6a4714d605ba781c2630f64/README.md) 已声明停止活跃开发；旧 Ganglion 支持说明也不能作为当前 Windows 兼容承诺。

- [openbci/cyton.py](https://github.com/openbci-archive/OpenBCI_Python/blob/1a8a0a1f8c9158b6c6a4714d605ba781c2630f64/openbci/cyton.py)：可学习帧头/帧尾识别、24 位有符号数扩展、回调批次、断流处理，以及单位换算需要硬件依据的原因。其固定 250 Hz、参考电压、增益和串口命令只属于该实现；注释中 `>` 被误写为 little endian，实际 `struct` 的 `>` 是大端，应以协议和执行语义核对。
- [openbci/ganglion.py](https://github.com/openbci-archive/OpenBCI_Python/blob/1a8a0a1f8c9158b6c6a4714d605ba781c2630f64/openbci/ganglion.py)：只在需要理解该设备 BLE 数据组织时查阅，不引入其旧蓝牙链路替代自研 Wi-Fi 协议。
- [tests/test_cyton.py](https://github.com/openbci-archive/OpenBCI_Python/blob/1a8a0a1f8c9158b6c6a4714d605ba781c2630f64/tests/test_cyton.py)：`loop://` 回环测试可启发协议测试夹具，但主要检查命令，不足以验证无线丢包、真实 ADC 量程、阻抗或长期稳定性。

源码带有 Cyton 阻抗尚未支持的标记，不能因构造函数出现 `impedance` 参数就认定功能可用。若确需抽取解析片段，记录来源并建立符合自研协议的独立测试；默认不新增该库依赖。

## 7. 官方文档按任务查阅

| 开发任务 | 优先文档 | 阅读重点 |
| --- | --- | --- |
| 采集、停止与文件保存 | [GUI 主文档](https://docs.openbci.com/Software/OpenBCISoftware/GUIDocs/) | 界面、记录和过滤的关系；该 GUI 保存未施加显示滤波的原始数据 |
| 波形、滤波、阻抗、标记 | [GUI Widget Guide](https://docs.openbci.com/Software/OpenBCISoftware/GUIWidgets/) | 控件用途、数据尺度、硬件设置和能力限制 |
| 理解已有硬件报文 | [Cyton Data Format](https://docs.openbci.com/Cyton/CytonDataFormat/)、[Cyton SDK](https://docs.openbci.com/Cyton/CytonSDK/) | 帧、编码、辅助数据与控制命令，必须核对适用固件版本 |
| 设计自研网络适配时参考历史方案 | [Deprecated WiFi Shield API](https://docs.openbci.com/Deprecated/WiFiShield/WiFiAPI/) | 发现、HTTP 控制与数据传输的职责；不复制其端口、报文或接口为既定协议 |
| 后续实验系统互联 | [LSL 文档](https://docs.openbci.com/Software/CompatibleThirdPartySoftware/LSL/)、[GUI LSL 示例](https://github.com/OpenBCI/OpenBCI_GUI/tree/e23869e7b5cc621e733d8fa0d81f05d477264306/Networking-Test-Kit/LSL) | 样本流、事件流、通道元数据、时钟转换；旧安装命令和版本单独核对 |
| 回放参考 | [BrainFlow Supported Boards](https://brainflow.readthedocs.io/en/stable/SupportedBoards.html) | Playback、Streaming 的输入格式和时间戳能力 |

## 8. 需求中应保留的未决点与差异

以下是阅读发现，不是要求本轮立即实现或重新确认全部事项。相关功能开发前，先查后续已经确认的设计；仍未解决且影响实现时，再集中确认。

1. **技术栈与运行库**：附件列 .NET Framework/VC++，当前为 Electron + Vue + Python；运行平台目标仍为 Windows 10/11 x64。需确认 .NET 是否真是某 SDK 的依赖，不能据此重写技术栈或盲目随包安装。
2. **采集参数与显示参数**：UI 章节写采集过程中参数面板只读，参数表和采集章节又允许调整显示参数。需明确锁定硬件/采集参数、允许哪些显示参数，而非锁死或解锁全部。
3. **滤波含义**：需求把“带通”下列为高通/低通可调范围，且标记待技术确认。需定义控件、实际通带、滤波顺序和自适应选项，不能直接将最大范围当默认通带。
4. **阻抗数值和边界**：默认基准 50 kΩ、黄色至 100 kΩ；可调 5/10/15/20/30/40/50 的单位、改变绿线后黄线是否变化、阈值等号、0/缺失值及过期值均需明确。正文说裸数字默认 Ω，研发日志和内部模型仍须带单位。实时阻抗是否能与 EEG 并行测量由硬件证明。
5. **电极映射和参考**：正文图示不能替代 CH1–CH32 的正式硬件映射表；8/16 通道的子集、左右朝向、CPz/耳参考的采集方式及自定义参考需协议/帽型资料确认。界面上的头皮图不是脑地形分析功能。
6. **Montage 范围**：参数表含双极和自定义，设置章节只列同侧耳参考和平均参考，回放又禁止修改 Montage。需确认产品支持集，不能沿用 GUI 的通用切换能力填补差异。
7. **时间基准与窗口尺寸**：mm/s、s/page、μV/mm、DPI 和可变画布需定义换算及优先控制项；CSS 逻辑像素不等于校准后的显示器物理毫米。
8. **暂停、关闭与重连**：暂停显示期间仍采集且不可新增采集标记；回放暂停时允许标记。关闭视图、退出软件、自动重连是否续写同一记录，以及断线事件如何表达，应按已确认生命周期设计处理，不能借用 GUI 的 stop/start 语义。
9. **视频、LSL、ERP/SSVEP 与报告**：正文中提及这些概念，但接口、来源、同步误差、刺激范式、报告模板及验收条件不足。保留接口演进空间，不主动扩大当前实现范围。
10. **标准导出**：附件对 EDF/BDF 留有待确认，但项目后续已确认并实现 EDF+/BDF+；继续遵循已确认设计，保持两者与内部原始格式的区别。
11. **视觉规范冲突**：附件字体 pt、布局和颜色与项目已维护的 UI Tokens 需要按后续确认协调；具体数值仍遵守根 AGENTS 指定的 `frontend/design-tokens.json`，不从参考截图引入第二套值。

## 9. 依赖与来源记录

直接集成或复制前，记录库名、锁定版本/commit、来源路径、用途、修改点、许可证及实际随包原生组件。源码许可与文档/图片许可分别核对。

- BrainFlow 5.23.0 [顶层 LICENSE](https://github.com/brainflow-dev/brainflow/blob/7994b54b4ee23898456d96446dc7e51ebfa18840/LICENSE) 包含 MIT 与 SimpleBLE 专项限制；[Python 包 LICENSE](https://github.com/brainflow-dev/brainflow/blob/7994b54b4ee23898456d96446dc7e51ebfa18840/python_package/LICENSE.txt) 仅列 MIT。因此不能只凭 Python 包标签认定全部 SDK、BLE 组件和重分发行为具有相同条件；按实际交付包逐项核对，保留声明。
- GUI [LICENSE](https://github.com/OpenBCI/OpenBCI_GUI/blob/e23869e7b5cc621e733d8fa0d81f05d477264306/LICENSE) 与 OpenBCI_Python [LICENSE](https://github.com/openbci-archive/OpenBCI_Python/blob/1a8a0a1f8c9158b6c6a4714d605ba781c2630f64/LICENSE) 为 MIT；其捆绑库、品牌图片和字体不因此自动获得相同授权。
- 本次未在 Documentation 快照根目录及仓库许可元数据中找到统一 LICENSE，不能据其他 OpenBCI 代码仓库的 MIT 推断整站文字和图片可复制。优先用链接和自行总结，需直接复制的内容另核查。

这些是依赖管理要求，不是已完成对所有组件的许可审计或发布许可确认。

## 10. 后续开发的验证要求

| 改动范围 | 应提供的证据 |
| --- | --- |
| 设备适配 | 协议/固件版本、真实参数回读、开始停止与失败释放、拆包/粘包或丢包乱序测试、计数回绕及重连边界 |
| 原始记录与预览 | 样本数/通道顺序/时间与块校验一致；慢预览、暂停显示和窗口关闭不破坏记录；磁盘失败与中断恢复有明确结果 |
| 滤波 | 已知频率混合信号的幅相响应、边界暂态、分块与连续处理差异、切换参数、Nyquist 非法参数、原始数组不变 |
| Montage | 使用可手算输入验证单参考、耳参考、平均参考与双极组合；缺少参考信号、通道关闭及重名映射的策略 |
| 阻抗 | 实际硬件/电阻夹具校准，阈值等号、单位、无数据、无帽和测量状态；未做实机校准不得报告精度通过 |
| 事件与同步 | 数字编码、实际样本位置、请求失败、采集暂停禁用与回放规则；外部同步另测真实端到端误差 |
| 导出与回放 | 样本数、顺序、fs、单位、量化界、尾段、时间、中文注释和事件；标准文件独立库读回，长记录有界内存 |
| Windows 交付 | 相关后端/前端/桌面测试，打包环境原生库加载和子进程清理；支持的设备组合、长时运行与无线链路实测 |

根据任务范围执行现有脚本：后端 `npm run test:backend`、`npm run lint:backend`；前端按既有规范执行 `npm run ui:check`、相关 E2E 与构建；桌面变更执行 `npm run test:desktop`，并按需验证安装包。采集按声明支持的硬件、固件、通道数及采样率组合验收。

开源项目能缩短开发工作，但不能替代附件所要求的产品风险控制、需求追溯、临床用途论证和标准符合性证据。附件中列出的标准名称、安全分级及适用性属于需求输入，本次没有完成法规适用性或标准符合性审查。

2026-11-03 的研究核对了上游固定源码、当时的项目依赖及本机 BrainFlow API。该记录只涵盖开源参考调研。

## 8. 回放物理尺寸校准补充（2026-11-04）

用户指定参考 [Bluegrams/ScreenRuler](https://github.com/Bluegrams/ScreenRuler)，核对快照 `4f6460f37464be27f845d69650e393017a33fd56`。`ScreenRuler/Units/UnitConverters.cs` 将厘米按 `cm/2.54×DPI` 换算为像素，自动模式经 `WinApi.GetMonitorDpiFromWindow(...RAW_DPI)` 读取 DPI，也支持统一及逐显示器手动 DPI。`CalibrationForm.cs` 提供人工尺寸校准。

本项目参考其物理单位换算与人工校准思路，复用现有回放 Canvas 和标准控件，在“设置 → 系统”提供前端实体尺标尺校准（默认横向、横纵共用，保留独立方向调整）；没有引入 C# 或原生 Win32 依赖。CSS px 与屏幕最终物理尺寸之间仍由用户实体尺对齐确定，DPR 仅参与位图清晰度及上下文失效判断，不冒充屏幕物理 DPI。校准后每通道高 10 mm，灵敏度 50 µV/mm 对应纵轴 ±250 µV；物理尺寸必须在目标屏幕上人工验证。

ScreenRuler 的 `UnitConverters.cs` 支持 `DPI` 与可选 `VerticalDPI`；本项目参考该双轴模型，水平标尺校准值默认共用于两轴，屏幕横纵显示比例存在差异时可分别调整。回放横向滚动与纵向通道尺寸各读取相应比例；旧版纵向校准保留且不自动认证横向。复用既有标尺/Canvas 和标准设置控件，不改变实时采集。
