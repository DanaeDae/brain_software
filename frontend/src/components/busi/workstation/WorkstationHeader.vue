<script setup lang="ts">
import { computed, defineAsyncComponent, onMounted, onUnmounted, ref } from 'vue'
import { windows } from '../../../platform/windows.js'
import { useWindowDrag } from '../../../platform/useWindowDrag'
import { ApiError } from '../../../api/client'
import { showRequestFailure } from '../../../app/requestFeedback'
import { AppMessage } from '../../common/AppMessage'
import AppIcon from '../../common/AppIcon.vue'
import WorkstationStatus from './parts/WorkstationStatus.vue'
import { currentUser, signOut } from '../../../stores/auth'
import AccountMenu from './AccountMenu.vue'
import { useRoute, useRouter } from 'vue-router'
import { ElTooltip } from 'element-plus'
import 'element-plus/es/components/tooltip/style/css'
const router = useRouter()
const route = useRoute()
const adminPage = computed(() => route.path === '/admin' || route.path.startsWith('/admin/'))
const workstationSection = computed(() => route.matched.find(record =>
  record.path === '/workstation/patients' || record.path === '/workstation/data-management',
)?.path)
const detailTitle = computed(() => typeof route.meta.workstationDetail === 'string' ? route.meta.workstationDetail : undefined)
const section = computed(() => {
  if (adminPage.value) return '管理员后台'
  if (workstationSection.value === '/workstation/patients') return '数据采集'
  if (workstationSection.value === '/workstation/data-management') return '数据管理'
})
const breadcrumbItems = computed(() => section.value
  ? ['工作站', section.value, ...(detailTitle.value ? [detailTitle.value] : [])] : [])
const backLabel = computed(() => detailTitle.value && section.value ? `返回${section.value}` : undefined)
function returnToSection() {
  const target = workstationSection.value
  if (!target) return
  if (router.options.history.state.back === target) router.back()
  else void router.replace(target)
}
defineProps<{
  showAcquisitionBox?: boolean
  showSystemSettings?: boolean
  settingsDisabled?: boolean
  beforeAcquisitionBoxDisconnect?: (deviceId: number) => Promise<boolean>
}>()
const emit = defineEmits<{ acquisitionSettings: []; systemSettings: []; settingsClosed: [] }>()
const SettingsDialog = defineAsyncComponent(() => import('../settings/SettingsDialog.vue'))
const adminSettingsTab = ref<'acquisition' | 'system' | null>(null)
function openAcquisitionSettings() {
  if (adminPage.value) adminSettingsTab.value = 'acquisition'
  else emit('acquisitionSettings')
}
function openSystemSettings() {
  if (adminPage.value) adminSettingsTab.value = 'system'
  else emit('systemSettings')
}
function closeAdminSettings() {
  adminSettingsTab.value = null
  emit('settingsClosed')
}
const windowState = ref(windows.getState())
const accountBusy = ref(false)
async function logout() {
  if (accountBusy.value) return
  accountBusy.value = true
  try { await signOut(); await router.replace('/login') }
  catch (error) { if (!(error instanceof ApiError && error.status === 401)) showRequestFailure(error, '退出登录失败，请重试') }
  finally { accountBusy.value = false }
}
const unavailable = computed(() => !windowState.value.available || windowState.value.busy)
const windowControls = computed(() => [
  { action: 'toggleTopmost', label: windowState.value.topmost ? '取消置顶' : '置顶', icon: 'pin' },
  { action: 'minimize', label: '最小化', icon: 'minimize' },
  { action: 'toggleMaximize', label: windowState.value.maximized ? '还原' : '最大化', icon: windowState.value.maximized ? 'restore' : 'maximize' },
  { action: 'hide', label: '关闭窗口', icon: 'close' },
] as const)
const unsubscribe = windows.subscribe(state => { windowState.value = state })
onUnmounted(unsubscribe)
const { prepareDrag, cancelDrag } = useWindowDrag(() => { AppMessage('error', '窗口拖动失败，请重试') })
async function connectNative() {
  try { await windows.connect() } catch (error) { AppMessage('error', '窗口操作失败，请重试') }
}
onMounted(connectNative)
async function control(action: 'toggleTopmost' | 'minimize' | 'toggleMaximize' | 'hide') {
  if (windowState.value.busy) return
  if (!windowState.value.available) {
    if (windowState.value.error) AppMessage('error', '窗口连接失败，请重试')
    else AppMessage('warning', '浏览器不支持该功能')
    return
  }
  try { await windows[action]() } catch (error) { AppMessage('error', '窗口操作失败，请重试') }
}
function toggleFromTitlebar(event: MouseEvent) {
  if (unavailable.value || (event.target as Element).closest('button, a, input, [role="button"], [tabindex]')) return
  cancelDrag()
  void control('toggleMaximize')
}
</script>

