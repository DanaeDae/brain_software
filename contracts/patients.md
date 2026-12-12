# 患者建档与选择接口

所有接口沿用登录 Cookie、请求头与来源策略；未登录返回 401，前端重新进入登录页。
所有患者 ID 为服务端分配的北京时间 YYYYMMDD + 四位当日流水号；删除不复用。

| 方法与路径 | 作用 |
| --- | --- |
| GET `/api/patients` | 筛选与分页，返回 items/total/page/page_size |
| POST `/api/patients` | 建档，成功 201 返回详情 |
| GET `/api/patients/{id}` | 单个有效患者详情 |
| POST `/api/patients/delete` | JSON `{"ids":["202610160001"]}`；逻辑删除，成功 204 |
| GET `/api/patients/{id}/records` | 有效检查记录列表 |
| GET/HEAD `/api/patients/{id}/records/{record_id}/download` | 验证患者归属与文件边界后下载/检查可用性 |
| DELETE `/api/patients/{id}/records/{record_id}` | 逻辑删除已有记录，成功 204 |

建档输入：name（去首尾空白，1–64）、birth_date（YYYY-MM-DD）、sex（male/female），
必填 disease_type（1–20）、onset_date（日期），可选 clinical_notes（0–150）。
日期不能在未来，首次发病不能早于出生。相同有效姓名返回 409 提示核对；确认是不同患者后用 `?confirm_duplicate=true` 继续建档，姓名保持不变。创建请求可带 UUID `X-Idempotency-Key`，同一请求键和相同内容重复提交返回原患者，不同内容返回 409；网络中断后必须保留原请求键重试。
同名查询使用非唯一部分索引，核对和创建通过写事务串行化；编号使用事务内原子 upsert 分配。

筛选参数包括 keyword（最长 80 字符，匹配真实姓名、患者 ID 或患者编号的字面子串，或完全一致的带序号显示姓名）、patient_id、name（字面子串，不解释 `%` 或 `_`），created_from/created_to、
assessment_from/assessment_to（按北京时间含起止日期），page（从 1 开始）、page_size（1–100，默认 20）。
created_at、last_assessment_at、recorded_at 均为 UTC Unix 秒；展示统一使用北京时间。
“近期评估”目前取最近一条有效检查的 recorded_at，无记录为 null。

记录字段：id、recorded_at、duration_seconds、channel_count、sample_rate、filename、size_bytes、available。
不返回内部 storage_key。文件必须位于 EEG_DATA_DIR/records 内，路径逃逸、缺失、已删除、归属不符均不可下载。
前端先 HEAD 验证，再通过浏览器原生附件下载，避免把长时间 EEG 整个读入 JavaScript 内存。

删除仅设置 deleted_at；原始文件不会自动擦除，保留与物理销毁规则待正式产品阶段确定。
本次没有写入检查记录的公开 API；后续采集模块负责创建 examinations 索引和原始文件。
仅浏览器测试启动器在临时库创建标注为测试的患者与模拟文件；正常启动不创建患者样例。

检查的设备、方案引用与快照通过 GET `/api/patients/{id}/records/{record_id}/configuration` 读取，详见 `examination-configuration.md`。旧检查可缺少新增关联；历史列表继续显示本次实际设备名称、通道数、采样率，不从当前设备档案动态取值。

GET `/api/patients/next-id` 返回不占号的ID预览；PUT `/api/patients/{id}` 使用同样字段更新档案，保留ID与建档时间。详情和列表返回真实姓名 name 和持久化显示姓名 display_name；未删除同名患者按建档时间/ID升序显示原名+序号，唯一时显示原名。新增、编辑、删除事务内重算，历史字段及内容读取保持兼容。
