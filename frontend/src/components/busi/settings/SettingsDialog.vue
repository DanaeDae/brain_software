<script setup lang="ts">
import AppButton from '../../common/AppButton.vue'
import AppInput from '../../common/AppInput.vue'
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, shallowRef, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Loading } from '@element-plus/icons-vue'
import { ElButton, ElIcon } from 'element-plus'
import 'element-plus/es/components/icon/style/css'
import { ApiError } from '../../../api/client'
import { showRequestFailure } from '../../../app/requestFeedback'
import { getInstitution, getSystemInfo, saveInstitution, getAcquisitionBox, unpairAcquisitionBox } from '../../../api/settings'
import { getAcquisitionBoxStatus, pairAcquisitionBox, recordAcquisitionBoxConnection, searchAcquisitionBoxes } from '../../../api/settings'
import { configurationApi } from '../../../api/examinationConfiguration'
import type { DeviceInfo } from '../../../types/examinationConfiguration'
import {
  acquisitionBoxConnection, acquisitionDeviceKey, clearAcquisitionBoxConnection,
  connectAcquisitionBox, disconnectAcquisitionBox, disconnectAcquisitionBoxManually, refreshAcquisitionBoxConnection,
} from '../../../stores/acquisitionBoxConnection'
import { currentUser } from '../../../stores/auth'
import type { InstitutionInfo, InstitutionInput, ReleaseInfo, AcquisitionBoxInfo, AcquisitionBoxCandidate } from '../../../types/settings'
import AppDialog from '../../common/AppDialog.vue'
import AppIcon from '../../common/AppIcon.vue'
import AcquisitionBatteryLevel from '../acquisition/AcquisitionBatteryLevel.vue'
import SystemDevicePanel from './parts/SystemDevicePanel.vue'
import SystemControlsPanel from './parts/SystemControlsPanel.vue'
import SystemAboutPanel from './parts/SystemAboutPanel.vue'
import SystemEventsPanel from './parts/SystemEventsPanel.vue'
import MontageSettingsPanel from './parts/MontageSettingsPanel.vue'
import ScreenCalibrationPanel from './parts/ScreenCalibrationPanel.vue'
import { useSettingsAutoSave } from './useSettingsAutoSave'
import { AppMessage } from '../../common/AppMessage'
import './settings.css'

const props = defineProps<{
  accountBusy: boolean
  initialTab?: 'acquisition' | 'system'
  beforeAcquisitionBoxDisconnect?: (deviceId: number) => Promise<boolean>
}>()
const emit = defineEmits<{ close: []; logout: [] }>()
const router = useRouter()
const tabs = [
  { id: 'acquisition', name: '采集盒设置', icon: 'settings-nav-acquisition' },
  { id: 'events', name: '事件标记', icon: 'settings-nav-events' },
  { id: 'montage', name: '导联设置', icon: 'settings-nav-montage' },
  { id: 'system', name: '系统', icon: 'settings-nav-system' },
  { id: 'calibration', name: '屏幕校准', icon: 'ruler' },
  { id: 'account', name: '账号', icon: 'settings-nav-account' },
] as const
type Tab = typeof tabs[number]['id']
const tab = ref<Tab>(props.initialTab ?? 'system')
const acquisitionIpDraft = ref('')
const acquisitionBaseline = ref<AcquisitionBoxInfo | null>(null)
const acquisitionLoading = ref(false)
const acquisitionSaving = ref(false)
const pairedDevice = ref<DeviceInfo | null>(null)
const connectionMode = ref<'static' | 'dynamic'>('static')
const searchRequest = shallowRef<AbortController | null>(null)
const searchResults = ref<AcquisitionBoxCandidate[] | null>(null)
const selectedDevice = ref<AcquisitionBoxCandidate | 'paired' | null>(null)
const detailDevice = computed(() => selectedDevice.value === 'paired' ? pairedDevice.value : selectedDevice.value)
const deviceConnecting = ref(false)
const statusRequest = shallowRef<AbortController | null>(null)
const detailsDone = ref<InstanceType<typeof ElButton> | null>(null)
const pairedDeviceKey = computed(() => {
  const device = pairedDevice.value
  return device ? acquisitionDeviceKey(device) : null
})
const pairedConnection = computed(() =>
  acquisitionBoxConnection.value?.connected && acquisitionBoxConnection.value.deviceKey === pairedDeviceKey.value
    ? acquisitionBoxConnection.value : null)
