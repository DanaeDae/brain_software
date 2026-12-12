# 当前用户会话中的系统控制

## 启动方式

客户端用当前登录用户启动已安装的 Python 运行时：

```text
python -m eeg_backend.cli serve --port 8000
```

开发环境使用 `npm run dev`（已调用同一 serve 入口）；单独启动后端可用 `uv run --project backend python -m eeg_backend.cli serve`。serve 先升级现有数据库，只绑定 127.0.0.1，固定单工作进程，拒绝 Windows Session 0。它不注册服务、不提权、不改变运行账号。客户端使用自己的子进程管理机制启动与停止后端；现有 CEF 工程未在本项目内，因此本次提供启动入口与约定，不新增 CEF 工程。

升级及部署时明确传递 `EEG_DATA_DIR`，保留原目录和访问权限。启动端口已占用时服务器报错退出，不自动结束其他进程。正常退出由调用方发送终止信号处理；不得假设所有监听本地端口的进程都是本软件。

## 接口

全部沿用登录 Cookie、写请求来源和 X-EEG-Client 校验，不开放任意命令执行或任意 Windows API 调用。

| 方法 / 路径 | 输入与输出 |
| --- | --- |
| GET `/api/system/controls` | 返回 platform、volume、displays、brightness_reason |
| GET `/api/system/controls/information` | 返回 CPU、内存、分辨率、操作系统、计算机名、网络信息及读取原因 |
| GET `/api/system/controls/disk` | 返回数据目录所在磁盘的 total_bytes、used_bytes、available_bytes；读取失败为 503 |
| PUT `/api/system/controls/volume` | `{value: 0..100 整数, device_id: 默认输出设备标识}`；返回实际读回音量状态 |
| PUT `/api/system/controls/brightness` | `{value: 0..100 整数, display_id: 显示器标识}`；返回目标屏幕实际读回状态 |

volume：supported、value（不可用为 null）、muted（不可用为 null）、device_id、device_name、reason。改变音量不自动解除静音。

displays 每项：id、name、supported、value（不可用为 null）、reason。ID 根据控制方式与硬件标识生成，不使用数组索引作为客户端身份。适配器在每次枚举前清理已锁定版本 SBC 的显示器与亮度缓存；升级库时需验证缓存及元数据适配。实际操作以 EDID / UID / 完整设备实例定位屏幕：WMI 绑定 InstanceName，外接屏绑定物理监视器句柄，同一目标完成探测、写入和实际读回，不通过可能变化的索引重新定位。重复或无法唯一绑定、一个逻辑监视器对应多块物理面板时禁止写入。绑定前设备变化返回 409；绑定后断开可返回 409 或 503，前端重新读取和选择，不自动写入其他目标。

0 表示明确读取或设置为零，null 表示未知；布尔值、浮点数、文本数值、越界百分比、额外字段均返回 422。未登录 401；错误来源 403；平台不支持、会话不适用、设备变化 409；控制暂不可用、忙碌或超时 503。

## Windows 适配

Windows 依赖使用平台标记，仅在 Windows 安装：pycaw 20260927、screen-brightness-control 0.27.2、comtypes；版本解析结果写入 uv.lock。默认输出设备使用 pycaw 的 Core Audio EndpointVolume；screen-brightness-control 提供屏幕发现和元数据；亮度实际通过固定实例的 WMI 方法或 Windows Dxva2 的单个物理句柄操作。DDC/CI 依据设备返回的最大值换算百分比，不假定原始范围一定是 0..100；物理句柄在成功或失败后都释放。

原生调用在工作线程中执行，每次初始化并释放该线程的 COM 环境，不跨线程复用设备 COM 对象。进程内最多一个控制任务；6 秒超时返回未确认结果，原生调用可能仍在完成，因此超时后仍持有执行锁直至其结束，期间拒绝新任务，不能假称已经取消硬件操作。工作线程为 daemon，不以挂起的驱动调用阻塞应用进程退出。

音频和显示器能力分别探测。一项失败不把另一项伪装为不支持；缺少控制组件时不阻止原有患者功能启动。macOS 等平台不加载 Windows 库，明确返回平台不支持与空值。

## 前端交互

调节立即生效，不需要点击机构信息的保存按钮，也不随机构草稿放弃而回滚。显示静音标记和实际百分比。多屏首次不自动选择；仅首次且只有一个屏幕时自动选中。目标消失后清除选择，即使只剩一个屏幕也要求重选。

拖动每 200 毫秒合并待提交值，前端串行发送；每项成功使用原生读回结果。写失败后清空排队值并重新读取；若连读取也失败，标记状态未知、禁用调节并提供错误状态下的重试入口。弹窗在排队和写入期间禁止关闭、切换设置页和保存机构信息。关闭后清除排队任务，迟到响应不更新已销毁页面。

每次打开设置弹窗时读取一次系统状态；停留页面及切换设置分类不自动轮询。外部调整后可关闭并重新打开设置以重新读取；系统信息及磁盘空间在进入系统分类时读取，失败时提供重试。写入失败后的恢复读取仍保留。WMI 亮度对象通过枚举后精确匹配完整 InstanceName 绑定，避免含反斜杠的实例名在 WQL 条件查询中返回空结果；匹配缺失或不唯一时禁止写入。系统信息和数据目录所在磁盘的容量优先通过受限 Electron 只读接口读取；当前用户未经认证或必须修改密码时拒绝读取。宿主不支持、读取失败或字段缺失时使用已认证的 Python 接口回退；不会接受渲染端指定的任意路径。

## 验证边界

当前开发机为 macOS。自动测试覆盖接口、授权、原生库边界替身、线程超时、特定目标、读回、失效和页面行为；没有在此机器实际改变 Windows 音量或屏幕亮度。

Windows 实机验收：使用客户端同账号启动；验证系统音量、静音保留、系统外部修改同步；分别验证内置 WMI 与外接 DDC/CI；测试多屏单目标、拔插、无音频设备、显示器睡眠、不支持屏幕；确认设备读回值和物理效果一致。显示器兼容性必须在最终配套硬件上验证。

参考：
- Pycaw EndpointVolume API：https://andremiras.github.io/pycaw/api/index.html
- screen_brightness_control 官方指南：https://crozzers.github.io/screen_brightness_control/extras/Quick%20Start%20Guide.html
- Windows 物理显示器控制：https://learn.microsoft.com/en-us/windows/win32/monitor/using-the-low-level-monitor-configuration-functions
- Windows 服务与用户会话：https://learn.microsoft.com/en-us/windows/win32/services/interactive-services

CEF 后续若使用本地资源或自定义协议承载前端，需要明确配置受信任来源；当前开发与演示使用 127.0.0.1 同源页面，不开放任意 Origin。
