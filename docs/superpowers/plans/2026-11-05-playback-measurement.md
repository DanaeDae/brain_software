# 脑电回放框选测量 实施计划

> **执行要求：** 使用 superpowers:subagent-driven-development 或 superpowers:executing-plans 逐项实施，使用复选框记录进度。

**目标：** 在脑电回放中增加可切换的尺子框选工具，计算覆盖通道的最大峰峰值、所属通道与框选时长。

**架构：** 复用现有回放采样块、`playbackScale`、`playbackLayout` 与 Canvas，新增一个纯计算模块；在回放弹窗内使用可视覆盖层处理矩形、指针及结果。全部收敛于前端，不修改实时采集或后端接口。

**技术栈：** Vue 3、TypeScript、Element Plus、现有 AppIcon、Playwright Chromium。

**设计依据：** `docs/superpowers/specs/2026-11-05-playback-measurement-design.md`（用户已确认）。

## 全局约束

- 结果文案：`最大幅值(Fp2)：86 µV`、`时长：336 ms`；幅值最多一位小数且去掉尾零，时长整数 ms。
- 激活颜色引用 `--eeg-color-primary`（当前 `#0071E3`）；沿用已有 Token，不新增公共组件或 Token，不改 UI 规范。
- 通道绘图区与矩形有面积重叠即选中；幅值按选定时间段完整样本计算，不受矩形高度裁切。
- 开启自动暂停；框外清除保持模式；再次点击尺子、Esc 或开始播放退出模式。
- 只测已经播放且有效的数据；采样边界对齐最近整数，区间左闭右开 `[start, end)`；小于两个样本无结果。
- 单次保留一个矩形；按未舍入幅值比较，相同峰峰值取原始顺序靠前的通道。
- 当前分支 `codex/record-playback` 存在大量已有改动及未跟踪文件。执行前保存任务目标文件基线并记录状态，复用当前依赖完整的 checkout，不回滚、迁移或提交无关改动。不修改版本，不进行推送。

## 审查重点

- 小数播放位置和恰好跨块的框选：不能把未来样本或重叠块重复计入；由 任务 1 的跨块/未来测试锁定。
- 滚动后的半行通道：按原始通道身份与可见绘图区命中，不能重新编号；由 任务 2 的 32 通道测试锁定。
- 手指/鼠标拖出绘图区或失去指针：边界裁切、正确释放捕获，不留下残框；由 任务 2 的拖出/取消测试锁定。
- 外部点击与弹层事件：清除选框不能吞掉播放、参数输入、下拉及关闭操作；由 任务 2 的框外操作测试锁定。
- 窄屏和边缘长名称：结果保持可读并位于绘图区内；由 任务 2 的窄屏/长名称测试锁定。

---

### 任务 1: 坐标映射与峰峰值计算

**文件：**
- 新建： `frontend/src/waveform/measurement.ts`
- 新建： `frontend/tests/playback-measurement.spec.ts`
- 阅读复用： `frontend/src/waveform/playback.ts`、`frontend/src/api/playback.ts`

**接口：**
- 依赖： `PlaybackDisplay`（含 viewport、layout、position、visibleChannels、chunks）、`PlaybackSamples`、`playbackScale(width, seconds)`、`PLAYBACK_LABEL_WIDTH`、`PLAYBACK_RIGHT_PADDING`、`PLAYBACK_FOOTER_HEIGHT`。
- 提供： `MeasurementPoint = { x: number; y: number }`，坐标以可视 Canvas 左上角为原点，单位 CSS px。
- 提供： `MeasurementSelection = { left: number; top: number; width: number; height: number; startSample: number; endSample: number; channels: number[] }`，channels 为原始零基索引。
- 提供： `MeasurementResult = { channel: number; name: string; amplitude: number; durationMs: number }`。
- 提供： `selectMeasurement(display: PlaybackDisplay, rate: number, anchor: MeasurementPoint, cursor: MeasurementPoint): MeasurementSelection | null`。
- 提供： `measureSelection(selection: MeasurementSelection, chunks: PlaybackSamples[], names: string[], rate: number): MeasurementResult | null`。
- 提供： `formatMeasurement(result: MeasurementResult): { amplitude: string; duration: string }`，返回两条完整显示文案。

