<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { Loading } from '@element-plus/icons-vue'
import { ElButton, ElDropdown, ElDropdownItem, ElDropdownMenu, ElIcon, ElTag } from 'element-plus'
import 'element-plus/es/components/icon/style/css'
import 'element-plus/es/components/dropdown/style/css'
import 'element-plus/es/components/dropdown-menu/style/css'
import 'element-plus/es/components/dropdown-item/style/css'
import 'element-plus/es/components/tag/style/css'
import AppIcon from '../../../common/AppIcon.vue'
import AcquisitionBatteryLevel from '../../acquisition/AcquisitionBatteryLevel.vue'
import { acquisitionBoxConnection, acquisitionBoxStartupFailed, disconnectAcquisitionBoxManually, reconnectAcquisitionBox } from '../../../../stores/acquisitionBoxConnection'

const props = withDefaults(defineProps<{
  showAcquisitionBox?: boolean
  beforeAcquisitionBoxDisconnect?: (deviceId: number) => Promise<boolean>
  acquisitionDevices?: { id: number; name: string; connected: boolean; previouslyConnected: boolean; tcpConnected?: boolean | null; batteryPercentage?: number | null; confirming?: boolean }[]
}>(), { showAcquisitionBox: false })
const emit = defineEmits<{ acquisitionSettings: [] }>()
const devices = computed(() => {
  if (props.acquisitionDevices) return props.acquisitionDevices.filter(device => device.connected || device.previouslyConnected)
  const current = acquisitionBoxConnection.value
  return current ? [current] : []
})
const connected = computed(() => devices.value.some(device => device.connected))
const tcpConnected = computed(() => {
  const device = devices.value.find(item => item.connected)
  return device?.tcpConnected ?? null
})
const confirming = computed(() => devices.value.some(device => device.confirming))
const showBadge = computed(() => devices.value.length > 0 ||
  (!props.acquisitionDevices && acquisitionBoxStartupFailed.value))
const statusLabel = computed(() => confirming.value ? '正在确认采集盒连接'
  : connected.value ? tcpConnected.value === true ? '采集盒已连接，数据通道已建立'
    : tcpConnected.value === false ? '采集盒已连接，数据通道未建立' : '采集盒已连接，数据通道状态未知'
    : showBadge.value ? '采集盒未连接' : '采集盒')
const dropdown = ref<InstanceType<typeof ElDropdown>>()
const trigger = ref<InstanceType<typeof ElButton>>()
const menu = ref<InstanceType<typeof ElDropdownMenu>>()
const menuOpen = ref(false)
const connectingDeviceId = ref<number | null>(null)
async function handleCommand(command: string | number) {
  if (command === 'settings') {
    dropdown.value?.handleClose()
    emit('acquisitionSettings')
    return
  }
  if (typeof command !== 'number' || connectingDeviceId.value !== null) return
  const device = devices.value.find(device => device.id === command)
  if (!device) return
  connectingDeviceId.value = command
  try {
    if (!device.connected) await reconnectAcquisitionBox(command)
    else if (acquisitionBoxConnection.value?.id === device.id) {
      await disconnectAcquisitionBoxManually(props.beforeAcquisitionBoxDisconnect)
    }
  } finally {
    connectingDeviceId.value = null
  }
}
let openingWithKeyboard = false
function openWithKeyboard() {
  openingWithKeyboard = true
  dropdown.value?.handleOpen()
}
async function visibilityChanged(visible: boolean) {
  menuOpen.value = visible
  if (visible && openingWithKeyboard) {
    openingWithKeyboard = false
    await nextTick()
    menu.value?.$el.querySelector('[role="menuitem"]')?.focus()
  }
}
function escape(event: KeyboardEvent) {
  if (event.key !== 'Escape' || !menuOpen.value) return
  dropdown.value?.handleClose()
  trigger.value?.ref?.focus()
}
const clock = ref(new Date())
let clockTimer: ReturnType<typeof setInterval>
const clockFormat = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })

