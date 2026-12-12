# 采集管线

`worker.py` 是 Windows spawn 安全的独立采集进程入口。采集进程通过已配对的 AB-32 读取样本，先写原始记录，再投递有界预览。预览允许覆盖旧批次，原始记录保留收到的样本。父进程控制管道断开后退出。数据链路、写入或读取落后错误终止记录并保留诊断。

`recording.py` 保存版本化目录：`manifest.json`、交织 little-endian float64 的 `samples.bin`、`timestamps.bin`、`events.jsonl` 和带 SHA-256 的 `blocks.jsonl`。写入期为 `.partial`，至多一秒刷盘；结束后校验并重命名，再由应用层写检查索引。恢复只接受完整、校验匹配的块；中断片段不进入正常检查列表，也不自动续采。

下载打包为 `.eegrecord.zip`，不是 EDF/BDF。历史记录删除沿用逻辑删除，保留原始目录。业务会话与权限位于 `application/acquisition.py`、`api/acquisition.py`；样本不逐点写入 SQLite。
