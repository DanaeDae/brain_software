<script setup lang="ts">
import AppInput from '../components/common/AppInput.vue'
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, shallowRef, watch } from 'vue'
import { Warning } from '@element-plus/icons-vue'
import { ElIcon, type SelectProps } from 'element-plus'
import { useRoute, useRouter } from 'vue-router'
import { showRequestFailure } from '../app/requestFeedback'
import { acquisitionApi } from '../api/acquisition'
import { AppMessage } from '../components/common/AppMessage'
import AppButton from '../components/common/AppButton.vue'
import AppDialog from '../components/common/AppDialog.vue'
import AppIcon from '../components/common/AppIcon.vue'
import AppSelect from '../components/common/AppSelect.vue'
import WorkstationHeader from '../components/busi/workstation/WorkstationHeader.vue'
import WorkstationBrand from '../components/busi/workstation/WorkstationBrand.vue'
import AccountMenu from '../components/busi/workstation/AccountMenu.vue'
import ImpedanceDialog from '../components/busi/acquisition/ImpedanceDialog.vue'
import type { EegChannelCount } from '../data/eegElectrodes'
import { productProfile } from '../data/productProfile'
import { windows } from '../platform/windows.js'
import SettingsDialog from '../components/busi/settings/SettingsDialog.vue'
import { emptyFilters, patientsApi } from '../api/patients'
import PatientFormDialog from '../components/busi/patients/PatientFormDialog.vue'
import PatientTable from './workstation/PatientTable.vue'
import { advancedAccessEnabled, signOut } from '../stores/auth'
import { confirmedAcquisitionBox } from '../stores/acquisitionBoxConnection'
import { usePatients } from '../stores/usePatients'
import { toggleWorkstationNav, workstationNavCollapsed, workstationNavToggleLabel } from '../stores/workstationNavigation'
import type { PatientDetail } from '../types/patients'
import { bandpassOrders, defaultBandpassOrder, previewNotchLabels, type Ab32TestSettings, type AcquisitionSession, type BandpassOrder, type PreviewFilterSettings } from '../types/acquisition'
import '../assets/workstation.css'