function isConnectedCandidate(candidate: AcquisitionBoxCandidate) {
  const device = pairedDevice.value
  return !!pairedConnection.value && device?.ab32_udn === candidate.udn
    && device.serial_number?.toUpperCase() === candidate.serial_number
}
const nearbyDevices = computed(() => (searchResults.value ?? []).filter(device => !isConnectedCandidate(device)))
const dynamicActive = computed(() => tab.value === 'acquisition' && connectionMode.value === 'dynamic')

function acquisitionDeviceName(device: DeviceInfo | AcquisitionBoxCandidate | null) {
  return device?.serial_number || device?.name || '设备信息暂不可用'
}

const searchIp = computed(() => acquisitionIpDraft.value.trim())
const acquisitionValidation = computed(() => {
  if (!searchIp.value) return ''
  const parts = searchIp.value.split('.')
  if (parts.length !== 4 || !parts.every(part => /^(0|[1-9]\d{0,2})$/.test(part) && Number(part) <= 255)) {
    return '请输入有效的设备 IPv4 地址。'
  }
  return ''
})
const connectionDisabled = computed(() => actionBusy.value || discard.value || acquisitionLoading.value || !acquisitionBaseline.value)
const canSearchNearby = computed(() => dynamicActive.value && !connectionDisabled.value && !searchRequest.value)
const canUnpair = computed(() => !!acquisitionBaseline.value?.paired_device_id && !pairedConnection.value && !acquisitionLoading.value && !actionBusy.value && !discard.value)

async function searchNearbyDevices() {
  if (!canSearchNearby.value) return
  const request = new AbortController()
  searchRequest.value = request
  searchResults.value = null
  try {
    const devices = await searchAcquisitionBoxes(null, request.signal)
    if (disposed) return
    searchResults.value = devices
  } catch (error) {
    if (!disposed && !await sessionExpired(error) && dynamicActive.value) {
      showRequestFailure(error, error instanceof Error ? error.message : '设备搜索失败，请重试。')
    }
  } finally {
    if (searchRequest.value === request) searchRequest.value = null
  }
}

function cancelStatusRequest() {
  statusRequest.value?.abort()
  statusRequest.value = null
  deviceConnecting.value = false
}

async function disconnectFromList(event: MouseEvent) {
  const detailsButton = (event.currentTarget as HTMLElement).parentElement
    ?.querySelector<HTMLButtonElement>('button[aria-haspopup="dialog"]')
  cancelStatusRequest()
  deviceConnecting.value = true
  try {
    await disconnectAcquisitionBoxManually(props.beforeAcquisitionBoxDisconnect)
  } finally {
    deviceConnecting.value = false
  }
  await nextTick()
  detailsButton?.focus()
}

async function checkDeviceConnection() {
  const device = pairedDevice.value
  const id = acquisitionBaseline.value?.paired_device_id
  const userId = currentUser.value?.id
  if (!device || !id || id !== device.id || !userId || statusRequest.value || connectionDisabled.value) return
  const deviceId = device.id
  const probeId = crypto.randomUUID().replaceAll('-', '')

  const request = new AbortController()
  statusRequest.value = request
  deviceConnecting.value = true
  const current = () => !disposed && statusRequest.value === request &&
    currentUser.value?.id === userId && pairedDeviceKey.value === acquisitionDeviceKey(device)
  function connectionFailed(cause?: unknown) {
    showRequestFailure(cause, '未能连接采集盒，请检查设备和网络后重试。')
    recordAcquisitionBoxConnection(deviceId, 'connect_failed', probeId)
  }

  try {
    const status = await getAcquisitionBoxStatus({ confirm_only: true, probe_id: probeId }, request.signal)
    if (!current()) return
    if (status.device_id !== id || (status.board_connected ?? status.online) !== true) {
      connectionFailed()
      return
    }
    connectAcquisitionBox(device, status.battery_pct, status.tcp_connected, probeId)
    AppMessage('success', '已连接采集盒')
    void nextTick(() => detailsDone.value?.ref?.focus())
    void refreshAcquisitionBoxConnection()
  } catch (error) {
    if (current() && !await sessionExpired(error) && current()) connectionFailed(error)
  } finally {
    if (statusRequest.value === request) cancelStatusRequest()
  }
}

