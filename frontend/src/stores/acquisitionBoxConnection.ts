import { computed, onMounted, onUnmounted, shallowRef, watch } from 'vue'
import { configurationApi } from '../api/examinationConfiguration'
import { ApiError } from '../api/client'
import { getAcquisitionBox, getAcquisitionBoxStatus, recordAcquisitionBoxConnection } from '../api/settings'
import { showRequestFailure } from '../app/requestFeedback'
import type { DeviceInfo } from '../types/examinationConfiguration'
import { AppMessage } from '../components/common/AppMessage'
import { currentUser } from './auth'
import { backendService } from './backendService'

interface Connection {
  id: number
  name: string
  deviceKey: string
  connected: boolean
  tcpConnected: boolean | null
  batteryPercentage: number | null
  firstFailedCheckAt: number | null
  offlineSince: number | null
  confirming: boolean
}

export const acquisitionBoxConnection = shallowRef<Connection | null>(null)
export const acquisitionBoxStartupFailed = shallowRef(false)
export const confirmedAcquisitionBox = computed(() => {
  const box = acquisitionBoxConnection.value
  return box?.connected && box.firstFailedCheckAt === null ? box : null
})
const STATUS_INTERVAL = 5_000
const BATTERY_INTERVAL = 30_000
const LOW_BATTERY_THRESHOLD = 20
const CONFIRMATION_NOTICE = 20_000
const CONFIRMATION_LIMIT = 60_000
const automaticProbesPaused =
  import.meta.env.DEV && import.meta.env.VITE_PAUSE_ACQUISITION_BOX_POLLING === 'true'
let request: AbortController | undefined
let homeConnectionAttempted = false
let lowBatteryAlertShown = false

function boardConnected(status: { board_connected?: boolean | null; online?: boolean | null }) {
  return status.board_connected ?? status.online ?? null
}

function showLowBatteryAlert(percentage: number | null) {
  if (percentage === null || percentage > LOW_BATTERY_THRESHOLD) {
    lowBatteryAlertShown = false
    return
  }
  if (lowBatteryAlertShown) return
  lowBatteryAlertShown = true
  AppMessage('error', '采集盒电量已低于20%', { duration: 0, showClose: true })
}

function cancelProbe() {
  request?.abort()
  request = undefined
}

export function acquisitionDeviceKey(device: DeviceInfo) {
  return JSON.stringify([device.id, device.ip_address, device.ab32_udn])
}

export function connectAcquisitionBox(
  device: DeviceInfo, batteryPercentage: number | null, tcpConnected: boolean | null = false, probeId?: string,
) {
  cancelProbe()
  acquisitionBoxStartupFailed.value = false
  const deviceKey = acquisitionDeviceKey(device)
  const previous = acquisitionBoxConnection.value
  acquisitionBoxConnection.value = {
    id: device.id, name: device.serial_number || device.name, deviceKey, connected: true,
    tcpConnected,
    batteryPercentage: batteryPercentage ?? (previous?.deviceKey === deviceKey ? previous.batteryPercentage : null),
    firstFailedCheckAt: null, offlineSince: null, confirming: false,
  }
  showLowBatteryAlert(batteryPercentage)
  recordAcquisitionBoxConnection(device.id, 'connected', probeId)
}

export function disconnectAcquisitionBox(reason: 'manual_disconnect' | 'pairing_changed' | 'probe_lost') {
  const current = acquisitionBoxConnection.value
  if (!current?.connected) return
  cancelProbe()
  acquisitionBoxConnection.value = {
    ...current, connected: false, tcpConnected: false, batteryPercentage: null, confirming: false,
    firstFailedCheckAt: null, offlineSince: null,
  }
  lowBatteryAlertShown = false
  recordAcquisitionBoxConnection(current.id, reason)
  AppMessage('error', `${current.name}设备断开连接`)
}

export async function disconnectAcquisitionBoxManually(beforeDisconnect?: (deviceId: number) => Promise<boolean>) {
  const box = acquisitionBoxConnection.value
  const user = currentUser.value
  if (!box?.connected) return false
  if (beforeDisconnect && !await beforeDisconnect(box.id)) return false
  if (currentUser.value !== user || acquisitionBoxConnection.value?.deviceKey !== box.deviceKey) return false
  disconnectAcquisitionBox('manual_disconnect')
  return true
}

export function clearAcquisitionBoxConnection() {
  cancelProbe()
  acquisitionBoxConnection.value = null
  acquisitionBoxStartupFailed.value = false
  lowBatteryAlertShown = false
}

export async function reconnectAcquisitionBox(deviceId: number) {
  const connection = acquisitionBoxConnection.value
  const userId = currentUser.value?.id
  if (!userId || !connection || connection.id !== deviceId || connection.connected || request) return
  const pending = new AbortController()
  const probeId = crypto.randomUUID().replaceAll('-', '')
  request = pending
  const current = () => request === pending && currentUser.value?.id === userId &&
    acquisitionBoxConnection.value?.deviceKey === connection.deviceKey
  function connectionFailed(cause?: unknown) {
    showRequestFailure(cause, '未能连接采集盒，请检查设备和网络后重试。')
    recordAcquisitionBoxConnection(deviceId, 'connect_failed', probeId)
  }
  try {
    const devices = await configurationApi.devices({ signal: pending.signal })
    if (!current()) return
    const device = devices.find(item => item.id === deviceId)
    if (!device) {
      connectionFailed()
      return
    }
    const status = await getAcquisitionBoxStatus({ confirm_only: true, probe_id: probeId }, pending.signal)
    if (!current()) return
    if (status.device_id !== deviceId || boardConnected(status) !== true) {
      connectionFailed()
      return
    }
    connectAcquisitionBox(device, status.battery_pct, status.tcp_connected, probeId)
    AppMessage('success', '已连接采集盒')
    void refreshAcquisitionBoxConnection()
  } catch (error) {
    if (current() && !(error instanceof ApiError && error.status === 401)) connectionFailed(error)
  } finally {
    if (request === pending) request = undefined
  }
}