const router = useRouter()
const route = useRoute()
const captureOpen = computed(() => route.name === 'realtime-acquisition')
const acquisitionView = ref<{ allowDeviceDisconnect: (deviceId: number) => Promise<boolean> }>()
async function beforeDeviceDisconnect(deviceId: number) {
  if (!captureOpen.value) return true
  if (acquisitionView.value) return acquisitionView.value.allowDeviceDisconnect(deviceId)
  AppMessage('warning', '正在恢复采集会话，请稍后再断开采集盒。')
  return false
}
const busy = ref(false)
const showForm = ref(false)
const editingPatient = ref<PatientDetail | null>(null)
const loadingPatient = ref(false)
const settingsTab = ref<'system' | 'acquisition' | null>(null)
function openSettings(tab: 'system' | 'acquisition') {
  if (!busy.value) settingsTab.value = tab
}
const showImpedance = ref(false)
const showImpedanceReminder = ref(false)
const impedanceResultReceived = ref(false)
const impedanceButton = ref<InstanceType<typeof AppButton>>()
const parameterFields = ref<HTMLElement>()
const parameterPopperOptions = computed<SelectProps['popperOptions']>(() => {
  const boundary = parameterFields.value
  if (!boundary) return {}
  // Keep the open menu in the parameter pane even after its trigger scrolls
  // out of view. Fixed positioning keeps it out of the document's scroll size.
  return {
    strategy: 'fixed',
    modifiers: [
      { name: 'flip', options: { boundary } },
      { name: 'preventOverflow', options: { boundary, altAxis: true, tether: false } },
    ],
  }
})
function openImpedance() {
  showImpedanceReminder.value = false
  showImpedance.value = true
}
function recordImpedanceResult(deviceId: number) {
  if (deviceId === confirmedAcquisitionBox.value?.id) impedanceResultReceived.value = true
}
async function closeImpedance() {
  showImpedance.value = false
  await nextTick()
  impedanceButton.value?.focus()
}
const patientKeyword = ref('')
const searchPending = ref(false)
let searchGeneration = 0
let keywordTimer: ReturnType<typeof setTimeout> | undefined
let disposed = false
const pendingDelete = ref<string[] | null>(null)
const {
  patients, selectedIds, total, page, pageSize, loading, deleting, error,
  load, setPageSize, selectSingle, toggle, toggleAll, search, created, removePatients, refreshAfterChange,
} = usePatients()
function updatePatientSearch() {
  clearTimeout(keywordTimer)
  const generation = ++searchGeneration
  searchPending.value = true
  keywordTimer = setTimeout(async () => {
    try { await search({ ...emptyFilters(), keyword: patientKeyword.value.trim() }) }
    finally { if (generation === searchGeneration) searchPending.value = false }
  }, 300)
}
function clearPatientSearch() {
  clearTimeout(keywordTimer)
  ++searchGeneration
  searchPending.value = false
  patientKeyword.value = ''
}
function resetPatientSearch() {
  clearPatientSearch()
  void search(emptyFilters())
}
onUnmounted(() => { disposed = true; clearTimeout(keywordTimer) })
async function onCreated(patient: PatientDetail) {
  showForm.value = false
  clearPatientSearch()
  await created(patient)
}
async function editPatient(id: string) {
  if (loadingPatient.value || loading.value || deleting.value) return
  loadingPatient.value = true
  error.value = ''
  try { editingPatient.value = await patientsApi.detail(id) }
  catch (reason) { if (!disposed) showRequestFailure(reason, '患者资料读取失败，请重试') }
  finally { loadingPatient.value = false }
}
async function onUpdated(patient: PatientDetail) {
  editingPatient.value = null
  await refreshAfterChange(`患者 ${patient.display_name || patient.name} 修改成功`, page.value)
  selectSingle(patient.id)
}
async function confirmDelete() {
  const ids = pendingDelete.value
  if (!ids || deleting.value) return
  if (await removePatients(ids)) {
    pendingDelete.value = null
  }
}
async function logout() {
  if (busy.value) return
  busy.value = true
  try { await signOut(); await router.replace('/login') }
  catch (error) { showRequestFailure(error, '退出登录失败，请重试') }
  finally { busy.value = false }
}
function onNavigationDoubleClick(event: MouseEvent) {
  if ((event.target as Element).closest('button, a, input, [role="button"], [tabindex]')) return
  const state = windows.getState()
  if (!state.available || state.busy) return
  void windows.toggleMaximize().catch(() => { if (!disposed) AppMessage('error', '窗口操作失败，请重试') })
}

const fullSpecification = productProfile.specification === 'full'
const parameters = reactive<{
  sampleRate: number; channels: EegChannelCount; gain: number; reference: Ab32TestSettings['reference']; customReference: string;
  notch: PreviewFilterSettings['notch']; bandpassOrder: BandpassOrder;
  mode: 'manual' | 'automatic'; minutes: number | null | undefined;
}>({ sampleRate: 500, channels: fullSpecification ? 16 : productProfile.channel_counts[0],
  gain: 12, reference: 'ears', customReference: '', notch: 'power50',
  bandpassOrder: defaultBandpassOrder, mode: 'manual', minutes: 10 })
const referenceError = computed(() => parameters.reference === 'custom' &&
  !parameters.customReference.trim() ? '请输入自定义参考电极' : '')