function openPairedDetails() {
  selectedDevice.value = 'paired'
  if (pairedConnection.value) void refreshAcquisitionBoxConnection()
}

async function connectStatic() {
  if (connectionDisabled.value) return
  const validationMessage = searchIp.value ? acquisitionValidation.value : '请输入设备 IPv4 地址。'
  if (validationMessage) {
    AppMessage('warning', validationMessage)
    return
  }
  const ip = searchIp.value
  if (!disposed) void connectDevice(ip)
}

async function connectDevice(target: string | AcquisitionBoxCandidate, keyboard = false) {
  if (connectionDisabled.value) return
  acquisitionSaving.value = true
  let probeId: string | undefined
  try {
    const device = typeof target === 'string' ? (await searchAcquisitionBoxes(target))[0] : target
    if (disposed) return
    if (!device) {
      AppMessage('warning', '该 IP 地址未找到采集盒。')
      return
    }
    if (isConnectedCandidate(device)) {
      AppMessage('info', '该采集盒已连接，可在「我的设备」查看。')
      return
    }
    const result = await pairAcquisitionBox(device, acquisitionBaseline.value?.paired_device_id ?? null)
    if (disposed) return
    cancelStatusRequest()
    acquisitionBaseline.value = result.settings
    pairedDevice.value = result.device
    probeId = crypto.randomUUID().replaceAll('-', '')
    const status = await getAcquisitionBoxStatus({ confirm_only: true, probe_id: probeId })
    if (disposed) return
    if (status.device_id !== result.device.id || (status.board_connected ?? status.online) !== true) {
      disconnectAcquisitionBox('pairing_changed')
      recordAcquisitionBoxConnection(result.device.id, 'connect_failed', probeId)
      AppMessage('warning', '采集盒已配对，但采集前端未连接。')
      return
    }
    connectAcquisitionBox(result.device, result.battery_pct, status.tcp_connected, probeId)
    AppMessage('success', '已连接采集盒')
    void refreshAcquisitionBoxConnection(result.battery_pct == null)
    void nextTick(() => {
      const section = document.getElementById('settings-my-devices-title')?.parentElement
      section?.scrollIntoView({ block: 'nearest' })
      if (keyboard) section?.querySelector<HTMLButtonElement>('button[aria-haspopup="dialog"]')?.focus({ preventScroll: true })
    })
  } catch (error) {
    if (!disposed && !await sessionExpired(error)) {
      if (probeId && pairedDevice.value) {
        recordAcquisitionBoxConnection(pairedDevice.value.id, 'connect_failed', probeId)
      }
      showRequestFailure(error, error instanceof Error ? error.message : '未能连接采集盒，请重试。')
    }
  } finally {
    if (!disposed) acquisitionSaving.value = false
  }
}

function closeDeviceDetails() {
  selectedDevice.value = null
}