<template>
  <header class="client-header client-titlebar" aria-label="顶部操作栏" @dblclick="toggleFromTitlebar">
    <div v-if="$slots.leading || breadcrumbItems.length" class="titlebar-leading">
      <slot name="leading" />
      <ElTooltip v-if="backLabel" :content="backLabel" :trigger="['hover', 'focus']" :trigger-keys="[]"
        placement="bottom" popper-class="button-tooltip" :show-after="0">
        <ElButton class="window-control titlebar-back" native-type="button" :aria-label="backLabel" @click="returnToSection">
          <AppIcon name="admin-back" />
        </ElButton>
      </ElTooltip>
      <ElBreadcrumb v-if="breadcrumbItems.length" aria-label="面包屑" class="flow-breadcrumb"
        :class="{ 'flow-breadcrumb--admin': adminPage, 'flow-breadcrumb--detail': detailTitle }">
        <span v-for="(label, index) in breadcrumbItems" :key="label" class="breadcrumb-item">
          <span v-if="index > 0" class="breadcrumb-separator" aria-hidden="true">/</span>
          <span class="breadcrumb-label" :aria-current="index === breadcrumbItems.length - 1 ? 'page' : undefined">{{ label }}</span>
        </span>
      </ElBreadcrumb>
    </div>
    <div class="titlebar-drag-region" aria-hidden="true" @mousedown="prepareDrag" />
    <div class="titlebar-actions">
      <div v-if="currentUser?.role === 'admin'" class="titlebar-admin-entry">
        <ElTooltip content="管理后台" :trigger="['hover', 'focus']" :trigger-keys="[]"
          placement="bottom" popper-class="button-tooltip" :show-after="0" :hide-after="0">
          <ElButton class="window-control" native-type="button" aria-label="管理后台" @click="router.push('/admin')">
            <AppIcon name="home" class="admin-home-icon" />
          </ElButton>
        </ElTooltip>
        <span class="titlebar-divider" aria-hidden="true" />
      </div>
      <WorkstationStatus :show-acquisition-box="showAcquisitionBox || adminPage"
        :before-acquisition-box-disconnect="beforeAcquisitionBoxDisconnect" @acquisition-settings="openAcquisitionSettings">
        <template #before-acquisition-box>
          <ElTooltip v-if="showSystemSettings || adminPage" content="设置" :trigger="['hover', 'focus']" :trigger-keys="[]"
            placement="bottom" popper-class="button-tooltip" :show-after="0" :hide-after="0">
            <ElButton class="window-control" native-type="button" aria-label="设置" aria-haspopup="dialog"
              :disabled="settingsDisabled" @click="openSystemSettings"><AppIcon name="workstation-settings" /></ElButton>
          </ElTooltip>
        </template>
      </WorkstationStatus>
      <slot name="account"><AccountMenu v-if="currentUser" :busy="accountBusy" @logout="logout" /></slot>
      <div v-if="windowState.desktop" class="window-controls" role="group" aria-label="窗口操作">
        <span class="titlebar-divider" aria-hidden="true" />
        <ElTooltip v-for="item in windowControls" :key="item.action" :content="item.action === 'hide' ? '隐藏到托盘' : item.label"
          :trigger="['hover', 'focus']" :trigger-keys="[]" placement="bottom" popper-class="button-tooltip" :show-after="0">
          <ElButton class="window-control" :class="{ 'window-close': item.action === 'hide' }" native-type="button"
            :disabled="windowState.busy" :aria-label="item.label" :aria-pressed="item.action === 'toggleTopmost' ? windowState.topmost : undefined"
            @click="control(item.action)">
            <AppIcon :name="item.icon" :class="{ 'titlebar-pin-icon': item.action === 'toggleTopmost' }" />
          </ElButton>
        </ElTooltip>
      </div>
    </div>
    <SettingsDialog v-if="adminSettingsTab" :initial-tab="adminSettingsTab" :account-busy="accountBusy"
      @logout="logout" @close="closeAdminSettings" />
  </header>
</template>

<style scoped>
.titlebar-leading { display: flex; align-items: center; gap: var(--eeg-space-8); min-width: 0; }
.titlebar-leading .titlebar-back.el-button { width: var(--eeg-space-28); height: var(--eeg-space-28); flex: none; }
.titlebar-leading .titlebar-back .app-icon { width: var(--eeg-space-28); height: var(--eeg-space-28); }
.flow-breadcrumb, .breadcrumb-item { display: flex; align-items: center; gap: var(--breadcrumb-gap); }
.flow-breadcrumb {
  --breadcrumb-gap: var(--eeg-space-4);
  flex-wrap: wrap;
  color: var(--eeg-color-breadcrumb-ancestor);
  font-family: var(--eeg-font-family);
  font-size: var(--eeg-font-size-18);
  font-weight: 400;
  line-height: var(--eeg-font-page-line);
}
.flow-breadcrumb--admin { --breadcrumb-gap: var(--eeg-space-8); line-height: var(--eeg-font-control-line); }
.flow-breadcrumb--detail { --breadcrumb-gap: var(--eeg-space-8); }
.breadcrumb-label { white-space: nowrap; }
.breadcrumb-label[aria-current="page"] { color: var(--eeg-color-inverse); font-weight: 700; }
.breadcrumb-item:last-child .breadcrumb-separator { color: var(--eeg-color-inverse); }
</style>