function limitDurationDigits(value: string) {
  return value.replace(/\D/g, '').slice(0, 2)
}
const durationError = computed(() => {
  if (parameters.mode === 'automatic' &&
      (parameters.minutes == null || !Number.isInteger(parameters.minutes) ||
       parameters.minutes < 1 || parameters.minutes > 99)) {
    return '请输入 1–99 分钟的采集时长'
  }
  return ''
})
const bandpass = productProfile.bandpass
const bandpassMode = ref<'standard' | 'custom' | 'off'>(fullSpecification ? 'custom' : 'standard')
const bandpassOff = computed(() => bandpassMode.value === 'off')
const standardBandpass = reactive<{ low: number | 'off'; high: number | 'off' }>({
  low: bandpass.low[0], high: bandpass.high[0],
})
const customBandpass = reactive<{ low: number | null; high: number | null }>({
  low: fullSpecification ? 0.5 : bandpass.low[0], high: fullSpecification ? 70 : bandpass.high[0],
})
const customPrecision = bandpass.minimum < 0.5 ? 3 : 2
watch(advancedAccessEnabled, enabled => {
  if (enabled) return
  // Drop debug-only values before the ordinary controls can submit a new capture.
  if (standardBandpass.low === 'off') standardBandpass.low = bandpass.low[0]
  if (standardBandpass.high === 'off') standardBandpass.high = bandpass.high[0]
  parameters.bandpassOrder = defaultBandpassOrder
}, { flush: 'sync' })
const activeBandpass = computed(() => {
  if (bandpassOff.value) return { low: null, high: null }
  if (bandpassMode.value === 'custom') return customBandpass
  const { low, high } = standardBandpass
  return { low: low === 'off' ? null : low, high: high === 'off' ? null : high }
})
const bandpassEnabled = computed(() => activeBandpass.value.low != null || activeBandpass.value.high != null)
const bandpassError = computed(() => {
  const { low, high } = activeBandpass.value
  const missingCustomCutoff = bandpassMode.value === 'custom' && (low == null || high == null)
  if (missingCustomCutoff || [low, high].some(hz => hz != null && !(hz >= bandpass.minimum && hz <= bandpass.maximum))) {
    return `请输入 ${bandpass.minimum}–${bandpass.maximum} Hz 范围内的频率`
  }
  return low != null && high != null && low >= high ? '低截止频率应小于高截止频率' : ''
})

const selectedPatient = computed(() => selectedIds.value.length === 1
  ? patients.value.find(patient => patient.id === selectedIds.value[0]) : undefined)
const capture = shallowRef<{
  patient: { id: string; name: string }
  minutes: number | null
  channelCount?: EegChannelCount
  previewFilters?: PreviewFilterSettings
  ab32?: Ab32TestSettings
  initialSession?: AcquisitionSession
}>()
const startButton = ref<InstanceType<typeof AppButton>>()
const startDisabled = computed(() => !confirmedAcquisitionBox.value || !selectedPatient.value ||
  !!referenceError.value || !!durationError.value || !!bandpassError.value ||
  loading.value || deleting.value || searchPending.value || !!capture.value || showImpedance.value)