function applyAcquisition(value: AcquisitionBoxInfo) {
  acquisitionBaseline.value = value
  acquisitionIpDraft.value = value.search_ip ?? ''
}
async function loadAcquisition() {
  if (acquisitionLoading.value || acquisitionSaving.value) return
  acquisitionLoading.value = true
  try {
    const value = await getAcquisitionBox()
    // Only query device metadata when a confirmed pairing actually exists.
    const devices = value.paired_device_id === null ? [] : await configurationApi.devices()
    if (disposed) return
    pairedDevice.value = devices.find(device => device.id === value.paired_device_id) ?? null
    if (acquisitionBoxConnection.value?.connected && !pairedConnection.value) {
      disconnectAcquisitionBox('pairing_changed')
    }
    applyAcquisition(value)
    if (pairedConnection.value) void refreshAcquisitionBoxConnection()
  } catch (error) {
    if (!disposed && !await sessionExpired(error)) {
      showRequestFailure(error, error instanceof Error ? error.message : '采集盒设置读取失败，请重新打开设置。')
    }
  } finally { if (!disposed) acquisitionLoading.value = false }
}
async function unpairDevice() {
  const previousId = acquisitionBaseline.value?.paired_device_id
  if (!previousId || !canUnpair.value) return
  acquisitionSaving.value = true
  try {
    const value = await unpairAcquisitionBox(previousId)
    if (disposed) return
    cancelStatusRequest()
    clearAcquisitionBoxConnection()
    acquisitionBaseline.value = value
    pairedDevice.value = null
    closeDeviceDetails()
    AppMessage('success', '已忽略设备')
  } catch (error) {
    if (!disposed && !await sessionExpired(error)) {
      showRequestFailure(error, error instanceof Error ? error.message : '未能忽略采集盒，请重试。')
    }
  } finally {
    if (!disposed) acquisitionSaving.value = false
  }
}
function changeAcquisitionIp(value: string) {
  if (acquisitionSaving.value) return
  acquisitionIpDraft.value = value
}
watch(tab, value => {
  if (value === 'acquisition') void loadAcquisition()
}, { immediate: true })
const media = window.matchMedia('(max-width: 639px)')
const tabPosition = ref<'top' | 'left'>(media.matches ? 'top' : 'left')
function resizeTabs() { tabPosition.value = media.matches ? 'top' : 'left' }
onMounted(() => media.addEventListener('change', resizeTabs))
onUnmounted(() => media.removeEventListener('change', resizeTabs))
const baseline = ref<InstitutionInfo | null>(null)
const draft = reactive<InstitutionInput>({ institution_name: '', department_name: '' })
const institutionLoading = ref(false)
const version = ref<ReleaseInfo | null>(null)
const versionLoading = ref(false)
const installedAt = ref<string | null>(null)
const saving = ref(false)
const controlsBusy = ref(false)
const calibrationDirty = ref(false)
const calibrationBusy = ref(false)
const calibrationPanel = ref<InstanceType<typeof ScreenCalibrationPanel>[]>([])
const calibrationVisited = ref(false)
watch(tab, value => { if (value === 'calibration') calibrationVisited.value = true })
const eventsDirty = ref(false)
const eventsBusy = ref(false)
const eventsPanel = ref<InstanceType<typeof SystemEventsPanel>[]>([])
const montageSaving = ref(false)
const institutionAutoSave = useSettingsAutoSave(save)
const discard = ref(false)
const pendingAction = ref<'close' | 'logout'>('close')
let finishingAction = false
const actionBusy = computed(() => saving.value || props.accountBusy || eventsBusy.value || acquisitionSaving.value || deviceConnecting.value || calibrationBusy.value || montageSaving.value)
watch(() => dynamicActive.value && !!acquisitionBaseline.value && !acquisitionLoading.value, active => {
  if (active) void searchNearbyDevices()
})
let disposed = false
onUnmounted(() => {
  disposed = true
  searchRequest.value?.abort()
  cancelStatusRequest()
})

const canEditInstitution = computed(() => currentUser.value?.role === 'admin')
const normalized = computed<InstitutionInput>(() => ({ institution_name: draft.institution_name.trim(), department_name: draft.department_name.trim() }))
const changed = computed(() => Boolean(baseline.value && (
  normalized.value.institution_name !== baseline.value.institution_name || normalized.value.department_name !== baseline.value.department_name)))
const validation = computed(() => Object.values(normalized.value).some(value => [...value].length > 128) ? '医院或机构名称、科室名称各不能超过 128 个字符。' : '')
const canSave = computed(() => canEditInstitution.value && baseline.value !== null &&
  !institutionLoading.value && changed.value && !validation.value && !saving.value)

