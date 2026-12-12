# 全页面 Element Plus 标准化审计与替换设计

日期：2026-11-03。状态：已实施并完成整体验收。验证结果见迁移记录。

## 目标与依据

用户要求彻底检查每个页面，将 Element Plus 已有对应能力但仍自写或未按标准使用的通用控件全部替换。审计覆盖当前 `frontend/src` 的全部 36 个 Vue 文件、路由与子窗口注册、组件工作台入口、全局组件注册、主题样式及相关浏览器测试。下表中的“已标准”表示使用了对应组件，不代表所有业务和视觉状态都已通过验证。

实施依据是 `AGENTS.md`、`docs/develop/frontend.md`、`docs/UI/ui-tokens.md` 和 `frontend/design-tokens.json`。当前界面为蓝色主题；2026-10-16 迁移记录中的绿色描述是历史背景，不覆盖当前 Token。已安装 Element Plus 2.14.7，实施核对该版本 API，不升级依赖。

## 方案选择

采用用户指定的原地标准化方式：复用现有 `AppDialog`、`AppTable`、`AppDateInput` 和业务状态层，在其内部或调用处使用标准 Element Plus 能力。新增公共组件没有必要。所有基础控件、导航、选择、表格和反馈均纳入；脑电专用图形、纯静态文本与 Grid/Flex 布局不机械套组件。

整体重建页面会扩大范围并破坏已完成业务，排除；仅替换最显眼的输入框会遗漏其他页面及公共弹层，也排除。设计与后续实施只涉及前端，不改变后端、桌面桥接 API、数据格式、设备能力或产品事实。

## 逐文件覆盖清单

以下路径均相对 `frontend/src/`。“保留”项同样属于已检查范围。

