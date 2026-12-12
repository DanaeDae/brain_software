# Vue 前端开发约束

## 开发约束
- `Element-Plus组件复用`：优先参考Element-Plus的组件使用：`https://element-plus.org/zh-CN/component/overview`，如果需要新造公共组件，需询问我。
- Element Plus 全局尺寸由 `frontend/src/app/elementPlus.ts` 统一配置。组件通常继承 `default`，需要调整密度时才显式传入 `small` 或 `large`。组件正文统一为 14px。接入有独立字号规则的组件时，在 `frontend/src/assets/element-theme.css` 适配，并在浏览器中检查字号，覆盖弹层和所用尺寸档位。
- 涉及到图标开发，先查看 `frontend/src/components/common/AppIcon.vue`。需要加入第三方 SVG 时，统一在 `AppIcon` 中添加，并与我同步确认。
- `参考 UI 涉及规范`：开发整体必须参考已有的`docs/UI/ui-tokens.md`设计规范。
- `优先参考公共组件`：需求开发时，优先在 `frontend/src/components` 目录查找已有组件。若存在完全一致的组件，直接复用；若仅有相似组件且可在兼容原有功能的前提下扩展，需与我同步确认。
- `设计规范闭环`：如果涉及到布局、交互或组件语义变更，你需要识别出是否可以抽象为公共UI Tokens进行复用，你提出解决方案并对我进行询问，以及是否要调整到 `ui-tokens.md` 中。
- `后台服务`：接口参考文档：`docs/develop/interface/python-backend.md`
- `客户端服务`：接口参考文档：`docs/develop/interface/electron-bridge.md`

## 组件目录

以下路径相对于 `frontend/src`。判断复用时先查生产入口和实际渲染位置，再看组件能否用稳定的参数服务其他入口。现有调用只有一处时，也可以依据明确的复用场景保留为业务组件。

| 目录 | 放置依据 | 当前组件 |
| --- | --- | --- |
| `components/common` | 与业务无关的 UI。依赖限于通用 UI、设计 Token 和基础工具 | `AppDialog`、`ErrorDialog`、`AppIcon`、`AppDateInput`、`AppTable`、`AppMessage` |
| `components/busi/<领域>` | 有业务语义，跨入口复用，或有明确的其他使用场景 | 工作站头部和账号菜单、服务连接指示器、后台导航、患者表单、记录导出和回放弹窗、设置弹窗、2D/3D 电极图、阻抗弹窗和脑电波形 |
| `components/busi/<领域>/parts` | 由同领域公共组件负责渲染的内部部件，随所属组件维护 | 工作站状态、连接详情、回放事件标记、设置页签 |
| `views/<页面>` | 仅服务一个页面流程，由该页面组织状态和事件 | 数据采集页的 `PatientTable` |

- `SettingsDialog` 由数据采集和数据管理共用。`PatientFormDialog` 同时支持建档和编辑。2D 电极图用于导联设置和 3D 回退。波形组件支持实时批次与历史回放数据。记录导出、回放和阻抗弹窗可从其他业务入口传入记录或点位数据。
- 患者列表、记录列表、账号列表都已复用 `AppTable`。列、查询和行操作由各自业务管理。各业务弹窗统一使用 `AppDialog`，通过 `#content` 和 `#footer` 提供可滚动正文和固定的操作区。确认弹窗通过 `message` 传入确认文案，并可用 `width` 和 `height` 指定尺寸。表单和专用工作区按需使用 `wide` 或 `fullscreen`。`ErrorDialog` 复用外壳，通过 `alert` 提供 `alertdialog` 语义，并管理确认及回焦。
- `AppButton` 的 `appearance="outline"` 为白底浅灰边框，`appearance="primary"` 为品牌蓝底。两种外观使用粗体文字、10px 圆角和 20px 水平内边距，常规尺寸为 40px／14px，`size="large"` 为 46px／16px。使用 `#icon` 插槽时，图标为 16px，与文字间隔 4px。按钮透传 Element Plus 的属性和事件，可通过 `focus()` 恢复焦点。
- `AppSelect` 封装 Element Plus 的选择框，接收 `v-model` 和 `options` 或 `ElOption` 插槽。触发框为 40px／14px，圆角为 10px。面板默认跟随触发框宽度，选项最少高 36px，选中项为蓝字浅蓝底。数据采集页「采集参数」区统一复用该组件。
- 接口异常、操作失败和业务告警统一调用 `AppMessage(type, message, options?)`，在当前窗口顶部显示。异常提示只提供消息内容和关闭入口，移除「重试」「重新连接」按钮。用户通过原有业务入口重新操作。页面状态用于控制禁用、草稿保留和任务进度。请求超时、服务未连接导致的操作拦截和会话失效由全局入口提示一次。处理请求失败时使用 `showRequestFailure`，由它识别已经显示的全局提示。
- 文本、搜索、密码和多行输入统一使用 `AppInput`，数字输入用 `kind="number"`。组件透传 Element Plus 的 `v-model`、属性、事件及插槽。`AppInput`、`AppSelect` 和 `AppDateInput` 共用聚焦样式，数字输入的描边覆盖步进区，校验错误采用错误色。单日期选择使用 `AppDateInput`。`AppDateRange` 组合两个日期控件，分别绑定起止值，支持单侧筛选并沿用单日期校验与日历面板，聚焦阴影由整个范围控件统一绘制。
- 数据采集和数据管理的侧栏共用品牌区、两个导航项与底部折叠按钮。两页共用顶栏设置入口，按钮位于采集盒图标左侧，两页的采集盒菜单均可直达采集盒设置。抽取侧栏时保留各页的双击窗口行为。

## 调试约束
如果涉及到前端开发调整：
- 交付前运行 `npm run ui:check`、前端构建及相关浏览器测试；全局 UI 变更运行全量前端 E2E，并检查独立组件、弹层、窄视口和长内容。
- 展示开发调整部分的所有真实截图
## 组件工作台

运行 `npm run dev:frontend`，访问 `http://127.0.0.1:5173/component-lab.html`。工作台按 `common` 和 `busi` 展示通用组件和业务组件，支持搜索、JSON 预览参数、编辑源码和保存。`parts` 中的内部部件通过所属组件预览。保存直接修改对应组件文件并触发 Vite 热更新。遇到外部修改时，请重新加载后再编辑。

部分业务组件依赖必填属性、插槽、路由、桌面桥接或后端数据，需自行准备相应运行环境，单独预览不一定能覆盖其全部状态。工作台仅在本机开发服务中提供，正式构建不包含此入口。

`components/busi/acquisition/EegElectrodeMap3D.vue` 提供 8、16、32 通道和阻抗着色预览。3D 与 2D 组件共用电极点位和显示数据，正俯视用于检查平面投影。曲面深度来自帽体建模，阻抗示例数据由工作台提供。WebGL 不可用时复用平面电极图。
