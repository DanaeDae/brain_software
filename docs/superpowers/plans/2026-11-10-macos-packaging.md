# macOS Packaging Implementation Plan

**Goal:** 本机 macOS 打包 DMG，保留 Windows NSIS。
**Architecture:** 单入口选择系统；平台配置模块构造后端构建参数及 electron-builder 配置；正式运行路径按平台解析。
**Tech Stack:** Node.js、electron-builder 26、PyInstaller、现有 GmSSL。
**Spec:** docs/superpowers/specs/2026-11-10-macos-packaging-design.md

## Constraints and review focus
- 不覆盖已有工作区改动，不改 release.json，不做跨系统/架构构建。
- 拒绝错误 host/平台参数；前后端原生架构一致；中间目录隔离。
- 数据在应用之外；macOS 本地包明确未签名/未公证及 POSIX 密钥限制。
- 保持 Windows 安装、数据目录与后端路径行为。

## Tasks
- [x] 测试先行：client/runtime.test.cjs 覆盖 macOS 资源、数据覆盖、无 HOME 和资源目录错误；修改 runtime.cjs 实现。
- [x] 测试先行：scripts/electron-release.test.mjs 覆盖 Windows/macOS 构建配置、平台拒绝和架构检查；提取 scripts/electron-release-config.mjs，改造构建入口，增加 npm 脚本。
- [x] 更新 client/main.cjs 使用跨平台 PNG 图标并支持 Dock 激活；补充部署与开发文档。
- [x] 运行桌面相关测试、版本检查和前端构建；在本机尝试完整 arm64 DMG 与隔离后端启动。记录目标 Windows/Intel 及真实设备未验证项。

## Execution notes
- 在已有 master 工作区实现，保留所有预先存在的业务改动，未提交或推送。
- 本机 Node 26 的 extract-zip 安装 Electron 只解压了许可证，改用已安装的 Node 22.23.4 后成功；文档指定 Node 22 LTS。
- macOS Cmd+Q 经审查发现会绕过原采集保护，新增 lifecycle.cjs 让原生退出进入已有 host-event / exit-status 守卫，并保留已批准退出与启动失败路径。独立审查复核通过。
- 70 项平台/桌面/窗口/版本/调试部署测试通过；Vue 类型检查与构建通过；冻结的 arm64 后端在临时目录通过 health 与前端响应检查。
- 完整 arm64 DMG 构建成功，hdiutil verify 通过。Windows/Intel 构建、真实设备、签名公证未验证。
- 实际应用包冒烟发现旧测试的系统分类定位使用 button（现为 tab），患者 fixture 缺少当前必填字段；仅修正测试，不调整产品行为。

- 最终实际 .app 冒烟通过：登录/首次改密、系统信息和磁盘权限、API 创建模拟会话与原生子窗口桥接、采集/关闭/恢复/停止保存、EDF 文件头及界面下载。当前主页面开始采集按钮未启用，因此测试不宣称验证该入口；下载使用当前数据管理页。
- DMG: dist/electron/mac-arm64/数字化脑电工作站-0.1.0-arm64.dmg（约 181 MiB），SHA-256 79da59d7f7ee4aebb025cf75594bcd7210a3d7e40509299e6c972992bce094b8。

## 后续修复：packaging 阶段等待网络
- 实际进程在 GitHub HTTPS SYN_SENT，Electron 下载源的缓存隔离导致已有镜像缓存未复用。
- 构建改用已安装的 electronDist；提前运行 Electron 校验版本/架构/平台，不完整时立即失败。无需通过删除缓存锁解决联网等待。
- 19 项平台/运行时/退出测试与 16 项桌面测试通过，release:check 和 diff 检查通过。
- Node.js 22 完整 arm64 DMG 构建及实际应用冒烟通过，日志确认 copying unpacked Electron，没有下载 Electron。此前记录的 SHA-256 仅对应首次验证产物，后续本地重建不作为正式归档文件覆盖。