- [x] **步骤 1: 编写计算失败测试。** 在浏览器 `page.evaluate` 中动态导入 `/src/waveform/measurement.ts`，沿用现有 Vite 测试方式。固定 250 Hz、84 样本宽区间，Fp1 取值 −25/+35、Fp2 −34/+52、F3 −18/+20，断言结果为 `{ channel: 1, name: 'Fp2', amplitude: 86, durationMs: 336 }`，格式化文案严格等于 `最大幅值(Fp2)：86 µV`、`时长：336 ms`。
- [x] **步骤 2: 增加边界断言。** 正反向拖动同结果；只覆盖一部分通道行也入选；仅接触行边界不算面积重叠；排除名称区/时间轴/留白；零面积和不足两样本返回 null；0 秒前区间裁切到零。跨两个相邻块及存在重复块得到同一峰峰值，缺失/NaN/Infinity 返回 null；在 `floor(position)` 之后放置巨大峰值不得改变结果；相同幅值按原始索引取首个。改变灵敏度/校准不改变同一选择的电压结果。
- [x] **步骤 3: 运行 RED。** `EEG_BROWSER_EXECUTABLE='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' npm run test:e2e --workspace frontend -- playback-measurement.spec.ts -g '计算'`，确认失败原因是缺少测量模块，而非登录、浏览器或服务器故障。
- [x] **步骤 4: 实现上述接口。** 复用现有坐标常量，区间上限限制到已经播放的样本边界；通道命中加入 `viewport.top` 的滚动偏移并裁切到当前可见绘图区。按绝对索引去重，检查每个通道区间数据完整、有限；不将缺失值填零。排序选择的通道索引后比较峰峰值。保持模块无 Vue、DOM 或新依赖。
- [x] **步骤 5: 运行 GREEN。** 重跑 Step 3，所有计算测试通过；确认实现未修改已有绘制逻辑或保存的样本。

### 任务 2: 尺子入口、测量覆盖层与生命周期

**文件：**
- 修改： `frontend/src/components/AppIcon.vue`
- 修改： `frontend/src/components/patients/RecordPlaybackDialog.vue`
- 扩展： `frontend/tests/playback-measurement.spec.ts`
- 回归： `frontend/tests/playback.spec.ts`、`frontend/tests/screen-calibration.spec.ts`、`frontend/tests/data-management.spec.ts`

**接口：**
- 依赖： 任务 1 全部导出接口、已有 `display` / `history` / `metadata` / `playing` / `pendingAdvance` / `scroller`。
- 提供： AppIcon 的 `ruler` 名称；弹窗中的“框选测量”图标按钮，`aria-pressed` 表示开关；可访问的“测量结果”状态区；私有矩形覆盖层，不改变 EegWaveform 的实时采集分支。

- [x] **步骤 1: 编写交互失败测试。** 复用既有登录与 route.fulfill 模式，在独立文件中准备含 Fp1/Fp2/F3 的已知 250 Hz 波形。开启播放后点尺子，断言暂停、`aria-pressed=true` 和主色图标；定位到有完整数据的画面后拖出已知 84 样本宽度，严格断言两条结果文案。缺少图标入口时测试应失败。
- [x] **步骤 2: 增加状态/边界测试。** 正反向拖动及新框替换旧框；点击框外清除但仍可重画；第二次点击尺子及 Esc 退出；关闭后拖动无框；点击播放退出且继续播放。输入灵敏度、切换时间窗、通道应用、进度定位、滚动、resize/校准变更清除旧结果而保留模式；仅改变扫描速度保留结果。验证外部点击不阻碍原控件操作及弹窗关闭。
- [x] **步骤 3: 增加几何与不可用测试。** 8/16 通道布局、32 通道滚动及隐藏通道后仍显示正确原始通道；半行重叠即可入选。拖出边界夹紧、不自动滚屏；pointercancel 清理并释放捕获。加载/错误/无通道/未播放/缺数据不显示有效结果。窄屏与长通道名结果不越界。对边缘结果框用 boundingBox 断言位于绘图区内。
- [x] **步骤 4: 运行 RED。** `EEG_BROWSER_EXECUTABLE='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' npm run test:e2e --workspace frontend -- playback-measurement.spec.ts -g '交互|几何'`，确认失败来自待实现行为。
- [x] **步骤 5: 实现图标入口。** 在 AppIcon 现有路径表/联合类型中统一补充 ruler SVG，复用现有线宽和 currentColor；患者信息容器内按钮使用 margin-inline-start:auto 右对齐，沿用 ElButton 与已有 Token。开关提供 aria-label、aria-pressed 及可见焦点，不能只依赖颜色表达状态。
- [x] **步骤 6: 实现覆盖层与状态。** 保持现有 sticky Canvas，覆盖层绑定同一可视 viewport，不随内容总高分配巨型画布。私有 refs 保存启用状态、指针 ID、起点和当前 selection；以 primary pointer capture 处理 down/move/up/cancel，坐标使用容器 boundingClientRect，松开确认结果。非测量模式不拦截指针；测量文字靠近框左上，按真实文字尺寸在可视绘图区内调整位置，长名称换行。使用 任务 1 格式化函数显示结果，辅助技术在确认选择后获得更新。
- [x] **步骤 7: 接入清理逻辑。** 开启设 playing=false 并清 pendingAdvance；播放/Esc/关闭退出模式。watch 实际 position、viewport 的滚动/尺寸、已应用通道/seconds/sensitivity 和校准上下文，变化时清 selection 并取消当前拖动；不 watch 草稿或仅扫描速度。对弹窗范围内框外 pointerdown 做清理但不 preventDefault；区分拖动松开、框内点击和工具切换。卸载时移除监听及释放捕获。
- [x] **步骤 8: 运行 GREEN 和回归。** 执行 `EEG_BROWSER_EXECUTABLE='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' npm run test:e2e --workspace frontend -- playback-measurement.spec.ts playback.spec.ts screen-calibration.spec.ts data-management.spec.ts`；全部通过。仅当此次 AppIcon 改动影响既有图标时，补充对应组件工作台检查，避免扩大全局样式。
- [x] **步骤 9: 规范、构建和实图验收。** 执行 `npm run ui:check`、`npm run build`、`git diff --check`。截图覆盖工具关闭/开启、有结果、32 通道滚动后、窄屏；实际查看并修正，保存到稳定绝对路径。核对变更仅属于本任务，更新本计划完成状态和验证记录。交付说明复用内容及未做 Electron/Windows 实机验证；本轮不声称实体尺或真实硬件验证通过。

