<script setup lang="ts">
import { computed } from 'vue'
import { backendService } from '../../../../stores/backendService'

const state = backendService.state
const label = computed(() => ({
  waitingBridge: '正在连接桌面接口', starting: '正在启动', connecting: '连接中', ready: '已连接', failed: '连接已断开',
})[state.value.status])
const tone = computed(() => state.value.status === 'ready' ? 'success' : state.value.status === 'failed' ? 'danger' : 'warning')
const dateFormat = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
})
const lastSuccess = computed(() => state.value.lastSuccessAt === null
  ? '尚未成功连接' : dateFormat.format(state.value.lastSuccessAt).replaceAll('/', '-'))
</script>

<template>
  <section class="client-pane connection-details" aria-label="本地服务详情">
    <ElDescriptions :column="1" class="connection-detail-fields">
      <ElDescriptionsItem label="连接状态"><ElTag :type="tone" role="status">{{ label }}</ElTag></ElDescriptionsItem>
      <ElDescriptionsItem label="前端服务地址">{{ state.frontendUrl || '尚未获取' }}</ElDescriptionsItem>
      <ElDescriptionsItem label="后端服务地址">{{ state.backendUrl || '尚未获取' }}</ElDescriptionsItem>
      <ElDescriptionsItem label="数据库路径"><span class="connection-database-path">{{ state.databasePath || '尚未获取' }}</span></ElDescriptionsItem>
      <ElDescriptionsItem label="检查耗时">{{ state.latencyMs === null ? '—' : `${state.latencyMs} ms` }}</ElDescriptionsItem>
      <template v-if="state.status !== 'ready'">
        <ElDescriptionsItem label="最近成功">{{ lastSuccess }}</ElDescriptionsItem>
        <ElDescriptionsItem v-if="state.error" label="异常说明">{{ state.error }}</ElDescriptionsItem>
      </template>
    </ElDescriptions>
  </section>
</template>

<style scoped>
.client-pane.connection-details { flex: none; gap: var(--eeg-space-16); padding: var(--eeg-space-panel); }
.connection-detail-fields :deep(.el-descriptions__table) { table-layout: fixed; }
.connection-detail-fields :deep(.el-descriptions__label) { display: inline-block; min-width: calc(var(--eeg-space-96) + var(--eeg-space-4)); }
.connection-database-path { user-select: text; }
@media (max-width: 640px) {
  .connection-detail-fields :deep(.el-descriptions__label) { display: block; margin: 0 0 var(--eeg-space-4); }
}
</style>
