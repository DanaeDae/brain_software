<script setup lang="ts">
import { onMounted, onUnmounted, ref, watch } from 'vue'
import { ElSwitch } from 'element-plus'
import 'element-plus/es/components/switch/style/css'
import { ApiError } from '../../../api/client'
import { showRequestFailure } from '../../../app/requestFeedback'
import { advancedAccessEnabled, canUseDebugMode, setDebugMode } from '../../../stores/auth'
import AppDialog from '../../common/AppDialog.vue'

const logo = ref<HTMLButtonElement>()
const open = ref(false)
const saving = ref(false)
let clicks = 0
let lastClick = 0

function trackLogoClicks(event: MouseEvent) {
  if (open.value || !canUseDebugMode.value ||
    !logo.value || !event.composedPath().includes(logo.value)) {
    clicks = 0
    return
  }
  const now = performance.now()
  clicks = now - lastClick > 500 ? 1 : clicks + 1
  lastClick = now
  if (clicks === 10) {
    clicks = 0
    open.value = true
  }
}

async function changeMode(value: boolean | string | number) {
  if (saving.value || typeof value !== 'boolean') return
  saving.value = true
  try {
    await setDebugMode(value)
  } catch (cause) {
    if (!(cause instanceof ApiError && cause.status === 401)) {
      showRequestFailure(cause, '调试暗门状态未能更新，请重试。')
    }
  } finally {
    saving.value = false
  }
}

watch(canUseDebugMode, allowed => {
  if (allowed) return
  open.value = false
  clicks = 0
})

onMounted(() => document.addEventListener('click', trackLogoClicks, true))
onUnmounted(() => document.removeEventListener('click', trackLogoClicks, true))
</script>

<template>
  <button ref="logo" class="workstation-brand" type="button" aria-label="脑电采集工作站">
    <img src="/aibletech-logo.svg" alt="AiBLETECH 爱博智能" /><span>脑电采集工作站</span>
  </button>
  <AppDialog v-if="canUseDebugMode && open" title="开启暗门调试模式" :busy="saving" @close="open = false">
    <template #content>
      <div class="workstation-debug-switch">
        <span>调试暗门</span>
        <ElSwitch :model-value="advancedAccessEnabled" :disabled="saving" aria-label="调试暗门"
          active-text="开启" inactive-text="关闭" inline-prompt @change="changeMode" />
      </div>
      <p class="workstation-debug-intro">开启后可使用以下功能</p>
      <ul class="workstation-debug-features">
        <li>扩展图表包含 FFT Plot、Band Power、Head Plot、Spectrogram。</li>
        <li>纵坐标模式支持固定量程和 Auto 自动缩放。</li>
        <li>标准带通方案可分别关闭低截止频率与高截止频率。</li>
        <li>滤波阶数可在 1–4 阶之间调整，默认 4 阶。</li>
        <li>实时采集支持暂停采集、继续采集，暂停时可框选测量波形。</li>
        <li>点击实时采集的「采集参数」或回放的「显示参数」标题，可切换逐周期峰峰值测量。</li>
        <li>暂停采集后，可在「硬件设置」中逐通道选择 Normal 或 Test 并发送。</li>
        <li>管理员可见三方对接管理、采集盒管理、本地服务管理、日志管理、消息中心。</li>
      </ul>
    </template>
  </AppDialog>
</template>

<style scoped>
.workstation-brand { border: 0; background: transparent; cursor: pointer; user-select: none; }
.workstation-brand:focus-visible { outline: 2px solid var(--eeg-color-brand-700); outline-offset: -2px; }
.workstation-debug-switch { display: flex; align-items: center; justify-content: space-between; gap: var(--eeg-space-16); }
.workstation-debug-intro { margin: var(--eeg-space-16) 0 var(--eeg-space-8); }
.workstation-debug-features { margin: 0; padding-inline-start: var(--eeg-space-20); line-height: var(--eeg-font-body-line); }
.workstation-debug-features li + li { margin-block-start: var(--eeg-space-8); }
</style>