| 文件 | 审计结论与处理 |
| --- | --- |
| `app/App.vue` | ElConfigProvider、重试按钮已标准；按用户后续要求将整条连接横幅改为顶部 ElMessage，保留重试，恢复与离开业务页时清理，不改服务恢复逻辑 |
| `views/LoginView.vue` | 输入、记住账号和按钮已标准；登录 spinner 改 ElButton loading，字段结构补 ElFormItem；密码显示按钮保留键盘与无障碍语义，可放入 ElInput suffix |
| `views/ChangePasswordView.vue` | 原生返回按钮改 ElButton；表单字段补 ElFormItem，保留原有规则和提交时机 |
| `views/AccountManagementView.vue` | 返回、规则帮助改 ElButton；导航采用 ElMenu；表单补 ElFormItem；计数/角色/空态分别使用 ElBadge、ElTag、ElEmpty；现有表格、Tooltip、弹窗复用 |
| `views/WorkstationView.vue` | 侧栏 ElMenu、面包屑 ElBreadcrumb、流程 ElSteps；搜索 ElInput；阻抗和演示参数 ElSelect；患者头像 ElAvatar、状态 ElTag、信息 ElDescriptions；反馈按语义使用 ElAlert；电极和波形图保留 |
| `views/DataManagementView.vue` | 原生导航、四文本、两日期、清空/查询/重试/下载分别改 ElMenu、ElInput、AppDateInput、ElButton；筛选补 ElFormItem；沿用现有 ElTable/Loading/Pagination，统一错误和空态 |
| `views/AcquisitionWindowView.vue` | 重新登录改 ElButton；错误 ElAlert、明确状态 ElTag、已有信息 ElDescriptions；保留实际采集业务、原有字段和 EegWaveform |
| `views/TestWindowView.vue` | 纯静态内容，无需替换；窗口操作由 ChildWindowLayout 统一处理 |
| `layouts/LoginLayout.vue` | 关闭按钮改 ElButton，仍隐藏主窗口；介绍图和拖动区域保留 |
| `layouts/ChildWindowLayout.vue` | 最小化、最大化、关闭改 ElButton，保留实际子窗口动作、尺寸和禁用条件 |
| `components/AccountMenu.vue` | 已用 ElDropdown；触发按钮改 ElButton，头像用 ElAvatar；同步组件 ref，保持 Escape 返回焦点 |
| `components/WorkstationHeader.vue` | 管理后台及窗口按钮改 ElButton；现有 Tooltip、状态和桥接逻辑保留 |
| `components/ServiceConnectionDetails.vue` | 自写 Teleport、定位与碰撞计算改 ElPopover；触发器 ElButton；详情 ElDescriptions；保留既有焦点打开、移入、关闭、重试行为 |
| `components/ServiceConnectionIndicator.vue` | 状态点用 ElBadge；保留链条图标、动态无障碍名称与语义颜色，不能改为可切换开关 |
| `components/WorkstationStatus.vue` | 时间与连接状态业务组合，保留；通过子组件迁移获得标准浮层和徽标 |
| `components/ErrorDialog.vue` | 原生 showModal 改 ElDialog；继续在本组件中保留唯一 alertdialog、描述关联、焦点初始位置/圈定/返回及 Escape 行为，见下文专项约束 |
| `components/AppDialog.vue` | 已封装 ElDialog，保留现有 API、slots、忙碌关闭锁和 Teleport，不另造弹窗 |
| `components/AppTable.vue` | 已封装 ElTable/ElPagination；自写 spinner/加载遮罩改 ElLoading；默认空态 ElEmpty；保留有旧数据/无数据时的 loading/error 区别和 empty 插槽 |
| `components/AppDateInput.vue` | 已封装 ElDatePicker，保留严格手输校验、validity-change、disabled-date、清空修复及日期面板 |
| `components/AppIcon.vue` | 已有统一图标入口，保留；不为本轮额外引入图标库或扩散 SVG |
| `components/BrandMark.vue` | 品牌 SVG 和文字，保留 |
| `components/acquisition/EegWaveform.vue` | 专用 Canvas 波形，无 Element Plus 等价控件，保留数据与绘制逻辑 |
| `components/examinations/DevicePanel.vue` | 原生四列表格改 ElTable/ElTableColumn，选择用 ElButton；状态、空态、加载及详情使用 ElTag/ElEmpty/ElLoading/ElDescriptions |
| `components/examinations/DeviceDialog.vue` | 已用输入、数字输入和复选框；补 ElFormItem，放弃草稿统一现有 AppDialog 确认模式，不改保存竞态和快照行为 |
| `components/patients/PatientTable.vue` | 保留 AppTable 和受控 ElCheckbox，空态用 ElEmpty；不引入 ElTable 内部第二套 selection 状态 |
| `components/patients/PatientRecords.vue` | 保留 AppTable/ElButton/列定义，空态 ElEmpty、不可用标识 ElTag；保留下载、删除、配置的事件隔离 |
| `components/patients/PatientFormDialog.vue` | 现有表单字段补 ElFormItem，字数统计用 ElInput 能力；重名确认继续 AppDialog；日期和领域校验逻辑保留 |
| `components/patients/PatientFilters.vue` | 已用标准控件，补 ElFormItem；日期分隔使用 ElDivider；保持无效日期阻止搜索与清空行为 |
| `components/patients/PatientDetails.vue` | 自写加载、空态、头像和详情改 ElLoading/ElEmpty/ElAvatar/ElDescriptions；保持未选/多选文案和长诊断文本 |
| `components/patients/RecordExportDialog.vue` | 原生 radio/progress 改 ElRadioGroup/ElRadio、ElProgress；错误 ElAlert；默认 EDF、锁格式、取消、重试与再次下载逻辑保留 |
| `components/settings/SettingsDialog.vue` | 分类用 ElTabs/ElTabPane，桌面左侧、窄屏顶部；账号详情 ElDescriptions、占位 ElEmpty；复用现有草稿和关闭确认 |
| `components/settings/SystemControlsPanel.vue` | 已用 ElSlider，保留滑块与输入合并逻辑；错误/未知/读取反馈按标准提示处理，不重复实现滑块 |
| `components/settings/SystemDevicePanel.vue` | ElInput 已标准；机构字段采用 ElForm/ElFormItem，保留受控 draft、保存和读取锁；读取错误 ElAlert |
| `components/settings/SystemInformationPanel.vue` | 系统信息 ElDescriptions，加载和错误统一标准反馈；保留多网卡、多行和选择复制文本 |
| `components/settings/SystemAboutPanel.vue` | 版本信息 ElDescriptions，错误 ElAlert；保留北京时间和重试入口，不新增内部版本字段 |
| `component-lab/Lab.vue` | 搜索/参数/源码用 ElInput，目录及操作 ElButton，丢弃草稿 ElMessageBox.confirm；预览和保存协议保留，处理确认变异步后的连续切换竞态 |