async function closeImpedanceReminder() {
  showImpedanceReminder.value = false
  await nextTick()
  startButton.value?.focus()
}
watch([() => selectedPatient.value?.id, () => confirmedAcquisitionBox.value?.id, () => parameters.channels], () => {
  impedanceResultReceived.value = false
  if (showImpedanceReminder.value) void closeImpedanceReminder()
}, { flush: 'sync' })
async function startAcquisition(continueWithoutImpedance = false) {
  const patient = selectedPatient.value
  const device = confirmedAcquisitionBox.value
  const { notch, bandpassOrder } = parameters
  const { low, high } = activeBandpass.value
  if (!patient || !device || startDisabled.value) return
  if (continueWithoutImpedance && !showImpedanceReminder.value) return
  if (!impedanceResultReceived.value && !continueWithoutImpedance) {
    showImpedanceReminder.value = true
    return
  }
  const previewFilters: PreviewFilterSettings = bandpassEnabled.value
    ? { notch, low_hz: low ?? undefined, high_hz: high ?? undefined, bandpass_order: bandpassOrder }
    : { notch }
  const { sampleRate, gain, reference, customReference } = parameters
  showImpedanceReminder.value = false
  capture.value = {
    patient: { id: patient.id, name: patient.display_name || patient.name },
    minutes: parameters.mode === 'automatic' ? parameters.minutes ?? null : null,
    channelCount: parameters.channels,
    previewFilters,
    ab32: {
      device_id: device.id,
      sample_rate_hz: sampleRate,
      gain,
      reference,
      custom_reference: reference === 'custom' ? customReference.trim() || undefined : undefined,
    },
  }
  try { await router.push({ name: 'realtime-acquisition' }) }
  finally { if (!captureOpen.value) capture.value = undefined }
}
let resumingCapture = false
async function resumeAcquisition() {
  if (resumingCapture || capture.value) return
  resumingCapture = true
  try {
    const active = await acquisitionApi.active()
    if (active?.source_type !== 'ab32_test' || disposed || capture.value) return
    const patient = await patientsApi.detail(active.patient_id).catch(() => null)
    if (disposed || capture.value) return
    capture.value = {
      patient: { id: active.patient_id, name: patient?.display_name || patient?.name || active.patient_id },
      minutes: active.snapshot?.duration_minutes ?? null,
      initialSession: active,
    }
    if (!captureOpen.value) await router.replace({ name: 'realtime-acquisition' })
  } catch { /* Starting a new session still uses the server's active-session guard. */ }
  finally {
    resumingCapture = false
    if (!disposed && captureOpen.value && !capture.value) void router.replace('/workstation/patients')
  }
}
onMounted(resumeAcquisition)
watch(captureOpen, async open => {
  showImpedanceReminder.value = false
  if (open) { if (!capture.value) void resumeAcquisition(); return }
  capture.value = undefined
  impedanceResultReceived.value = false
  await nextTick()
  startButton.value?.focus()
})
</script>