## 执行交接

计划已按设计自检：计算、格式、通道命中、单框状态、清除、不可用状态、可访问性及回归均有归属任务。两个任务顺序依赖，推荐由当前会话直接实施，再做独立终审；用户已选择当前会话直接实施；两个任务已完成，独立终审未发现阻塞问题。

## 最终验证记录（2026-11-05）

- 22 项联合浏览器回归通过，覆盖框选计算/交互、回放、屏幕校准和数据管理。使用本机 Chrome（EEG_BROWSER_EXECUTABLE）运行，未修改测试框架配置。
- `npm run build` 通过（包括 `ui:check`、Vue/TypeScript 检查及 Vite 构建）；`git diff --check` 通过；设计检测无发现。
- 独立审查未发现需要修复的功能缺陷，补强了键盘通道应用和拖动中指针取消的测试隔离。
- 复用原有采样数据、坐标换算、Canvas、AppIcon、Element Plus 和 Token；原 EegWaveform.vue、playback.ts 与本次开始前一致。新增的 Lucide ruler 图标许可位于 `frontend/public/licenses/lucide.txt`，已进入构建产物。
- 已查看测量结果、32 通道滚动后及窄屏长名称实图，保存在 `/tmp/eeg-playback-measurement/`。
- 未执行 Windows/Electron、触屏及辅助技术实际播报验证。未提交、合并或推送，保留此前已有改动。

## 首通道遮挡与选框样式修正（2026-11-05）

用户反馈第一通道测量文字遮住选框，要求增加半透明背景。新增两条浏览器测试先复现文字回落到框内、填充 alpha 为 0 的失败，再修正为上/下/右/左依次寻找可用位置；选框增加主色 8% 半透明填充，文字沿用现有小圆角及浮层阴影。

本次 18 项测量/回放浏览器测试、`npm run build`（含 UI Token、类型检查及生产构建）通过；首通道、32 通道和窄屏实图已检查。未修改测量口径、公共 Token 或 UI 规范，未执行 Windows/Electron 实机验证，未提交或推送。

## 左右分区与尺子归属修正（2026-11-05）

根据用户要求，将患者信息、尺子、波形、时间轴/播放归入左栏，右侧显示参数作为独立侧栏从顶部排列；尺子沿左栏右边缘对齐。患者信息内部换行而工具保留独立位置，沿用原有窄屏上下排列和现有布局/间距 Token。未新增公共组件或 Token，未改 UI 规范。

新增布局用例先因尺子不属于左栏而失败；调整后 19 项测量/回放回归全部通过，前端构建（含 UI Token、类型检查）、设计检测和 git diff --check 通过。真实宽/窄截图已查看并保存 `/tmp/eeg-playback-measurement/measurement-left-right-layout.png`、`/tmp/eeg-playback-measurement/measurement-left-right-narrow.png`。未执行桌面实机验证，未提交或推送。

## 去除测量选框描边（2026-11-05）

按用户明确要求，移除测量选框的蓝色边框，保留现有淡蓝半透明填充。调整既有样式断言，先验证原有 1px 描边导致失败，再移除样式并验证为 0px。默认 E2E 端口被其他进程占用，本次使用忽略目录内的临时配置，以 8005/5176 独立端口及临时数据运行，未修改项目测试配置或后端源码，也未中断原有服务。10 项测量测试及构建/UI 检查通过。实图：`/tmp/eeg-playback-measurement/measurement-no-border.png`。未执行桌面实机验证，未提交或推送。