async function sessionExpired(error: unknown): Promise<boolean> {
  if (!(error instanceof ApiError && error.status === 401)) return false
  currentUser.value = null
  emit('close')
  await router.replace('/login')
  return true
}
async function loadInstitution() {
  if (institutionLoading.value || saving.value) return
  institutionLoading.value = true
  try {
    const result = await getInstitution()
    if (disposed) return
    baseline.value = result
    Object.assign(draft, { institution_name: result.institution_name, department_name: result.department_name })
  } catch (error) {
    if (!disposed && !await sessionExpired(error)) showRequestFailure(error, error instanceof Error ? error.message : '机构信息暂不可用，请重新打开设置。')
  } finally { if (!disposed) institutionLoading.value = false }
}
async function loadVersion() {
  if (versionLoading.value) return
  versionLoading.value = true
  try {
    const result = await getSystemInfo()
    if (!disposed) version.value = result
  } catch (error) {
    if (!disposed && !await sessionExpired(error)) showRequestFailure(error, '版本信息暂不可用')
  } finally { if (!disposed) versionLoading.value = false }
}
function change(field: keyof InstitutionInput, value: string) {
  if (!canEditInstitution.value || saving.value) return
  draft[field] = value
}
function blurInstitution() {
  institutionAutoSave.schedule()
}
async function save() {
  if (!canSave.value) return
  saving.value = true
  try {
    const result = await saveInstitution({ ...normalized.value })
    if (disposed) return
    baseline.value = result
    Object.assign(draft, { institution_name: result.institution_name, department_name: result.department_name })
  } catch (error) {
    if (!disposed && !await sessionExpired(error)) showRequestFailure(error, error instanceof Error ? error.message : '机构信息未能保存，请重试。')
  } finally { if (!disposed) saving.value = false }
}
async function requestAction(action: 'close' | 'logout') {
  if (actionBusy.value || discard.value || controlsBusy.value || finishingAction) return
  finishingAction = true
  try {
    await institutionAutoSave.flush()
    await eventsPanel.value[0]?.flush()
    await calibrationPanel.value[0]?.flush()
    if (disposed) return
    pendingAction.value = action
    if (changed.value || eventsDirty.value || calibrationDirty.value) discard.value = true
    else finishAction()
  } finally {
    finishingAction = false
  }
}
function finishAction() {
  discard.value = false
  if (pendingAction.value === 'logout') emit('logout')
  else emit('close')
}
function close() { void requestAction('close') }
onMounted(() => {
  void loadInstitution()
  void loadVersion()
})
</script>