<template>
  <div class="client-workstation acquisition-workstation">
    <div class="workstation-shell">
      <nav v-if="!captureOpen" class="workstation-nav" :class="{ 'workstation-nav--collapsed': workstationNavCollapsed }" aria-label="工作站导航" @dblclick="onNavigationDoubleClick">
        <WorkstationBrand />
        <ElMenu id="workstation-business-navigation" class="workstation-menu" default-active="acquisition"
          aria-label="业务导航" :collapse="workstationNavCollapsed" :collapse-transition="false">
          <ElMenuItem index="acquisition" class="nav-entry" aria-label="数据采集" aria-current="page">
            <AppIcon name="nav-acquisition" /><template #title><span>数据采集</span></template>
          </ElMenuItem>
          <ElMenuItem index="data" class="nav-entry" aria-label="数据管理" @click="router.push('/workstation/data-management')">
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
      <div class="workstation-shell-content">
        <WorkstationHeader show-acquisition-box show-system-settings :settings-disabled="busy"
          :before-acquisition-box-disconnect="beforeDeviceDisconnect"
          @acquisition-settings="openSettings('acquisition')" @system-settings="openSettings('system')">
          <template #account><AccountMenu :busy="busy" @logout="logout" /></template>
        </WorkstationHeader>
        <RouterView v-if="captureOpen" v-slot="{ Component }">
          <component v-if="capture" ref="acquisitionView" :is="Component" v-bind="capture"
            @close="router.replace('/workstation/patients')" @history="router.replace('/workstation/data-management')" />
          <main v-else class="workstation-waveform-page" aria-label="实时脑电采集">
            <p class="record-playback" role="status">正在恢复采集会话…</p>
          </main>
        </RouterView>
        <main v-show="!captureOpen" class="acquisition-workspace" aria-label="数据采集">
          <PatientTable :patients="patients" :selected="selectedIds" :total="total" :page="page" :page-size="pageSize" :searching="patientKeyword.trim().length > 0" :busy="loading || searchPending || loadingPatient" :deleting="deleting" :has-load-error="!!error"
            @select="selectSingle" @toggle="toggle" @all="toggleAll" @page="load" @page-size="setPageSize" @create="showForm = true" @remove="pendingDelete = [...selectedIds]" @edit="editPatient" @remove-one="pendingDelete = [$event]">
            <template #search>
              <div class="patient-filter-inputs">
                <AppInput v-model="patientKeyword" class="patient-search" aria-label="搜索姓名或患者 ID" type="search"
                  placeholder="搜索姓名或患者 ID" :disabled="deleting" @input="updatePatientSearch">
                  <template #prefix><AppIcon name="search" /></template>
                </AppInput>
                <AppButton class="filter-reset-button" link type="primary" native-type="button"
                  :disabled="deleting" @click="resetPatientSearch">
                  <template #icon><AppIcon name="filter-reset" /></template>
                  重置
                </AppButton>
              </div>
            </template>
          </PatientTable>
          <section class="client-pane acquisition-parameters" role="region" aria-label="采集参数设置">
            <div class="pane-heading"><h2>采集参数</h2></div>
            <ElForm label-position="left" label-width="var(--parameter-label-width)" class="acquisition-parameter-form" @submit.prevent>
              <div ref="parameterFields" class="acquisition-parameter-fields">
                <ElFormItem label="采样频率" for="acquisition-rate"><AppSelect id="acquisition-rate" v-model="parameters.sampleRate" aria-label="采样频率" :popper-options="parameterPopperOptions"><ElOption v-for="rate in [250, 500, 1000]" :key="rate" :value="rate" :label="`${rate} Hz`" /></AppSelect></ElFormItem>
                <ElFormItem label="通道数" for="acquisition-channels"><AppSelect id="acquisition-channels" v-model="parameters.channels" aria-label="通道数" :popper-options="parameterPopperOptions"><ElOption v-for="count in productProfile.channel_counts" :key="count" :value="count" :label="`${count} 通道`" /></AppSelect></ElFormItem>
                <ElFormItem label="硬件增益" for="acquisition-gain"><AppSelect id="acquisition-gain" v-model="parameters.gain" aria-label="硬件增益" :popper-options="parameterPopperOptions"><ElOption v-for="gain in [1, 2, 4, 6, 8, 12, 24]" :key="gain" :value="gain" :label="`×${gain}`" /></AppSelect></ElFormItem>
                <ElFormItem label="参考电极" for="acquisition-reference"><AppSelect id="acquisition-reference" v-model="parameters.reference" aria-label="参考电极" :popper-options="parameterPopperOptions"><ElOption value="ears" label="A1、A2" /><ElOption value="cpz" label="CPz" /><ElOption value="average" label="平均参考" /><ElOption value="custom" label="自定义" /></AppSelect></ElFormItem>
                <ElFormItem v-if="parameters.reference === 'custom'" label="自定义参考电极" for="acquisition-custom-reference"
                  class="custom-reference" :error="referenceError">
                  <AppInput id="acquisition-custom-reference" v-model="parameters.customReference" placeholder="请输入参考电极" maxlength="100" />
                </ElFormItem>
                <ElFormItem label="陷波滤波" for="acquisition-notch" class="parameter-notch">
                  <AppSelect id="acquisition-notch" v-model="parameters.notch" aria-label="陷波滤波" :popper-options="parameterPopperOptions"
                    :aria-describedby="parameters.notch === 'power50' ? 'parameter-notch-help' : undefined">
                    <ElOption v-for="(label, value) in previewNotchLabels" :key="value" :value="value" :label="label" />
                  </AppSelect>
                </ElFormItem>
                <p v-if="parameters.notch === 'power50'" id="parameter-notch-help" class="parameter-help parameter-notch-help">工频 50 Hz 用于滤除交流电工频干扰。</p>
                <fieldset class="acquisition-parameter-group">
                  <legend>带通滤波</legend>
                  <ElFormItem label="带通方案" for="acquisition-bandpass">
                    <AppSelect id="acquisition-bandpass" v-model="bandpassMode" aria-label="带通方案" :popper-options="parameterPopperOptions">
                      <ElOption value="standard" label="标准方案" />
                      <ElOption value="custom" label="自定义方案" />
                      <ElOption value="off" label="关闭带通" />
                    </AppSelect>
                  </ElFormItem>
                  <ElFormItem label="低截止频率" for="acquisition-low">
                    <AppSelect v-if="bandpassMode === 'standard'" id="acquisition-low" v-model="standardBandpass.low" aria-label="低截止频率" :popper-options="parameterPopperOptions">
                      <ElOption v-if="advancedAccessEnabled" value="off" label="关闭" />
                      <ElOption v-for="hz in bandpass.low" :key="hz" :value="hz" :label="`${hz} Hz`" />
                    </AppSelect>
                    <AppInput v-else kind="number" id="acquisition-low" v-model="customBandpass.low" aria-label="低截止频率"
                      :disabled="bandpassOff" :min="bandpass.minimum" :max="bandpass.maximum" :precision="customPrecision"
                      :step="0.01" :controls="false"><template #suffix>Hz</template></AppInput>
                  </ElFormItem>
                  <ElFormItem label="高截止频率" for="acquisition-high">
                    <AppSelect v-if="bandpassMode === 'standard'" id="acquisition-high" v-model="standardBandpass.high" aria-label="高截止频率" :popper-options="parameterPopperOptions">
                      <ElOption v-if="advancedAccessEnabled" value="off" label="关闭" />
                      <ElOption v-for="hz in bandpass.high" :key="hz" :value="hz" :label="`${hz} Hz`" />
                    </AppSelect>
                    <AppInput v-else kind="number" id="acquisition-high" v-model="customBandpass.high" aria-label="高截止频率"
                      :disabled="bandpassOff" :min="bandpass.minimum" :max="bandpass.maximum" :precision="customPrecision"
                      :step="0.01" :controls="false"><template #suffix>Hz</template></AppInput>
                  </ElFormItem>
                  <ElFormItem v-if="advancedAccessEnabled" label="滤波阶数" for="acquisition-bandpass-order">
                    <AppSelect id="acquisition-bandpass-order" v-model="parameters.bandpassOrder" aria-label="滤波阶数" :disabled="!bandpassEnabled" :popper-options="parameterPopperOptions">
                      <ElOption v-for="order in bandpassOrders" :key="order" :value="order" :label="`${order} 阶`" />
                    </AppSelect>
                  </ElFormItem>
                  <p v-if="bandpassError" class="parameter-error" role="alert">{{ bandpassError }}</p>
                </fieldset>
                <fieldset class="acquisition-parameter-group">
                  <legend>采集模式</legend>
                  <ElFormItem label="采集模式" for="acquisition-mode">
                    <AppSelect id="acquisition-mode" v-model="parameters.mode" aria-label="采集模式" :popper-options="parameterPopperOptions">
                      <ElOption value="manual" label="手动采集" />
                      <ElOption value="automatic" label="自动采集" />
                    </AppSelect>
                  </ElFormItem>
                  <ElFormItem :label="parameters.mode === 'automatic' ? '采集时长（分钟）' : '采集时长'" for="acquisition-minutes" :error="durationError">
                    <template v-if="parameters.mode === 'automatic'" #label>
                      <span>采集时长<span class="acquisition-duration-unit">（分钟）</span></span>
                    </template>
                    <AppInput kind="number" v-if="parameters.mode === 'automatic'" id="acquisition-minutes" class="acquisition-duration" aria-label="采集时长（分钟）"
                      v-model="parameters.minutes" size="large" :min="1" :max="99" :precision="0"
                      inputmode="numeric" :formatter="limitDurationDigits" :parser="limitDurationDigits"
                      :value-on-clear="null" controls-position="right">
                      <template #increase-icon><AppIcon name="chevron" /></template>
                      <template #decrease-icon><AppIcon name="chevron" /></template>
                    </AppInput>
                    <AppInput v-else id="acquisition-minutes" model-value="不限制" aria-label="采集时长" disabled />
                  </ElFormItem>
                </fieldset>
              </div>
              <div class="parameter-actions">
                <AppButton ref="impedanceButton" appearance="outline" size="large" native-type="button"
                  class="acquisition-impedance" aria-haspopup="dialog" @click="openImpedance">阻抗检测</AppButton>
                <AppButton ref="startButton" :appearance="startDisabled ? 'default' : 'primary'" size="large" native-type="button"
                  class="acquisition-start" :disabled="startDisabled" :aria-haspopup="impedanceResultReceived ? undefined : 'dialog'"
                  @click="startAcquisition()">开始采集</AppButton>
              </div>
            </ElForm>
          </section>
        </main>
      </div>
    </div>
    <PatientFormDialog v-if="showForm" @close="showForm = false" @created="onCreated" />
    <PatientFormDialog v-if="editingPatient" :patient="editingPatient" @close="editingPatient = null" @updated="onUpdated" />
    <SettingsDialog v-if="settingsTab" :initial-tab="settingsTab" :account-busy="busy"
      :before-acquisition-box-disconnect="beforeDeviceDisconnect" @logout="logout" @close="settingsTab = null" />
    <AppDialog v-if="showImpedanceReminder" class="impedance-reminder-dialog" title="阻抗检测" message="请在采集前进行【阻抗检测】"
      width="var(--eeg-dialog-confirmation)" height="calc(var(--eeg-dialog-confirmation-height) + var(--eeg-space-16))"
      alert @close="closeImpedanceReminder">
      <template #title-extra>
        <ElIcon class="impedance-reminder-icon" size="var(--eeg-icon-large)" aria-hidden="true"><Warning /></ElIcon>
      </template>
      <template #footer>
        <AppButton native-type="button" :disabled="startDisabled" @click="startAcquisition(true)">继续采集</AppButton>
        <AppButton native-type="button" class="accent" type="primary" @click="openImpedance">去阻抗检测</AppButton>
      </template>
    </AppDialog>
    <ImpedanceDialog v-if="showImpedance" :channels="parameters.channels" :device-id="confirmedAcquisitionBox?.id"
      @result-received="recordImpedanceResult" @close="closeImpedance" />
    <AppDialog v-if="pendingDelete" title="删除患者"
      width="var(--eeg-dialog-confirmation)" height="var(--eeg-dialog-confirmation-height)"
      :message="`确定删除选中的 ${pendingDelete.length} 位患者吗？`" :busy="deleting" @close="pendingDelete = null">
      <template #footer>
        <AppButton native-type="button" :disabled="deleting" @click="pendingDelete = null">取消</AppButton>
        <AppButton native-type="button" type="danger" class="danger" :disabled="deleting" @click="confirmDelete">
          {{ deleting ? '正在删除…' : '删除' }}
        </AppButton>
      </template>
    </AppDialog>
  </div>
</template>

<style scoped>
.impedance-reminder-icon {
  order: -1;
  flex-shrink: 0;
  width: var(--eeg-control-large);
  height: var(--eeg-control-large);
  border-radius: var(--eeg-radius-panel);
  color: var(--eeg-color-warning);
  background: var(--eeg-color-warning-bg);
}
:global(.impedance-reminder-dialog .client-dialog-header > .icon-button) {
  align-self: flex-start;
}
:global(.client-dialog.impedance-reminder-dialog:not(.is-fullscreen) > .dialog-actions .el-button) {
  padding-inline: var(--eeg-space-24);
}
</style>