export async function connectAcquisitionBoxOnHomeEntry() {
  if (homeConnectionAttempted) return
  homeConnectionAttempted = true
  if (acquisitionBoxConnection.value?.connected || request) return
  const pending = new AbortController()
  request = pending
  const options = { signal: pending.signal, notifySessionExpiry: false }
  let deviceId: number | null = null
  try {
    const settings = await getAcquisitionBox(options)
    if (request !== pending) return
    deviceId = settings.paired_device_id
    if (deviceId === null) return
    const devices = await configurationApi.devices(options)
    if (request !== pending) return
    const device = devices.find(item => item.id === deviceId)
    if (device) {
      acquisitionBoxConnection.value = {
        id: device.id, name: device.serial_number || device.name, deviceKey: acquisitionDeviceKey(device),
        connected: false, tcpConnected: false, batteryPercentage: null, firstFailedCheckAt: null, offlineSince: null, confirming: false,
      }
    }
    const status = await getAcquisitionBoxStatus({ include_battery: true }, pending.signal, false)
    if (request !== pending || status.device_id !== deviceId || boardConnected(status) !== true) return
    if (device) connectAcquisitionBox(device, status.battery_pct, status.tcp_connected)
  } catch {
    // 首页连接失败通过状态点展示。
  } finally {
    if (request === pending) {
      request = undefined
      if (!acquisitionBoxConnection.value?.connected) {
        acquisitionBoxStartupFailed.value = true
        if (deviceId !== null) recordAcquisitionBoxConnection(deviceId, 'connect_failed')
      }
    }
  }
}

function markUnreachable(connection: Connection, offline: boolean) {
  const now = performance.now()
  const firstFailedCheckAt = connection.firstFailedCheckAt ?? now
  const offlineSince = offline ? (connection.offlineSince ?? now) : null
  if ((offlineSince !== null && now - offlineSince >= STATUS_INTERVAL) ||
      now - firstFailedCheckAt >= CONFIRMATION_LIMIT) {
    disconnectAcquisitionBox('probe_lost')
    return
  }
  acquisitionBoxConnection.value = {
    ...connection, firstFailedCheckAt, offlineSince, confirming: now - firstFailedCheckAt >= CONFIRMATION_NOTICE,
  }
  if (connection.firstFailedCheckAt === null) recordAcquisitionBoxConnection(connection.id, 'probe_failed')
}

export async function refreshAcquisitionBoxConnection(includeBattery = true) {
  const connection = acquisitionBoxConnection.value
  if (automaticProbesPaused || !backendService.ready.value || !connection?.connected || !currentUser.value || request) return
  const pending = new AbortController()
  request = pending
  try {
    const status = await getAcquisitionBoxStatus({ include_battery: includeBattery }, pending.signal)
    if (request !== pending) return
    if (status.device_id !== connection.id) {
      disconnectAcquisitionBox('pairing_changed')
    } else if (boardConnected(status) !== true) {
      markUnreachable(connection, boardConnected(status) === false)
    } else {
      acquisitionBoxConnection.value = {
        ...connection,
        tcpConnected: status.tcp_connected,
        batteryPercentage: includeBattery ? (status.battery_pct ?? connection.batteryPercentage) : connection.batteryPercentage,
        firstFailedCheckAt: null, offlineSince: null, confirming: false,
      }
      if (includeBattery) showLowBatteryAlert(status.battery_pct)
      if (connection.firstFailedCheckAt !== null) recordAcquisitionBoxConnection(connection.id, 'probe_recovered')
    }
  } catch {
    if (request === pending) markUnreachable(connection, false)
  } finally {
    if (request === pending) request = undefined
  }
}

export function useAcquisitionBoxMonitoring() {
  onUnmounted(cancelProbe)
  if (automaticProbesPaused) return
  let timer: ReturnType<typeof setInterval>
  let batteryTimer: ReturnType<typeof setInterval>
  function refreshWhenVisible() {
    if (!document.hidden) void refreshAcquisitionBoxConnection(false)
  }
  onMounted(() => {
    batteryTimer = setInterval(() => void refreshAcquisitionBoxConnection(true), BATTERY_INTERVAL)
    timer = setInterval(() => void refreshAcquisitionBoxConnection(false), STATUS_INTERVAL)
    document.addEventListener('visibilitychange', refreshWhenVisible)
  })
  onUnmounted(() => {
    clearInterval(timer)
    clearInterval(batteryTimer)
    document.removeEventListener('visibilitychange', refreshWhenVisible)
  })
}

watch(() => currentUser.value?.id, () => {
  homeConnectionAttempted = false
  clearAcquisitionBoxConnection()
}, { flush: 'sync' })