onMounted(() => {
  document.addEventListener('keydown', escape)
  clockTimer = setInterval(() => { clock.value = new Date() }, 1000)
})
onUnmounted(() => { clearInterval(clockTimer); document.removeEventListener('keydown', escape) })
</script>
<template>
  <div class="titlebar-status">
    <slot name="before-acquisition-box" />
    <ElDropdown v-if="showAcquisitionBox" ref="dropdown" trigger="click" placement="bottom-end" size="default"
      :trigger-keys="[]" :show-arrow="false" :hide-on-click="false" :show-timeout="0" :hide-timeout="0" popper-class="acquisition-box-popup"
      @visible-change="visibilityChanged" @command="handleCommand">
      <ElButton ref="trigger" native-type="button" class="acquisition-box-trigger" aria-label="采集盒"
        :aria-expanded="menuOpen" :aria-description="showBadge ? statusLabel : undefined"
        @keydown.enter.prevent.stop="openWithKeyboard" @keydown.space.prevent.stop="openWithKeyboard" @keydown.down.prevent.stop="openWithKeyboard">
        <ElBadge is-dot :hidden="!showBadge" :type="confirming ? 'warning' : connected ? 'success' : 'danger'" class="acquisition-box-badge">
          <AppIcon name="workstation-acquisition-box" />
        </ElBadge>
      </ElButton>
      <template #dropdown>
        <ElDropdownMenu ref="menu" aria-label="采集盒">
          <ElDropdownItem v-for="device in devices" :key="device.id" :command="device.id"
            class="acquisition-box-device" :class="{ 'is-connected': device.connected }"
            :disabled="connectingDeviceId !== null" :aria-busy="connectingDeviceId === device.id"
            :aria-description="connectingDeviceId === device.id ? (device.connected ? '正在断开连接' : '正在连接') : device.connected ? '点击断开连接' : '点击连接'">
            <span class="acquisition-box-device-icon">
              <ElIcon v-if="connectingDeviceId === device.id" class="is-loading" size="var(--eeg-icon-default)" role="status" :aria-label="device.connected ? '正在断开采集盒' : '正在连接采集盒'"><Loading /></ElIcon>
              <AppIcon v-else name="workstation-acquisition-box" class="acquisition-box-device-glyph" />
              <span v-if="device.connected" class="acquisition-box-device-wifi" aria-hidden="true"><AppIcon name="wifi" /></span>
            </span>
            <span class="acquisition-box-device-name">{{ device.name }}</span>
            <ElTag v-if="device.connected && !device.confirming" type="success" class="acquisition-box-device-connection">
              <AppIcon name="acquisition-box-connected" />已连接
            </ElTag>
            <AcquisitionBatteryLevel v-if="device.connected" class="acquisition-box-device-state" appearance="menu" :percentage="device.batteryPercentage ?? null" />
          </ElDropdownItem>
          <ElDropdownItem command="settings" :divided="devices.length > 0">采集盒设置...</ElDropdownItem>
        </ElDropdownMenu>
      </template>
    </ElDropdown>
    <time :datetime="clock.toISOString()"><span>{{ clockFormat.format(clock) }}</span></time>
  </div>
</template>
<style scoped>
.titlebar-status { display: flex; align-items: center; gap: var(--titlebar-gap); white-space: nowrap; color: var(--eeg-color-secondary); font-size: var(--eeg-font-body-size); }
.titlebar-status time { display: inline-grid; place-items: center; text-align: center; font-variant-numeric: tabular-nums; }
.acquisition-box-trigger { width: var(--eeg-control-height); height: var(--eeg-control-height); padding: 0; margin: 0; border: 0; background: transparent; color: var(--eeg-color-secondary); border-radius: var(--eeg-radius-icon); }
.acquisition-box-trigger:hover, .acquisition-box-trigger[aria-expanded="true"] { background: var(--eeg-color-selected); color: var(--eeg-color-primary-text); }
.acquisition-box-trigger:focus-visible { outline: 2px solid var(--eeg-color-primary); outline-offset: var(--eeg-space-4); }
.acquisition-box-trigger .app-icon { width: var(--eeg-icon-default); height: var(--eeg-icon-default); }
.acquisition-box-badge { display: flex; }
.titlebar-status :deep(.acquisition-box-badge .el-badge__content) {
  width: var(--eeg-space-8);
  height: var(--eeg-space-8);
  top: auto;
  right: 0;
  bottom: 0;
  transform: none;
  border: 1px solid rgb(227 237 250 / 80%);
  padding: 0;
  box-sizing: border-box;
}
.titlebar-status :deep(.acquisition-box-badge .el-badge__content--success) {
  background: var(--eeg-color-service-online);
  box-shadow: 0 0 2px #19dc61;
}
@media (max-width: 640px) {
  .titlebar-status { flex-wrap: wrap; min-width: 0; max-width: 100%; }
}
</style>

