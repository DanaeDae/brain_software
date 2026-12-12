<script setup lang="ts">
import { AppMessage } from '../components/common/AppMessage'
import { computed, h, onUnmounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { backendService } from '../stores/backendService'
import { currentUser, refreshSession } from '../stores/auth'
import { useIdleLogout } from '../stores/useIdleLogout'
import { connectAcquisitionBoxOnHomeEntry, useAcquisitionBoxMonitoring } from '../stores/acquisitionBoxConnection'
import { windows } from '../platform/windows.js'
import { readDiskInformation } from '../platform/systemInformation'
const route = useRoute()
const router = useRouter()
useIdleLogout()
useAcquisitionBoxMonitoring()
const DISK_WARNING_INTERVAL = 5 * 60 * 1000
const DISK_WARNING_TEXT = '可用磁盘空间已低于20%，请及时清理'
let diskWarning: ReturnType<typeof AppMessage> | undefined
let diskWarningDismissed = false
let diskWarningTimer: ReturnType<typeof setInterval> | undefined
let diskWarningRequest = 0
let diskWarningDisposed = false
function clearDiskWarning() {
  diskWarning?.close()
  diskWarning = undefined
}
async function checkDiskSpace() {
  const requestId = ++diskWarningRequest
  try {
    const disk = await readDiskInformation()
    if (diskWarningDisposed || requestId !== diskWarningRequest) return
    if (disk.available_bytes / disk.total_bytes >= 0.2) {
      diskWarningDismissed = false
      return
    }
    if (diskWarning || diskWarningDismissed) return
    diskWarning = AppMessage('error', DISK_WARNING_TEXT, {
      duration: 0,
      showClose: true,
      onClose: () => { diskWarning = undefined; diskWarningDismissed = true },
    })
  } catch {
    // Disk telemetry is best effort. Do not expose transport or filesystem errors here.
  }
}
function stopDiskSpaceMonitoring() {
  diskWarningRequest++
  if (diskWarningTimer !== undefined) clearInterval(diskWarningTimer)
  diskWarningTimer = undefined
  clearDiskWarning()
  diskWarningDismissed = false
}
function startDiskSpaceMonitoring() {
  stopDiskSpaceMonitoring()
  void checkDiskSpace()
  diskWarningTimer = setInterval(() => { void checkDiskSpace() }, DISK_WARNING_INTERVAL)
}
const isAdminPage = computed(() => route.path === '/admin' || route.path.startsWith('/admin/'))
const hasSharedDeviceStatus = computed(() => route.path.startsWith('/workstation/') || isAdminPage.value)
watch(() => hasSharedDeviceStatus.value && backendService.ready.value
  ? currentUser.value?.id : undefined, accountId => {
  if (accountId !== undefined) void connectAcquisitionBoxOnHomeEntry()
}, { immediate: true })
let sessionExpiryPending = false
function sessionAuthenticated() { sessionExpiryPending = false }
function sessionExpired() {
  if (sessionExpiryPending || !currentUser.value || route.path === '/login') return
  // Clear synchronously so concurrent 401 responses cannot repeat the message.
  sessionExpiryPending = true
  currentUser.value = null
  void router.replace('/login').then(() => AppMessage('info', '登录已过期，请重新登录'))
}
window.addEventListener('eeg:session-expired', sessionExpired)
window.addEventListener('eeg:session-authenticated', sessionAuthenticated)
onUnmounted(() => {
  window.removeEventListener('eeg:session-expired', sessionExpired)
  window.removeEventListener('eeg:session-authenticated', sessionAuthenticated)
})
windows.setCloseGuard(async () => true)
const connectionNotice = computed(() => !backendService.ready.value &&
  (route.path !== '/login' || backendService.state.value.status === 'failed'))
let connectionMessage: ReturnType<typeof AppMessage> | undefined
watch([
  () => connectionNotice.value ? backendService.state.value.status : null,
  () => connectionNotice.value ? backendService.state.value.message : null,
], ([status, message]) => {
  connectionMessage?.close()
  connectionMessage = undefined
  if (!status || !message) return
  connectionMessage = AppMessage(status === 'failed' ? 'error' : 'warning', h('span', {
    class: 'application-connection-message', role: 'status', 'aria-label': '应用服务连接状态',
  }, message), status === 'failed' ? { duration: 0 } : undefined)
}, { immediate: true })
onUnmounted(() => connectionMessage?.close())
watch(() => Boolean(currentUser.value) && backendService.ready.value && route.path !== '/login', active => {
  if (active) startDiskSpaceMonitoring()
  else stopDiskSpaceMonitoring()
}, { immediate: true })
onUnmounted(() => { diskWarningDisposed = true; stopDiskSpaceMonitoring() })
watch(backendService.ready, async (ready, previous) => {
  if (!ready || previous || backendService.local) return
  // A restored transport does not imply the old authenticated session survived.
  try {
    const user = await refreshSession()
    if (!backendService.ready.value) return
    if (!user && route.path !== '/login') await router.replace('/login')
    else if (user && route.path === '/login' && route.query.reason === 'service') {
      const target = route.query.returnTo
      const resolved = typeof target === 'string' ? router.resolve(target) : undefined
      const isWorkstationTarget = resolved && (
        resolved.path === '/data-management' || resolved.matched.some(record =>
          record.path === '/workstation/patients' || record.path === '/workstation/data-management',
        )
      )
      await router.replace(isWorkstationTarget ? resolved.fullPath : '/workstation')
    }
  } catch {
    if (backendService.ready.value && route.path !== '/login') {
      await router.replace({ path: '/login', query: { reason: 'service', returnTo: route.fullPath } })
    }
  }
})
watch(() => route.path, path => {
  const workspace = path === '/workstation' || path.startsWith('/workstation/')
  if (path !== '/login' && !workspace) return
  void windows.setWorkspaceMode(workspace).catch(() => {
    AppMessage('error', '窗口尺寸切换失败，请重试')
  })
}, { immediate: true })
</script>

<template>
  <RouterView />
</template>

<style>
.application-connection-message { overflow-wrap: anywhere; font-size: var(--eeg-font-body-size); }
</style>
