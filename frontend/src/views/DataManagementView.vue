<script setup lang="ts">
import AppButton from '../components/common/AppButton.vue'
import AppInput from '../components/common/AppInput.vue'
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiError, getSessionGeneration, isSessionGenerationCurrent } from '../api/client'
import { showRequestFailure } from '../app/requestFeedback'
import { formatDateTime } from '../components/busi/patients/format'
import { AppMessage } from '../components/common/AppMessage'
import { patientsApi } from '../api/patients'
import type { Examination, RecordFilters } from '../types/patients'
import AppDialog from '../components/common/AppDialog.vue'
import AppIcon from '../components/common/AppIcon.vue'
import AppDateRange from '../components/common/AppDateRange.vue'
import AppTable from '../components/common/AppTable.vue'
import RecordExportDialog from '../components/busi/records/RecordExportDialog.vue'
import SpectralReportDialog from '../components/busi/reports/SpectralReportDialog.vue'
import WorkstationHeader from '../components/busi/workstation/WorkstationHeader.vue'
import WorkstationBrand from '../components/busi/workstation/WorkstationBrand.vue'
import AccountMenu from '../components/busi/workstation/AccountMenu.vue'
import SettingsDialog from '../components/busi/settings/SettingsDialog.vue'
import { signOut } from '../stores/auth'
import { toggleWorkstationNav, workstationNavCollapsed, workstationNavToggleLabel } from '../stores/workstationNavigation'
import { windows } from '../platform/windows.js'
import '../assets/workstation.css'
const invalidDates = reactive(new Set<string>())
function validity(key: string, valid: boolean) { if (valid) invalidDates.delete(key); else invalidDates.add(key) }
const exportRecords = ref<Examination[] | null>(null)
const selectedIds = ref<number[]>([])
const router=useRouter(); const busy=ref(false)
const route = useRoute()
const playbackOpen = computed(() => route.name === 'record-playback')
const settingsTab = ref<'system' | 'acquisition' | null>(null)
function openSettings(tab: 'system' | 'acquisition') {
  if (!busy.value) settingsTab.value = tab
}
function emptyRecordFilters(): RecordFilters {
  return { keyword: '', patient_id: '', patient_name: '', eeg_number: '', device_name: '', recorded_from: '', recorded_to: '' }
}
const filters = ref<RecordFilters>(emptyRecordFilters())
const appliedFilters = ref<RecordFilters>(emptyRecordFilters())
const dateRangeKey = ref(0)
const rows = ref<Examination[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const loading = ref(false)
const error = ref('')
const reportRecord = ref<Examination | null>(null)
const pendingDelete = ref<Examination[]>([])
const deleting = ref(false)
function isInternalRecord(record: Examination) { return record.source_type === 'synthetic' || record.source_type === 'ab32_test' }
function canPlayback(value: unknown) {
  const row = value as Examination
  return Boolean(row.patient_id && row.available && isInternalRecord(row)) && !loading.value && !deleting.value
}
function openPlayback(value: unknown) {
  const row = value as Examination
  if (canPlayback(row) && row.patient_id) {
    void router.push({ name: 'record-playback', params: { patientId: row.patient_id, recordId: row.id } })
  }
}
function openReport(row: unknown) { if (canPlayback(row)) reportRecord.value = row as Examination }
const selectedRecords = computed(() => rows.value.filter(record => selectedIds.value.includes(record.id)))
const allSelected = computed(() => rows.value.length > 0 && selectedRecords.value.length === rows.value.length)
const partialSelected = computed(() => selectedRecords.value.length > 0 && !allSelected.value)
const deleteEnabled = computed(() => !loading.value && !deleting.value &&
  selectedRecords.value.length > 0 && selectedRecords.value.every(record => record.patient_id))
const deleteMessage = computed(() => pendingDelete.value.length === 1
  ? `确定删除检查「${pendingDelete.value[0].eeg_number}」吗？`
  : `确定删除选中的 ${pendingDelete.value.length} 条检查记录吗？`)
const selectionCount = computed(() => selectedRecords.value.length ? `（${selectedRecords.value.length}）` : '')
const selectionDescription = computed(() => selectedRecords.value.length ? `已选 ${selectedRecords.value.length} 条检查` : undefined)
const exportEnabled = computed(() => !loading.value && !deleting.value && selectedRecords.value.length > 0 && selectedRecords.value.every(record => record.patient_id && record.available && isInternalRecord(record)))
function toggleRecord(value: unknown) {
  const row = value as Examination
  if (loading.value || deleting.value) return
  selectedIds.value = selectedIds.value.includes(row.id) ? selectedIds.value.filter(id => id !== row.id) : [...selectedIds.value, row.id]
}
function toggleAllRecords() { if (!loading.value && !deleting.value) selectedIds.value = allSelected.value ? [] : rows.value.map(record => record.id) }
const recordRowClass = ({ row }: { row: Examination }) => selectedIds.value.includes(row.id) ? 'selected' : ''
function selectRecordsForDeletion() { if (deleteEnabled.value) pendingDelete.value = [...selectedRecords.value] }
function exportSelected() { if (exportEnabled.value) exportRecords.value = [...selectedRecords.value] }
const rangeError = computed(() => filters.value.recorded_from && filters.value.recorded_to && filters.value.recorded_from > filters.value.recorded_to ? '开始日期不能晚于结束日期' : '')
const invalidFilters = computed(() => invalidDates.size > 0 || Boolean(rangeError.value))
const draftFilters = computed(() => {
  const term = filters.value.keyword?.trim() || ''
  const isExaminationNumber = /^(?:\d+|EX-[\d-]*)$/i.test(term)
  return { ...filters.value, keyword: isExaminationNumber ? '' : term, eeg_number: isExaminationNumber ? term : '' }
})
const filtersChanged = computed(() => {
  const draft = draftFilters.value
  return draft.keyword !== appliedFilters.value.keyword || draft.eeg_number !== appliedFilters.value.eeg_number ||
    draft.recorded_from !== appliedFilters.value.recorded_from || draft.recorded_to !== appliedFilters.value.recorded_to
})
const canQuery = computed(() => filtersChanged.value && !invalidFilters.value && !loading.value &&
  !deleting.value && !pendingDelete.value.length && !exportRecords.value)
let queryTimer: ReturnType<typeof setTimeout> | undefined
watch([draftFilters, canQuery], () => {
  clearTimeout(queryTimer)
  if (canQuery.value) queryTimer = setTimeout(query, 300)
})
let disposed = false
onUnmounted(() => { disposed = true; clearTimeout(queryTimer) })
async function load(next = 1, query: RecordFilters = appliedFilters.value, refreshWarning?: string) {
  if (loading.value) return false
  loading.value = true
  selectedIds.value = []
  error.value = ''
  try {
    let result = await patientsApi.allRecords(query, next, pageSize.value)
    const lastPage = Math.max(1, Math.ceil(result.total / pageSize.value))
    if (!disposed && next > lastPage) {
      result = await patientsApi.allRecords(query, lastPage, pageSize.value)
    }
    if (disposed) return false
    rows.value = result.items
    total.value = result.total
    page.value = result.page
    return true
  } catch (cause) {
    if (disposed) return false
    if (cause instanceof ApiError && cause.status === 401) { await router.replace('/login'); return false }
    const message = refreshWarning ?? (cause instanceof Error ? cause.message : '检查记录暂不可用，请重试。')
    error.value = showRequestFailure(cause, message, refreshWarning ? 'warning' : 'error')
    return false
  } finally { if (!disposed) loading.value = false }
}
async function confirmDelete() {
  if (!pendingDelete.value.length || deleting.value) return
  const targets = pendingDelete.value
  const requestSession = getSessionGeneration()
  const active = () => !disposed && isSessionGenerationCurrent(requestSession)
  let deleted = 0
  deleting.value = true
  try {
    for (const record of targets) {
      await patientsApi.removeRecord(record.patient_id!, record.id)
      if (!active()) return
      deleted++
      pendingDelete.value = pendingDelete.value.slice(1)
      selectedIds.value = selectedIds.value.filter(id => id !== record.id)
      rows.value = rows.value.filter(item => item.id !== record.id)
      total.value = Math.max(0, total.value - 1)
    }
    const refreshed = await load(page.value, appliedFilters.value, '检查已删除，列表刷新失败，请重试加载。')
    if (!active()) return
    if (refreshed) AppMessage('success', deleted === 1 ? '检查已删除' : `已删除 ${deleted} 条检查记录`)
  } catch (cause) {
    if (!active()) return
    if (cause instanceof ApiError && cause.status === 401) { await router.replace('/login'); return }
    const message = cause instanceof Error ? cause.message : '检查删除失败，请重试'
    showRequestFailure(cause, deleted ? `已删除 ${deleted} 条检查记录。剩余记录：${message}` : message,
      cause instanceof ApiError && cause.status === 0 ? 'warning' : 'error')
  } finally {
    deleting.value = false
  }
}
function setPage(next: number) {
  if (!invalidFilters.value) void load(next)
}
function setPageSize(size: number) {
  if (invalidFilters.value || loading.value) return
  pageSize.value = size
  void load(1)
}
function query() {
  clearTimeout(queryTimer)
  if (!canQuery.value) return
  appliedFilters.value = draftFilters.value
  void load(1)
}
function resetFilters() {
  clearTimeout(queryTimer)
  filters.value = emptyRecordFilters()
  appliedFilters.value = emptyRecordFilters()
  invalidDates.clear()
  // Remount the pickers to clear uncommitted date text even when their models are already empty.
  dateRangeKey.value++
  void load(1)
}
async function toggleNav(){const state=windows.getState();if(state.available&&!state.busy){try{await windows.toggleMaximize()}catch{AppMessage('error', '窗口操作失败，请重试')}}}
async function logout(){if(busy.value)return;busy.value=true;try{await signOut();await router.replace('/login')}catch(error){showRequestFailure(error, '退出登录失败，请重试')}finally{busy.value=false}}
onMounted(()=>void load())
</script>
<template>
  <div class="client-workstation"><div class="workstation-shell">
    <nav v-if="!playbackOpen" class="workstation-nav" :class="{ 'workstation-nav--collapsed': workstationNavCollapsed }" aria-label="工作站导航" @dblclick.self="toggleNav">
      <WorkstationBrand />
      <ElMenu id="workstation-business-navigation" class="workstation-menu" default-active="data"
        aria-label="业务导航" :collapse="workstationNavCollapsed" :collapse-transition="false">
        <ElMenuItem index="acquisition" class="nav-entry" aria-label="数据采集" @click="router.push('/workstation')">
          <AppIcon name="nav-acquisition" /><template #title><span>数据采集</span></template>
        </ElMenuItem>
        <ElMenuItem index="data" class="nav-entry" aria-label="数据管理" aria-current="page">
          <AppIcon name="nav-data-management" /><template #title><span>数据管理</span></template>
        </ElMenuItem>
      </ElMenu>
      <ElTooltip :content="workstationNavToggleLabel" :trigger="['hover', 'focus']" :trigger-keys="[]" placement="right" popper-class="button-tooltip">
        <div class="nav-collapse-control">
          <ElButton class="window-control nav-collapse-toggle" native-type="button" :aria-label="workstationNavToggleLabel"
            :aria-expanded="!workstationNavCollapsed" aria-controls="workstation-business-navigation" @click="toggleWorkstationNav">
            <AppIcon :name="workstationNavCollapsed ? 'nav-expand' : 'nav-collapse'" />
          </ElButton>
        </div>
      </ElTooltip>
    </nav>
    <div class="workstation-shell-content"><WorkstationHeader show-acquisition-box show-system-settings :settings-disabled="busy"
      @acquisition-settings="openSettings('acquisition')" @system-settings="openSettings('system')">
      <template #account><AccountMenu :busy="busy" @logout="logout" /></template>
    </WorkstationHeader>
    <RouterView v-if="playbackOpen" :key="route.path" />
    <main v-show="!playbackOpen" class="data-management">
      <section class="client-pane data-filters" role="search" aria-label="历史检查筛选">
        <ElForm @submit.prevent="query">
          <div class="data-search-fields">
            <div class="data-filter-inputs">
              <AppInput id="record-keyword" v-model="filters.keyword" class="data-keyword" type="search"
                aria-label="检查号或患者姓名" placeholder="搜索检查号或患者姓名" :maxlength="64" :disabled="deleting">
                <template #prefix><AppIcon name="search" /></template>
              </AppInput>
              <AppDateRange :key="dateRangeKey" v-model:start="filters.recorded_from" v-model:end="filters.recorded_to"
                :disabled="deleting" :clearable="false"
                @start-validity="validity('from', $event)" @end-validity="validity('to', $event)" />
              <AppButton class="filter-reset-button" link type="primary" native-type="button"
                :disabled="loading || deleting" @click="resetFilters">
                <template #icon><AppIcon name="filter-reset" /></template>
                重置
              </AppButton>
            </div>
            <div class="data-records-actions">
              <AppButton appearance="outline" native-type="button" aria-label="删除记录" :aria-description="selectionDescription"
                aria-haspopup="dialog" :disabled="!deleteEnabled" @click="selectRecordsForDeletion">
                删除记录{{ selectionCount }}
              </AppButton>
              <AppButton appearance="primary" native-type="button" aria-label="导出" :aria-description="selectionDescription"
                aria-haspopup="dialog" :disabled="!exportEnabled" @click="exportSelected">
                <template #icon><AppIcon name="record-export" /></template>
                导出{{ selectionCount }}
              </AppButton>
            </div>
          </div>
          <p v-if="rangeError" class="data-range-error" role="alert">{{ rangeError }}</p>
        </ElForm>
      </section>
      <section class="client-pane data-records" role="region" aria-label="历史检查">
        <div class="data-records-heading"><h2>历史检查</h2></div>
        <AppTable appearance="workstation" :data="rows" :loading="loading" loading-text="正在加载检查记录…" row-key="id" :row-class-name="recordRowClass" @row-click="toggleRecord"
          :filtered="Object.values(appliedFilters).some(Boolean)" pagination :page="page" :page-size="pageSize" :total="total" :disabled="invalidFilters" @update:page="setPage" @update:page-size="setPageSize">
          <ElTableColumn :width="48" class-name="checkbox-cell">
            <template #header><ElCheckbox aria-label="选择本页全部检查" :model-value="allSelected" :indeterminate="partialSelected" :disabled="loading || deleting || !rows.length" @change="toggleAllRecords" /></template>
            <template #default="{ row }"><span class="table-checkbox-control" @click.stop @keydown.stop><ElCheckbox :aria-label="`选择检查 ${row.eeg_number}`" :model-value="selectedIds.includes(row.id)" :disabled="loading || deleting" @change="toggleRecord(row)" /></span></template>
          </ElTableColumn>
          <ElTableColumn type="index" label="序号" class-name="table-index" :index="(index: number) => (page - 1) * pageSize + index + 1" :width="40" />
          <ElTableColumn prop="eeg_number" label="检查号" :min-width="180" show-overflow-tooltip />
          <ElTableColumn prop="patient_name" label="姓名" :min-width="110" show-overflow-tooltip />
          <ElTableColumn label="检查开始时间" :min-width="168"><template #default="{ row }">{{ formatDateTime(row.recorded_at) }}</template></ElTableColumn>
          <ElTableColumn label="检查结束时间" :min-width="168"><template #default="{ row }">{{ formatDateTime(row.ended_at ?? row.recorded_at + row.duration_seconds) }}</template></ElTableColumn>
          <ElTableColumn label="时长（分）" :min-width="112"><template #default="{ row }">{{ (row.duration_seconds / 60).toFixed(1) }}</template></ElTableColumn>
          <ElTableColumn label="采样率" :min-width="100"><template #default="{ row }">{{ row.sample_rate }} Hz</template></ElTableColumn>
          <ElTableColumn prop="channel_count" label="通道数" :min-width="80" />
          <ElTableColumn label="操作" class-name="table-actions" :width="152" fixed="right">
            <template #default="{ row }">
              <span class="table-row-actions record-row-actions" @click.stop @keydown.stop>
                <AppButton native-type="button" link type="primary" :disabled="!canPlayback(row)" @click="openPlayback(row)">
                  <template #icon><AppIcon name="record-playback" /></template>
                  回放
                </AppButton>
                <AppButton native-type="button" link type="primary" :disabled="!canPlayback(row)" aria-haspopup="dialog" @click="openReport(row)">
                  <template #icon><AppIcon name="record-report" /></template>
                  报告
                </AppButton>
              </span>
            </template>
          </ElTableColumn>
          <template v-if="error" #empty><span /></template>
        </AppTable>
      </section>
    </main></div>
  </div><SettingsDialog v-if="settingsTab" :initial-tab="settingsTab" :account-busy="busy" @logout="logout" @close="settingsTab = null" /></div>
  <RecordExportDialog v-if="exportRecords" :records="exportRecords" @close="exportRecords = null" />
  <SpectralReportDialog v-if="reportRecord?.patient_id" :patient-id="reportRecord.patient_id"
    :record-id="reportRecord.id" @close="reportRecord = null" />
  <AppDialog v-if="pendingDelete.length" title="删除检查"
    width="var(--eeg-dialog-confirmation)" height="var(--eeg-dialog-confirmation-height)"
    :message="deleteMessage" :busy="deleting" @close="pendingDelete = []">
    <template #footer>
      <AppButton native-type="button" :disabled="deleting" @click="pendingDelete = []">取消</AppButton>
      <AppButton native-type="button" type="danger" class="danger" :disabled="deleting" @click="confirmDelete">
        {{ deleting ? '正在删除…' : '删除' }}
      </AppButton>
    </template>
  </AppDialog>
</template>

<style scoped>
.data-management { display: flex; flex-direction: column; gap: 0; min-height: 0; padding: 0 var(--eeg-space-section) var(--eeg-space-section); background: var(--eeg-color-surface); border-top-left-radius: 20px; overflow: auto; }
.data-management .data-filters { min-height: 0; padding: var(--eeg-space-section) 0 0; border-radius: 0; background: transparent; box-shadow: none; overflow: visible; }
.data-search-fields { display: flex; flex-wrap: wrap; align-items: flex-start; justify-content: space-between; gap: var(--eeg-space-12); }
.data-filter-inputs { display: flex; flex-wrap: wrap; align-items: flex-start; gap: var(--eeg-space-12); min-width: 0; }
.data-keyword { width: var(--eeg-layout-mastergo-search); max-width: 100%; }
.data-keyword :deep(.el-input__wrapper) { padding-inline: var(--eeg-space-12); }
.data-keyword :deep(.el-input__wrapper:not(:hover, .is-focus)) { box-shadow: none; }
.data-keyword :deep(.el-input__inner::placeholder) { color: var(--eeg-color-text-placeholder); }
.data-keyword :deep(.el-input__prefix-inner .app-icon) {
  width: calc(var(--eeg-space-12) + 1px);
  height: calc(var(--eeg-space-12) + 1px);
  color: var(--eeg-color-text-strong);
}
.data-keyword :deep(input::-webkit-search-cancel-button) { display: none; }
.data-records-actions { display: flex; flex-wrap: wrap; gap: var(--eeg-space-8); margin-inline-start: auto; }
.data-range-error { margin: var(--eeg-space-8) 0 0; font-size: var(--eeg-font-body-size); color: var(--eeg-color-error); }
.data-management .data-records { display: flex; flex-direction: column; flex: 1; min-height: calc(var(--eeg-space-80) * 4); padding: var(--eeg-space-24) 0 0; border-radius: 0; background: transparent; box-shadow: none; }
.data-records-heading { display: none; }
.record-row-actions.table-row-actions { gap: var(--eeg-space-16); }
.record-row-actions :deep(.el-button) {
  margin: 0;
  padding: 0;
  line-height: var(--eeg-font-control-line);
  font-family: "Microsoft YaHei UI", var(--eeg-font-family);
}
.record-row-actions :deep(.el-icon) { width: var(--eeg-icon-small); height: var(--eeg-icon-small); }
.record-row-actions :deep(.el-icon + span) { margin-inline-start: var(--eeg-space-4); }
@media (max-width: 639px) {
  .data-management .data-filters, .data-management .data-records { padding: var(--eeg-space-panel) 0 0; }
  .data-keyword { width: 100%; }
}
</style>