<style>
.acquisition-box-popup.el-dropdown__popper {
  width: min(353px, calc(100vw - var(--eeg-space-32)));
  max-height: calc(100dvh - var(--eeg-space-32));
  overflow: auto;
  border-color: var(--eeg-color-brand-100);
  border-radius: var(--eeg-radius-control);
  box-shadow: var(--eeg-shadow-popup);
}
.acquisition-box-popup.el-dropdown__popper:has(.acquisition-box-device.is-connected) {
  width: min(437px, calc(100vw - var(--eeg-space-32)));
}
.acquisition-box-popup .el-dropdown-menu { padding: var(--eeg-space-12) var(--eeg-space-8); }
.acquisition-box-popup .el-dropdown-menu__item {
  min-height: var(--eeg-space-40);
  padding: var(--eeg-space-8) var(--eeg-space-8) var(--eeg-space-8) var(--eeg-space-12);
  color: var(--eeg-color-text-strong);
  font-size: var(--eeg-font-body-size);
  line-height: var(--eeg-font-size-20);
  border-radius: var(--eeg-radius-small);
}
.acquisition-box-popup .el-dropdown-menu__item--divided {
  margin: 0 var(--eeg-space-8) 0 var(--eeg-space-12);
  border-top-color: #f0f3f9;
}
.acquisition-box-device { gap: var(--eeg-space-12); }
.acquisition-box-device-icon {
  position: relative;
  display: grid;
  place-items: center;
  flex: none;
  width: var(--eeg-space-40);
  height: var(--eeg-space-40);
  border-radius: var(--eeg-radius-control);
  background: var(--eeg-color-disabled-bg);
  color: var(--eeg-color-secondary);
}
.acquisition-box-device-icon .el-icon { margin: 0; }
.acquisition-box-device-icon .acquisition-box-device-glyph { width: var(--eeg-icon-large); height: var(--eeg-icon-large); }
.acquisition-box-device.is-connected .acquisition-box-device-icon {
  background: linear-gradient(148deg, #3370ff, #62a9ff);
  color: var(--eeg-color-inverse);
}
.acquisition-box-device.is-connected .acquisition-box-device-glyph { opacity: .8; }
.acquisition-box-device-wifi {
  position: absolute;
  inset-inline-end: var(--eeg-space-4);
  inset-block-end: var(--eeg-space-4);
  display: grid;
  place-items: center;
  width: var(--eeg-icon-small);
  height: var(--eeg-icon-small);
  border: 1px solid var(--eeg-color-inverse);
  border-radius: 50%;
  background: linear-gradient(150deg, #73e5a1, #28b9ce);
}
.acquisition-box-device-wifi .app-icon { width: 12px; height: 12px; }
.acquisition-box-device-name {
  min-width: 0;
  font-size: var(--eeg-font-size-16);
  font-weight: 700;
  line-height: var(--eeg-font-size-24);
  white-space: normal;
  overflow-wrap: anywhere;
}
.acquisition-box-device-connection.el-tag {
  --el-tag-bg-color: var(--eeg-color-success-bg);
  --el-tag-text-color: var(--eeg-color-success);
  flex: none;
  height: var(--eeg-space-24);
  margin-inline-start: var(--eeg-space-4);
  border: 0;
  border-radius: 6px;
  padding-inline: calc(var(--eeg-space-12) / 2);
  font-size: var(--eeg-font-body-size);
}
.acquisition-box-device-connection .el-tag__content { display: inline-flex; align-items: center; }
.acquisition-box-device-state { flex: none; margin-inline-start: auto; }
</style>
