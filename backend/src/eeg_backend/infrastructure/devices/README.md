# 硬件适配

`ab32_capture.py` 处理已配对 AB-32 的设备身份核验、采样配置、TCP 数据回连、启停与清理。`ab32.py` 提供采集盒身份核验和配对所需的协议操作。

样本通过 `domain/acquisition.py` 的 `SampleBatch` 传递，排列为通道 × 样本，单位 µV，时间来源为 `host_receive`。采集盒帧计数用于定位丢失样本，原始记录保存缺样位置和数量。
