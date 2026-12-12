# 波形模块

`previewBuffer.ts` 保留最近十秒的有界批次；`components/busi/acquisition/EegWaveform.vue` 使用 Canvas 绘制。样本索引不连续时断开路径，绘制可抽取点位，原始记录由后端独立保存。

历史回放由 `components/busi/records/RecordPlaybackView.vue` 通过 playback API 读取已保存的信号，实时采集由 `components/busi/acquisition/RealtimeAcquisitionView.vue` 订阅当前采集会话。两者分别挂载在数据管理、数据采集的子路由下，共用 `EegWaveform.vue` 和显示参数组件。
