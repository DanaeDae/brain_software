# 检查设备与工作方案接口

沿用登录 Cookie 和 `X-EEG-Client: desktop`、来源校验。所有时间为服务端 UTC Unix 秒。

| 方法 / 路径 | 行为 |
| --- | --- |
| GET `/api/devices?include_disabled=false` | 设备列表，默认排除停用项 |
| POST `/api/devices` | 新增，201 |
| PUT `/api/devices/{id}` | 全量更新业务字段，200 |
| GET `/api/work-schemes?include_disabled=false` | 工作方案列表 |
| POST `/api/work-schemes` | 新增，201 |
| PUT `/api/work-schemes/{id}` | 全量更新方案，可设置默认或停用 |
| GET `/api/patients/{patient_id}/records/{record_id}/configuration` | 仅返回该患者有效检查的配置 |

设备输入：name、device_type、channel_count（正整数）、default_sample_rate（Hz，正整数），可选 serial_number、ip_address（IPv4/IPv6）、disabled（默认 false）。空白序列号/IP 转 null；非空序列号唯一。输出增加 id、created_at、updated_at、disabled_at；connection_supported 恒 false，connection_status 为 not_connected，明确尚无硬件连接能力。

方案输入：name、七个必填非负整数 eeg_channel_count / differential_channel_count / external_channel_count / eeg_group_count / eeg_headbox_count / differential_headbox_count / distributed_headbox_count，可选 is_default、disabled（默认 false）。停用且默认的矛盾输入返回 422。设置新默认原子取消旧默认，全库最多一个默认。输出不含 disabled 布尔字段，以 disabled_at 表示停用状态，增加 id、created_at、updated_at。

空名称、超长文本、非法 IP、缺少数量、布尔代替整数、额外字段返回 422；无效会话 401；错误来源 403；不存在记录或跨患者 404；唯一冲突 409；存储暂不可用 503。失败写入回滚，客户端不能指定服务端时间。

历史配置输出 device_id / work_scheme_id / device_snapshot / work_scheme_snapshot；同时提供 legacy_device_name、channel_count、sample_rate 作为旧检查真实字段。两份快照包含 schema_version=1，历史不读取当前主数据补齐。旧检查新增四项均 null。已删除患者、已删除检查不可读取。

新检查只提供内部 freeze_configuration / create_configured_examination 服务，无公开创建 API。开始时冻结患者、设备、方案与实际参数，完成时复用冻结配置；不存在真实采集模块时不生成占位检查或文件。
