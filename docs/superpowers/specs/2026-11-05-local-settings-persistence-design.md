# 本机共享设置持久化设计

已由用户确认并要求实现。一台电脑运行一个本地后端，所有账号共用配置，updated_by 仅记录修改人。

## 方案
复用 devices，不新建工作站或账号配置表。相较通用 JSON 配置，独立表支持数据库约束；相较重复设备表，不产生第二份设备档案。

screen_calibrations：id 主键；context_key 非空唯一，规范 JSON [width,height,availLeft,availTop,DPR]；horizontal_px_per_mm、vertical_px_per_mm 可空，范围 96/25.4×[0.7,4]；updated_at Unix 秒非空；updated_by 外键 users，ON DELETE SET NULL。

devices 增加 connection_port，可空，非空范围 1–65535，旧记录保持 NULL。

acquisition_box_settings：id=1 单例；search_ip/search_port 同时为空或非空；paired_device_id/paired_at 同时为空或非空；设备外键 RESTRICT；updated_at、updated_by 可空。搜索目标不是实际配对证明。设备电量/在线状态不持久化。

## 行为与边界
数据库为校准和采集盒设置唯一持久来源。校准按上下文隔离，允许任一方向未校准。读取失败明确提示，禁止用空数据覆盖；保存提交成功才应用。旧 localStorage 校准仅导入合法记录，数据库已有记录优先；旧单值仅导入纵向，导入成功再清理旧数据。跨窗口刷新从数据库读取，通知不存配置值。

采集盒页面保存搜索配置；已有配对设备可查询并解除。真实搜索/配对未实现，继续禁用，不能仅保存配置即宣称配对成功。历史检查快照不回写。所有接口沿用登录及写请求来源检查，字段类型严格校验，元数据由服务端填写。

## 验证
临时 SQLite 覆盖旧库升级、约束、持久化、共享账号、导入冲突、回滚、来源和鉴权；浏览器覆盖保存/重开/刷新、失败重试、旧值迁移、屏幕隔离、窄屏、回放消费。运行后端测试/静态检查、UI 检查、前端构建及相关 E2E。不涉及 Electron 桥接修改；真实 Windows 多屏物理尺寸及真实设备连接未验证。