<template>
  <AppDialog title="系统设置" class="settings-dialog" :busy="actionBusy || discard || controlsBusy" @close="close">
    <ElTabs v-model="tab" class="settings-tabs settings-layout" :tab-position="tabPosition" aria-label="设置分类">
      <ElTabPane v-for="item in tabs" :key="item.id" :name="item.id" :lazy="item.id === 'montage'" :disabled="actionBusy || controlsBusy || discard">
        <template #label><AppIcon :name="item.icon" /><span>{{ item.name }}</span></template>
        <div class="settings-content" :class="`settings-${item.id}-content`">
          <h2 class="settings-page-title">{{ item.name }}</h2>
          <div v-if="item.id === 'acquisition'" class="settings-acquisition-panel" :aria-busy="acquisitionLoading || acquisitionSaving">
            <p v-if="acquisitionLoading" role="status" class="settings-hint">正在读取采集盒设置…</p>
            <section class="settings-section" aria-labelledby="settings-my-devices-title">
              <h3 id="settings-my-devices-title" class="app-section-title">我的设备</h3>
              <div v-if="acquisitionBaseline?.paired_device_id" class="settings-device-card settings-device-row"
                role="group" :aria-label="acquisitionDeviceName(pairedDevice)" :aria-description="pairedConnection ? undefined : '未连接'">
                <span class="settings-device-icon" :class="{ 'is-connected': pairedConnection && !pairedConnection.confirming }">
                  <AppIcon :name="pairedConnection && !pairedConnection.confirming ? 'settings-paired-device' : 'settings-unconnected-device'" />
                </span>
                <div class="settings-device-text">
                  <p class="settings-device-name">{{ acquisitionDeviceName(pairedDevice) }}</p>
                  <template v-if="pairedConnection">
                    <span v-if="pairedConnection.confirming" class="settings-device-meta">正在确认连接</span>
                    <ElTag v-else type="success" class="settings-device-connected">
                      <AppIcon name="acquisition-box-connected" />已连接
                    </ElTag>
                    <AcquisitionBatteryLevel :percentage="pairedConnection.batteryPercentage" appearance="menu" />
                  </template>
                </div>
                <ElButton v-if="pairedConnection" text type="primary" class="settings-device-quick-action" native-type="button"
                  :disabled="actionBusy || discard" @click="disconnectFromList">断开连接</ElButton>
                <ElButton v-else text type="primary" class="settings-device-quick-action" native-type="button"
                  :disabled="!pairedDevice || acquisitionLoading || actionBusy || discard"
                  :loading="deviceConnecting" @click="checkDeviceConnection">连接</ElButton>
                <AppButton class="icon-button settings-device-details" native-type="button" :aria-label="pairedDevice ? acquisitionDeviceName(pairedDevice) + '的详细信息' : '设备详细信息'"
                  aria-haspopup="dialog" :disabled="actionBusy || discard" @click="openPairedDetails">
                  <template #icon><AppIcon name="settings-device-details" /></template>
                </AppButton>
              </div>
              <p v-else-if="acquisitionBaseline" class="settings-device-card settings-device-empty">尚未配对设备</p>
            </section>
            <section class="settings-section" aria-labelledby="settings-device-connection-title">
              <h3 id="settings-device-connection-title" class="app-section-title">设备连接</h3>
              <ElTabs v-model="connectionMode" class="settings-detail-tabs settings-connection-tabs" aria-label="设备连接模式">
                <ElTabPane label="静态连接" name="static" :disabled="actionBusy || discard">
                  <ElForm label-position="top" class="settings-acquisition-form" @submit.prevent="connectStatic">
                    <ElFormItem label="设备 IP" for="settings-device-ip">
                      <AppInput id="settings-device-ip" :model-value="acquisitionIpDraft" placeholder="输入 IPv4 地址" :disabled="connectionDisabled" @update:model-value="changeAcquisitionIp" />
                    </ElFormItem>
                    <AppButton native-type="submit" appearance="primary" class="settings-connect-button" :disabled="connectionDisabled" :loading="acquisitionSaving">连接</AppButton>
                  </ElForm>
                </ElTabPane>
                <ElTabPane label="动态连接" name="dynamic" :disabled="connectionDisabled" lazy>
                  <section aria-labelledby="settings-nearby-devices-title" :aria-busy="!!searchRequest">
                    <div class="settings-nearby-header">
                      <div class="settings-nearby-title">
                        <h4 id="settings-nearby-devices-title">附近设备</h4>
                        <ElIcon v-if="searchRequest" class="is-loading" size="var(--eeg-icon-small)" role="status" aria-label="正在搜索附近设备"><Loading /></ElIcon>
                      </div>
                      <ElButton native-type="button" text :type="canSearchNearby ? 'primary' : undefined"
                        :disabled="!canSearchNearby" @click="searchNearbyDevices">搜索</ElButton>
                    </div>
                    <ul v-if="nearbyDevices.length" class="settings-device-list">
                      <li v-for="device in nearbyDevices" :key="device.udn" class="settings-device-row">
                        <AppIcon name="settings-nearby-device" class="settings-nearby-icon" />
                        <div class="settings-device-text">
                          <p>{{ acquisitionDeviceName(device) }}</p>
                        </div>
                        <AppButton class="icon-button settings-device-details" native-type="button" :aria-label="acquisitionDeviceName(device) + '的详细信息'"
                          aria-haspopup="dialog" :disabled="actionBusy || discard" @click="selectedDevice = device">
                          <template #icon><AppIcon name="settings-device-details" /></template>
                        </AppButton>
                        <AppButton appearance="primary" class="settings-connect-button settings-device-quick-action" native-type="button" :disabled="connectionDisabled"
                          @click="connectDevice(device, $event.detail === 0)">连接</AppButton>
                      </li>
                    </ul>
                    <ElEmpty v-else-if="!searchRequest && searchResults !== null" role="status" :image-size="48"
                      :description="searchResults.length ? '暂无可连接的设备' : '未搜索到设备'" />
                  </section>
                </ElTabPane>
              </ElTabs>
            </section>
          </div>
          <template v-if="item.id === 'system'">
            <SystemDevicePanel :draft="draft" :readonly="!canEditInstitution" :institution-loading="institutionLoading" :institution-ready="baseline !== null && !institutionLoading" :validation="validation"
              :saving="actionBusy || discard" @change="change" @blur="blurInstitution" />
            <SystemControlsPanel :active="tab === 'system'" :blocked="actionBusy || discard" @busy="controlsBusy = $event" @installed-at="installedAt = $event" />
            <SystemAboutPanel :version="version" :version-loading="versionLoading" :installed-at="installedAt" />
          </template>
          <ScreenCalibrationPanel v-if="item.id === 'calibration' && calibrationVisited" ref="calibrationPanel" :blocked="saving || accountBusy || eventsBusy || acquisitionSaving || montageSaving || controlsBusy || discard" @dirty="calibrationDirty = $event" @busy="calibrationBusy = $event" />
          <div v-if="item.id === 'account'" class="settings-account-card">
            <span class="settings-account-name">{{ currentUser?.username }}</span>
            <AppButton native-type="button" type="danger" class="client-button danger" :disabled="actionBusy || controlsBusy || discard" @click="requestAction('logout')">
              <template #icon><AppIcon name="settings-account-logout" /></template>
              {{ accountBusy ? '正在退出…' : '退出' }}
            </AppButton>
          </div>
          <SystemEventsPanel v-if="item.id === 'events'" ref="eventsPanel" :blocked="actionBusy || controlsBusy || discard" @dirty="eventsDirty = $event" @busy="eventsBusy = $event" />
          <MontageSettingsPanel v-if="item.id === 'montage'"
            :blocked="saving || accountBusy || eventsBusy || acquisitionSaving || calibrationBusy || controlsBusy || discard"
            @busy="montageSaving = $event" />
        </div>
      </ElTabPane>
    </ElTabs>
  </AppDialog>
  <AppDialog v-if="selectedDevice" title="设备详细信息" width="var(--eeg-dialog-confirmation)"
    :busy="acquisitionSaving || deviceConnecting" @close="closeDeviceDetails">
    <template #content>
      <ElDescriptions :column="1" class="settings-acquisition-info">
        <ElDescriptionsItem label="设备名称">{{ acquisitionDeviceName(detailDevice) }}</ElDescriptionsItem>
        <ElDescriptionsItem label="IP 地址">{{ detailDevice?.ip_address ?? '暂无数据' }}</ElDescriptionsItem>
        <ElDescriptionsItem label="剩余电量">{{ selectedDevice === 'paired' && pairedConnection?.batteryPercentage != null ? pairedConnection.batteryPercentage + '%' : '暂无数据' }}</ElDescriptionsItem>
      </ElDescriptions>
    </template>
    <template v-if="selectedDevice === 'paired'" #footer>
      <template v-if="!pairedConnection">
        <ElButton native-type="button" class="client-button settings-device-ignore" :disabled="!canUnpair" @click="unpairDevice">忽略此设备</ElButton>
        <ElButton native-type="button" type="primary" class="client-button accent" :disabled="!pairedDevice || acquisitionLoading || actionBusy || discard"
          :loading="deviceConnecting" @click="checkDeviceConnection">连接</ElButton>
      </template>
      <ElButton v-else ref="detailsDone" native-type="button" type="primary" class="client-button accent" :disabled="acquisitionSaving || deviceConnecting" @click="closeDeviceDetails">完成</ElButton>
    </template>
  </AppDialog>
  <AppDialog v-if="discard" title="放弃未保存的更改" @close="discard = false">
    <template #content><p>设置尚未保存，确定放弃更改吗？</p></template>
    <template #footer><ElButton native-type="button" class="client-button" @click="discard = false">继续编辑</ElButton><ElButton native-type="button" type="danger" class="client-button danger" @click="finishAction">放弃更改</ElButton></template>
  </AppDialog>
</template>