PatientDetails 和 PatientFilters 当前只在组件工作台提供预览，也纳入替换与验证，不能因没有业务路由而遗漏。表中 ElDescriptions/ElTag 等用于已存在的结构化详情和状态，普通标题、说明和波形图例保持原语义，不新增卡片、业务字段或交互。

## 必须保持的行为与适配方式

### 导航与步骤

- ElMenu 接收当前路由对应的选中项，点击仍走现有流程守卫。工作站/数据管理外层保留导航 landmark；设置为动作按钮，不伪装业务路由。
- ElBreadcrumb 中工作站入口可键盘操作，当前步骤仍有清晰名称。
- ElSteps 只表达当前位置；历史浏览步骤保持 wait，不标记为完成。步骤标题保留 ElButton 跳转，不能直接用非键盘可达的 div 点击代替。
- ElTabs 接管 tab/tabpanel 和方向键；设置面板保持当前挂载生命周期和草稿，系统控制仍由 active 控制读取。忙碌或放弃确认期间禁止切换；窄屏不挤掉关闭和保存。

### 表单与选择

- ElFormItem 负责标签、必填和错误展示；既有校验函数、请求键、服务端错误、提交时机和脏数据判断继续复用，不顺带改规则。
- AppDateInput 继续负责 YYYY-MM-DD 和溢出日期严格校验，筛选不得改成 UTC 日期。数据管理的两个日期字段分别消费 validity-change，输入无效时阻止查询和分页请求，不能携带上次有效日期悄悄查询；清空、日历选择或修正后恢复。
- 查询、开始检查等禁用条件保留；ElSelect 通道值保持 number。演示参数仍禁用，不把控件标准化表述为硬件已支持。
- 所有非提交 ElButton 显式 native-type=button，原提交按钮保留 native-type=submit 和 form 关联。ElButton 新增 span 后校正原尺寸、对齐与 refs。

### 浮层与无障碍

- 已安装版本 ElDialog 的 overlay 默认 role=dialog，传 role=alertdialog 不会自动替换外层语义。ErrorDialog 仅在本组件内定点适配所属 overlay 的角色和 aria-describedby，覆盖初次 model-value=true 即显示和后续打开的时机，不能仅依赖 open 事件；测试整个错误弹层只有一个 alertdialog 且没有嵌套 dialog。不全局查询修改其他弹窗，不修改 node_modules，不扩展 AppDialog 的公共 API。
- 若实际验证无法可靠保留上述语义，停止该项并说明证据，不能删掉 alertdialog 测试掩盖退化。
- ErrorDialog 显式禁用遮罩点击关闭与默认关闭按钮，继续通过“知道了”和 Escape 关闭，避免标准组件默认值改变当前行为。
- ElPopover 使用独有 popper-class 和 Token 尺寸处理 Teleport 样式、碰撞与滚动。支持悬浮/聚焦打开，Enter/Space/Down 移入，Escape 关闭并返回触发器，点击外部关闭，内部重试后焦点合理保留；不因查看详情新增健康探测。
- ElInput 内置 show-password 的图标缺少当前自定义 ElButton 的键盘及命名能力，保留该标准按钮组合；不能为了去掉自写状态而降低可访问性。
- Element Plus 标准错误和空态保留既有 role/aria-live 与业务文案；取消不新增结果提示。

### 公共主题和样式

