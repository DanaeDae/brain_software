<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { showRequestFailure } from '../app/requestFeedback'
import { ApiError } from '../api/client'
import { diagnosticsApi, type DiagnosticEvent, type DiagnosticPage,
  type LogLevel, type LogSource, type SaveOutcome } from '../api/diagnostics'
import LogTimeRangeFields from '../components/busi/admin/parts/LogTimeRangeFields.vue'
import { recentLogRange, useLogTimeRange } from '../components/busi/admin/parts/useLogTimeRange'
import AppDialog from '../components/common/AppDialog.vue'
import AppIcon from '../components/common/AppIcon.vue'
import AppButton from '../components/common/AppButton.vue'
import AppSelect from '../components/common/AppSelect.vue'
import AppTable from '../components/common/AppTable.vue'
import { useStatusMessage } from '../components/common/AppMessage'

import { logLevels as levels, logSources as sources, useLogBundleExport } from '../components/busi/admin/parts/useLogBundleExport'

const { exporting, exportBundle } = useLogBundleExport('system')
const outcomes: Record<SaveOutcome, string> = {
  saved: '记录已保存', partial: '已保留部分采集数据', failed: '保存失败', unknown: '保存结果未知',
}
const timeRange = useLogTimeRange()
const { preset, error: rangeError } = timeRange
const source = ref<LogSource | ''>(''), level = ref<LogLevel | ''>('')
const applied = ref({ ...recentLogRange(), source: source.value, level: level.value })
const filtered = ref(false)
const result = ref<DiagnosticPage>()
const page = ref(1), pageSize = ref(20)
const loading = ref(false), queryFailed = ref(false)
const details = ref<DiagnosticEvent>()
let queryController: AbortController | undefined
let alive = true

const missing = computed(() => result.value?.missing_sources.map(key => sources[key]).join('、'))
useStatusMessage(() => missing.value ? `部分日志无法读取：${missing.value}` : '', 'warning', { duration: 0 })
const coverage = computed(() => {
  const earliest = result.value?.coverage_from
  if (!earliest || Date.parse(earliest) <= Date.parse(applied.value.from)) return ''
  return `最早可查日志为 ${formatTime(earliest)}`
})
function formatTime(value: string) {
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}
async function load() {
  queryController?.abort()
  const controller = new AbortController()
  queryController = controller
  loading.value = true
  queryFailed.value = false
  try {
    const data = await diagnosticsApi.events({ ...applied.value, page: page.value, pageSize: pageSize.value }, controller.signal)
    if (controller.signal.aborted || !alive) return
    const last = Math.max(1, Math.ceil(data.total / pageSize.value))
    if (page.value > last) {
      page.value = last
      await load()
      return
    }
    result.value = data
  } catch (error) {
    if (!controller.signal.aborted && alive) {
      result.value = undefined
      queryFailed.value = true
      const message = error instanceof ApiError && error.status === 404
        ? '当前本地服务未提供系统日志'
        : '日志暂时无法读取'
      showRequestFailure(error, message)
    }
  } finally {
    if (!controller.signal.aborted && alive) loading.value = false
  }
}
function search() {
  const selected = timeRange.resolve()
  if (!selected) return
  applied.value = { ...selected, source: source.value, level: level.value }
  filtered.value = preset.value !== 'day' || Boolean(source.value || level.value)
  page.value = 1
  void load()
}
function reset() {
  timeRange.reset()
  source.value = level.value = ''
  search()
}
onMounted(load)
onUnmounted(() => {
  alive = false
  queryController?.abort()
})
</script>

<template>
  <div class="log-panel">
    <section class="client-pane logs-pane" aria-label="日志列表">
      <ElForm class="admin-records-filters" label-position="top" novalidate @submit.prevent="search">
        <LogTimeRangeFields :range="timeRange" :applied="applied" />
        <ElFormItem label="来源">
          <AppSelect v-model="source" aria-label="来源" :empty-values="[null, undefined]">
            <ElOption label="全部来源" value="" />
            <ElOption v-for="(label, value) in sources" :key="value" :label="label" :value="value" />
          </AppSelect>
        </ElFormItem>
        <ElFormItem label="级别">
          <AppSelect v-model="level" aria-label="级别" :empty-values="[null, undefined]">
            <ElOption label="全部级别" value="" />
            <ElOption v-for="(label, value) in levels" :key="value" :label="label" :value="value" />
          </AppSelect>
        </ElFormItem>
        <div class="admin-records-actions">
          <AppButton appearance="outline" native-type="submit" :disabled="loading">查询</AppButton>
          <AppButton appearance="outline" native-type="button" :disabled="loading" @click="reset">重置</AppButton>
          <AppButton appearance="primary" native-type="button" :loading="exporting" :aria-busy="exporting" @click="exportBundle(timeRange.resolve)">
            <template #icon><AppIcon name="download" /></template>导出诊断包
          </AppButton>
        </div>
      </ElForm>
      <p v-if="rangeError" class="logs-feedback form-error" role="alert">{{ rangeError }}</p>
      <p v-if="coverage && !loading" class="logs-feedback">{{ coverage }}</p>
      <AppTable appearance="workstation" :data="result?.items ?? []" :loading="loading" :filtered="filtered" pagination
        :page="page" :page-size="pageSize" :total="result?.total ?? 0"
        @update:page="page = $event; load()" @update:page-size="pageSize = $event; page = 1; load()">
        <template v-if="queryFailed" #empty><span /></template>
        <ElTableColumn label="发生时间" min-width="166"><template #default="{ row }">{{ formatTime(row.occurred_at) }}</template></ElTableColumn>
        <ElTableColumn label="级别" width="86"><template #default="{ row }">
          <ElTag :type="row.level === 'error' ? 'danger' : row.level === 'warning' ? 'warning' : 'info'">{{ levels[row.level as LogLevel] }}</ElTag>
        </template></ElTableColumn>
        <ElTableColumn label="来源" width="102"><template #default="{ row }">{{ sources[row.source as LogSource] }}</template></ElTableColumn>
        <ElTableColumn label="事件" min-width="172" prop="summary" show-overflow-tooltip />
        <ElTableColumn label="操作" class-name="table-actions" width="84"><template #default="{ row }">
          <AppButton v-if="row.save_result" native-type="button" text class="table-action" @click="details = row as DiagnosticEvent">详情</AppButton>
        </template></ElTableColumn>
      </AppTable>
    </section>
    <AppDialog v-if="details" title="日志详情" @close="details = undefined">
      <template #content>
        <ElDescriptions :column="1">
          <ElDescriptionsItem label="事件">{{ details.summary }}</ElDescriptionsItem>
          <ElDescriptionsItem label="发生时间">{{ formatTime(details.occurred_at) }}</ElDescriptionsItem>
          <ElDescriptionsItem v-if="details.save_result" label="保存结果">{{ outcomes[details.save_result] }}</ElDescriptionsItem>
        </ElDescriptions>
      </template>
    </AppDialog>
  </div>
</template>

<style scoped>
.logs-pane { flex: 1; min-height: calc(var(--eeg-space-64) * 5); }
</style>
