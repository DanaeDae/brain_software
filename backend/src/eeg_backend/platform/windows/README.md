# Windows 服务适配

后续承载服务生命周期与平台相关能力。业务核心不得依赖交互式桌面。本次不安装服务。

已增加 `system_controls.py`，提供当前用户会话的系统音量与单显示器亮度控制。通过 `python -m eeg_backend.cli serve` 启动本地后端，不注册 Windows Service。Session 0 下本功能按产品边界禁用，不能据此推断所有 WMI 调用在 Session 0 都必然失败。接口、依赖、线程与实机验证约定见 `contracts/system-controls.md`。
