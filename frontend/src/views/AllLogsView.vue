<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { diagnosticsApi, type MergedLogPage } from '../api/diagnostics'
import { showRequestFailure } from '../app/requestFeedback'
import { actions, actor, results, source } from '../components/busi/admin/parts/auditLogLabels'
import LogTimeRangeFields from '../components/busi/admin/parts/LogTimeRangeFields.vue'
import { logLevels, logSources, useLogBundleExport } from '../components/busi/admin/parts/useLogBundleExport'
import { recentLogRange, useLogTimeRange } from '../components/busi/admin/parts/useLogTimeRange'
import AppButton from '../components/common/AppButton.vue'
import AppIcon from '../components/common/AppIcon.vue'
import AppTable from '../components/common/AppTable.vue'

const timeRange = useLogTimeRange()
const { preset, error: rangeError } = timeRange
const { exporting, exportBundle } = useLogBundleExport('all')
const applied = ref(recentLogRange())
const filtered = ref(false)
const result = ref<MergedLogPage>()
const page = ref(1), pageSize = ref(20)
const loading = ref(false), queryFailed = ref(false)
let pending: AbortController | undefined

const rows = computed(() => result.value?.items.map(log => ({
  time: new Date(log.event.occurred_at).toLocaleString('zh-CN', { hour12: false }),
  ...(log.kind === 'behavior' ? {
    kind: '行为日志',
    source: source(log.event.source),
    actor: actor(log.event),
    event: actions[log.event.action] ?? '其他操作',
    status: results[log.event.result] ?? '结果未确认',
  } : {
    kind: '系统日志',
    source: logSources[log.event.source],
    actor: '—',
    event: log.event.summary,
    status: logLevels[log.event.level],
  }),
})) ?? [])
const coverageWarning = computed(() => {
  const warnings = []
  if (result.value?.missing_sources.length) {
    warnings.push(`部分系统日志无法读取：${result.value.missing_sources.map(key => logSources[key]).join('、')}`)
  }
  if (result.value?.audit_incomplete) warnings.push('部分行为日志可能缺失')
  return warnings.join('。')
})

async function load() {
  pending?.abort()
  const controller = new AbortController()
  pending = controller
  loading.value = true
  queryFailed.value = false
  try {
    const data = await diagnosticsApi.allEvents(applied.value, page.value, pageSize.value, controller.signal)
    if (controller.signal.aborted) return
    const last = Math.max(1, Math.ceil(data.total / pageSize.value))
    if (page.value > last) {
      page.value = last
      await load()
      return
    }
    result.value = data
  } catch (error) {
    if (controller.signal.aborted) return
    result.value = undefined
    queryFailed.value = true
    showRequestFailure(error, '日志暂时无法读取')
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}

function search() {
  const selected = timeRange.resolve()
  if (!selected) return
  applied.value = selected
  filtered.value = preset.value !== 'day'
  page.value = 1
  void load()
}

function reset() {
  timeRange.reset()
  search()
}

onMounted(load)
onUnmounted(() => pending?.abort())
</script>

<template>
  <div class="log-panel">
    <section class="client-pane" aria-label="全部日志">
      <ElForm class="admin-records-filters" label-position="top" novalidate @submit.prevent="search">
        <LogTimeRangeFields :range="timeRange" :applied="applied" />
        <div class="admin-records-actions">
          <AppButton appearance="outline" native-type="submit" :disabled="loading">查询</AppButton>
          <AppButton appearance="outline" native-type="button" :disabled="loading" @click="reset">重置</AppButton>
          <AppButton appearance="primary" native-type="button" :loading="exporting"
            :aria-busy="exporting" @click="exportBundle(timeRange.resolve)">
            <template #icon><AppIcon name="download" /></template>导出全部日志
          </AppButton>
        </div>
      </ElForm>
      <p v-if="rangeError" class="logs-feedback form-error" role="alert">{{ rangeError }}</p>
      <p v-if="coverageWarning && !loading" class="logs-feedback" role="status">{{ coverageWarning }}</p>
      <AppTable appearance="workstation" :data="rows" :loading="loading" :filtered="filtered" pagination
        :page="page" :page-size="pageSize" :total="result?.total ?? 0"
        @update:page="page = $event; load()" @update:page-size="pageSize = $event; page = 1; load()">
        <template v-if="queryFailed" #empty><span /></template>
        <ElTableColumn label="时间" min-width="166" prop="time" />
        <ElTableColumn label="类型" width="100" prop="kind" />
        <ElTableColumn label="来源" min-width="102" prop="source" show-overflow-tooltip />
        <ElTableColumn label="操作者" min-width="110" prop="actor" show-overflow-tooltip />
        <ElTableColumn label="事件" min-width="172" prop="event" show-overflow-tooltip />
        <ElTableColumn label="级别或结果" width="120" prop="status" />
      </AppTable>
    </section>
  </div>
</template>