- 扩展 `frontend/src/app/elementPlus.ts` 的现有按需注册和样式导入，确保业务入口、组件工作台和独立 fixture 均能使用；不改为整库全量安装。
- 使用现有蓝色、字号、40px 常规操作、50px 导航/表格行和各窗口按钮尺寸。只在 `element-theme.css` 及原业务样式中做必要适配。
- 默认不新增数值 Token。标准组件需要的映射使用既有 Token；同步 UI 规范中标准组件语义、键盘与浮层约定。确有缺口时再提出具体 Token 及理由，不先添加第二套数值。
- 删除被组件替代的定位、spinner、原生控件样式及多余监听器，但保留必要的业务焦点和状态管理；不在产品界面暴露本次迁移技术细节。

## 验证与完成标准

1. 为风险行为先补真实交互回归：Popover 键盘与外部点击、错误弹层唯一语义和焦点返回、Tabs 方向键与读取次数、ElSelect 真实选择、Radio 锁定、窗口按钮双击隔离、工作台异步确认竞态。
2. 更新因标准语义变化而失效的定位器，例如设置 button→tab、导航 button→menuitem、selectOption→真实下拉。继续断言路由、请求、实际表单值、禁用、焦点和数据结果，不能只断言存在 el-* class。
3. 全局迁移完成后运行 `npm run ui:check`、前端构建、全量前端 E2E。涉及桌面窗口控件，运行 `npm run test:desktop`，保留既有窗口桥接交互测试；不改 Electron 实现。
4. 检查登录、改密、账号、工作站五步骤、数据管理、采集/测试子窗口、设置各分类、建档/设备/导出/错误弹窗和组件工作台；截图覆盖宽屏、1280×720、720px、360px，长标题/长路径、Teleport、加载/错误/空态、键盘和焦点。
5. 对改动后的真实页面和独立组件截图做视觉检查并展示实际截图；不将模拟波形、浏览器窗口模拟或 macOS Chrome 视为 Windows/Electron 实机验证。
6. 本机缺少 Playwright 默认 Chromium 缓存，可通过已有 `EEG_BROWSER_EXECUTABLE` 使用 `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome`，不为此次迁移自动升级或安装依赖。
7. 交付更新 `docs/superpowers/element-plus-migration.md` 的实际完成项和验证结论；保留当前所有既有未提交改动，不重置或覆盖工作区。

## 本轮审计的验证状态

- 已完成 36 个 Vue 文件的源码与相关测试审阅，并核对官方组件文档和本机 Element Plus 2.14.7。
- 首次默认 E2E 在浏览器启动阶段失败：默认 Chromium 可执行文件不存在，不代表 129 个业务用例都发现代码缺陷。
- 使用本机 Chrome 的首组基线，组件工作台前两项通过，第三项“保存源码后预览通过热更新显示修改”在选择新建临时组件时超时；这是修改产品代码之前的基线问题，不能记为本轮迁移造成。
- 使用本机 Chrome 单独运行登录、工作站流程、数据管理、设置、服务详情和导出六组业务基线，52 项全部通过；已目视检查设备页、1280px 设置弹窗及 360px 长内容导出弹窗截图。该结果是替换前基线，不是标准化后的验收。
- 上述为替换前基线；用户确认后已按本设计实施。Windows/Electron 实机验证未执行，本轮实际验收结果单独记录在迁移记录中。

## 官方参考

- [组件总览](https://element-plus.org/zh-CN/component/overview)
- [Form](https://element-plus.org/zh-CN/component/form)、[Input](https://element-plus.org/zh-CN/component/input)、[Select](https://element-plus.org/zh-CN/component/select)、[Date Picker](https://element-plus.org/zh-CN/component/date-picker)
- [Menu](https://element-plus.org/zh-CN/component/menu)、[Breadcrumb](https://element-plus.org/zh-CN/component/breadcrumb)、[Steps](https://element-plus.org/zh-CN/component/steps)、[Tabs](https://element-plus.org/zh-CN/component/tabs)
- [Dialog](https://element-plus.org/zh-CN/component/dialog)、[Popover](https://element-plus.org/zh-CN/component/popover)、[Loading](https://element-plus.org/zh-CN/component/loading)
- [Radio](https://element-plus.org/zh-CN/component/radio)、[Progress](https://element-plus.org/zh-CN/component/progress)、[Descriptions](https://element-plus.org/zh-CN/component/descriptions)、[Empty](https://element-plus.org/zh-CN/component/empty)
