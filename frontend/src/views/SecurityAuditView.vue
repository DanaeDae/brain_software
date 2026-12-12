<script setup lang="ts">
import AppInput from '../components/common/AppInput.vue'
import { onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { showRequestFailure } from '../app/requestFeedback'
import { AppMessage, useStatusMessage } from '../components/common/AppMessage'
import { auditApi, type AuditEvent, type AuditFilters, type AuditPage } from '../api/audit'
import { actions, actor, results, source } from '../components/busi/admin/parts/auditLogLabels'
import LogTimeRangeFields from '../components/busi/admin/parts/LogTimeRangeFields.vue'
import { recentLogRange, useLogTimeRange, type LogTimeRange } from '../components/busi/admin/parts/useLogTimeRange'
import AppDialog from '../components/common/AppDialog.vue'
import AppButton from '../components/common/AppButton.vue'
import AppSelect from '../components/common/AppSelect.vue'
import AppTable from '../components/common/AppTable.vue'
import { currentUser } from '../stores/auth'

const objectTypes: Record<string, string> = { account: '账号', patient: '患者', record: '检查',
  export: '导出任务', acquisition: '采集会话', device: '采集盒', integration: '三方服务', application: '对接应用', audit: '审计记录' }
const draft = reactive<AuditFilters>({})
const timeRange = useLogTimeRange()
const { preset, error: rangeError } = timeRange
const applied = ref<AuditFilters & LogTimeRange>(recentLogRange())
const filtered = ref(false)
const page = ref(1), pageSize = ref(20)
const data = ref<AuditPage>()
const busy = ref(false), loadFailed = ref(false)
useStatusMessage(() => data.value && (data.value.status.state !== 'ready' || data.value.status.missing_count)
  ? '当前审计记录可能不完整，请查看消息中心' : '', 'warning', { duration: 0 })
const detail = ref<AuditEvent>(), exportOpen = ref(false), exporting = ref(false), verifying = ref(false)
let alive = true
let query: AbortController | undefined
let download: AbortController | undefined
const time = (value: string) => new Date(value).toLocaleString('zh-CN', { hour12: false })
const object = (event: AuditEvent) => [objectTypes[event.object_type], event.object_id].filter(Boolean).join(' ')

async function load() {
  query?.abort()
  const controller = new AbortController()
  query = controller
  busy.value = true
  loadFailed.value = false
  try {
    const result = await auditApi.events(applied.value, page.value, pageSize.value, controller.signal)
    if (!controller.signal.aborted) data.value = result
  } catch (cause) {
    if (!controller.signal.aborted) {
      data.value = undefined
      loadFailed.value = true
      showRequestFailure(cause, '审计记录暂时无法读取', 'warning')
    }
  } finally { if (!controller.signal.aborted) busy.value = false }
}

function search() {
  const selected = timeRange.resolve()
  if (!selected) return
  const selectedSource = draft.source?.trim()
  const filters = { ...draft, source: selectedSource === '本机' ? 'local' : selectedSource }
  applied.value = { ...filters, ...selected }
  filtered.value = preset.value !== 'day' || Object.values(filters).some(Boolean)
  page.value = 1
  void load()
}

function reset() {
  for (const key of Object.keys(draft) as (keyof AuditFilters)[]) delete draft[key]
  timeRange.reset()
  search()
}

async function verify() {
  verifying.value = true
  try {
    const { healthy } = await auditApi.verify()
    if (alive) AppMessage(healthy ? 'success' : 'warning', healthy ? '审计记录完整性校验通过' : '审计记录完整性异常')
  } catch (cause) {
    if (alive) showRequestFailure(cause, '暂时无法完成完整性校验', 'warning')
  }
  finally { verifying.value = false }
}

async function save() {
  exporting.value = true
  download = new AbortController()
  try {
    const blob = await auditApi.export(applied.value, AbortSignal.any([download.signal, AbortSignal.timeout(30000)]))
    if (download.signal.aborted) return
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = 'eeg-audit.csv'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
    exportOpen.value = false
  } catch (cause) {
    if (!download.signal.aborted) showRequestFailure(cause, cause instanceof Error ? cause.message : '审计记录暂时无法导出', 'warning')
  } finally { exporting.value = false }
}

function clear() { query?.abort(); download?.abort(); data.value = undefined; detail.value = undefined }
watch(currentUser, user => { if (user?.role !== 'admin') clear() })
onMounted(load)
onUnmounted(() => { alive = false; clear() })
</script>

<template>
  <div class="log-panel">
    <section class="client-pane" aria-label="安全审计记录">
      <ElForm class="admin-records-filters" label-position="top" novalidate @submit.prevent="search">
        <LogTimeRangeFields :range="timeRange" :applied="applied" />
        <ElFormItem label="操作者"><AppInput v-model="draft.actor" aria-label="操作者" maxlength="64" /></ElFormItem>
        <ElFormItem label="来源"><AppInput v-model="draft.source" aria-label="来源" placeholder="本机或 IP 地址" maxlength="64" /></ElFormItem>
        <ElFormItem label="动作"><AppSelect v-model="draft.action" clearable aria-label="动作">
          <ElOption v-for="(label, value) in actions" :key="value" :label="label" :value="value" />
        </AppSelect></ElFormItem>
        <ElFormItem label="对象编号"><AppInput v-model="draft.object_id" aria-label="对象编号" maxlength="64" /></ElFormItem>
        <ElFormItem label="结果"><AppSelect v-model="draft.result" clearable aria-label="结果">
          <ElOption v-for="(label, value) in results" :key="value" :label="label" :value="value" />
        </AppSelect></ElFormItem>
        <div class="admin-records-actions">
          <AppButton appearance="outline" native-type="submit" :disabled="busy">查询</AppButton>
          <AppButton appearance="outline" native-type="button" :disabled="busy" @click="reset">重置</AppButton>
          <AppButton appearance="outline" native-type="button" :loading="verifying" @click="verify">核验记录</AppButton>
          <AppButton appearance="primary" native-type="button" :disabled="busy || !data?.total" @click="exportOpen = true">导出审计记录</AppButton>
        </div>
      </ElForm>
      <p v-if="rangeError" class="logs-feedback form-error" role="alert">{{ rangeError }}</p>
      <AppTable appearance="workstation" :data="data?.items ?? []" :loading="busy" pagination :page="page" :page-size="pageSize"
        :filtered="filtered"
        :total="data?.total ?? 0" @update:page="page = $event; load()" @update:page-size="pageSize = $event; page = 1; load()">
        <template v-if="loadFailed" #empty><span /></template>
        <ElTableColumn label="时间" min-width="164"><template #default="{ row }">{{ time(row.occurred_at) }}</template></ElTableColumn>
        <ElTableColumn label="操作者" min-width="110"><template #default="{ row }">{{ actor(row as AuditEvent) }}</template></ElTableColumn>
        <ElTableColumn label="来源" min-width="106"><template #default="{ row }">{{ source(row.source) }}</template></ElTableColumn>
        <ElTableColumn label="动作" min-width="130"><template #default="{ row }">{{ actions[row.action] ?? '其他操作' }}</template></ElTableColumn>
        <ElTableColumn label="对象" min-width="142" show-overflow-tooltip><template #default="{ row }">{{ object(row as AuditEvent) || '—' }}</template></ElTableColumn>
        <ElTableColumn label="结果" min-width="96"><template #default="{ row }">{{ results[row.result] ?? '结果未确认' }}</template></ElTableColumn>
        <ElTableColumn label="操作" class-name="table-actions" width="80"><template #default="{ row }"><AppButton native-type="button" text class="table-action" @click="detail = row as AuditEvent">详情</AppButton></template></ElTableColumn>
      </AppTable>
    </section>
    <AppDialog v-if="detail" title="审计详情" @close="detail = undefined">
      <template #content><ElDescriptions :column="1">
        <ElDescriptionsItem label="时间">{{ time(detail.occurred_at) }}</ElDescriptionsItem>
        <ElDescriptionsItem label="操作者">{{ actor(detail) }}</ElDescriptionsItem>
        <ElDescriptionsItem label="来源">{{ source(detail.source) }}</ElDescriptionsItem>
        <ElDescriptionsItem label="动作">{{ actions[detail.action] ?? '其他操作' }}</ElDescriptionsItem>
        <ElDescriptionsItem label="对象">{{ object(detail) || '—' }}</ElDescriptionsItem>
        <ElDescriptionsItem label="结果">{{ results[detail.result] ?? '结果未确认' }}</ElDescriptionsItem>
      </ElDescriptions></template>
    </AppDialog>
    <AppDialog v-if="exportOpen" class="admin-action-surface" title="导出审计记录" :busy="exporting" @close="exportOpen = false">
      <template #content>
        <p>按当前已查询条件导出，列表共 {{ data?.total ?? 0 }} 条。请将文件保存到受控位置。</p>
      </template>
      <template #footer><AppButton class="client-button" native-type="button" :disabled="exporting" @click="exportOpen = false">取消</AppButton>
        <AppButton class="client-button accent" native-type="button" :loading="exporting" @click="save">导出 CSV</AppButton></template>
    </AppDialog>
  </div>
</template>
