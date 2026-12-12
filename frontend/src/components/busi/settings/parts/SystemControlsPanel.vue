<script setup lang="ts">
import { computed, watch, onUnmounted, ref } from 'vue'
import { ElSlider } from 'element-plus'
import 'element-plus/es/components/slider/style/css'
import { showRequestFailure } from '../../../../app/requestFeedback'
import AppIcon from '../../../common/AppIcon.vue'
import { useSystemControls } from './useSystemControls'
import SystemInformationPanel from './SystemInformationPanel.vue'
import { readDiskInformation, type DiskInformation } from '../../../../platform/systemInformation'
const props = defineProps<{ active: boolean; blocked: boolean }>()
const emit = defineEmits<{ busy: [busy: boolean]; installedAt: [value: string | null] }>()
const { state, loading, applying, busy, volumeDraft, brightnessDraft,
  display, canVolume, canBrightness, enqueue } = useSystemControls(() => props.active, () => props.blocked)
const disk = ref<DiskInformation | null>(null)
const diskLoading = ref(false)
let disposed = false
async function loadDisk() {
  if (diskLoading.value) return
  diskLoading.value = true
  try { const value = await readDiskInformation(); if (!disposed) disk.value = value }
  catch (cause) {
    if (!disposed) {
      disk.value = null
      showRequestFailure(cause, '磁盘空间读取失败，请重新打开设置。')
    }
  }
  finally { if (!disposed) diskLoading.value = false }
}
const size = (bytes: number | undefined) => bytes === undefined ? '—' : `${(bytes / 1024 ** 3).toFixed(2)} GB`
const diskUsagePercent = computed(() => disk.value?.total_bytes
  ? Math.min(100, Math.max(0, disk.value.used_bytes / disk.value.total_bytes * 100)) : 0)
const diskUsageLabel = computed(() => diskUsagePercent.value >= 25 ? `已用 ${diskUsagePercent.value.toFixed(1)}%` : '')
watch(() => props.active, active => { if (active) void loadDisk() }, { immediate: true })
watch(busy, value => emit('busy', value), { immediate: true, flush: 'sync' })
onUnmounted(() => { disposed = true; emit('busy', false) })
</script>
<template>
  <div>
  <section class="settings-section system-controls" role="region" aria-label="系统控制" :aria-busy="loading || applying">
    <h3 class="app-section-title">系统设置</h3>
    <div v-if="loading" v-loading="loading" class="settings-loading" role="status"><span class="settings-hint">正在读取系统状态…</span></div>
    <div class="settings-control-grid">
      <div class="settings-control-field">
        <div class="settings-control-caption">
          <span>系统音量</span><small v-if="volumeDraft !== null">{{ volumeDraft }}%</small>
        </div>
        <div class="settings-control-row">
          <AppIcon name="settings-volume-min" />
          <ElSlider :model-value="volumeDraft ?? 0" :disabled="!canVolume" :show-tooltip="canVolume" aria-label="系统音量" @input="enqueue('volume', $event)" />
          <AppIcon name="settings-volume-max" />
        </div>
        <p v-if="state?.volume.muted" class="settings-hint controls-detail">已静音</p>
        <p v-if="state?.platform === 'win32' && !state.volume.supported" class="settings-hint controls-detail">{{ state.volume.reason }}</p>
      </div>
      <div class="settings-control-field">
        <div class="settings-control-caption">
          <span>屏幕亮度</span><small v-if="brightnessDraft !== null">{{ brightnessDraft }}%</small>
        </div>
        <div class="settings-control-row">
          <AppIcon name="settings-brightness-min" />
          <ElSlider :model-value="brightnessDraft ?? 0" :disabled="!canBrightness" :show-tooltip="canBrightness" aria-label="屏幕亮度" @input="enqueue('brightness', $event)" />
          <AppIcon name="settings-brightness-max" />
        </div>
        <p v-if="state?.platform === 'win32' && !display" class="settings-hint controls-detail">{{ state.brightness_reason || state.displays[0]?.reason || '没有可调节亮度的显示器' }}</p>
      </div>
    </div>
    <div class="settings-disk-row">
      <div class="settings-disk-summary">
        <span>磁盘空间</span>
        <div>
          <span>已用 {{ size(disk?.used_bytes) }} / {{ size(disk?.total_bytes) }}</span>
          <strong>可用 {{ size(disk?.available_bytes) }}</strong>
        </div>
      </div>
      <div class="settings-disk-progress" aria-hidden="true"><span :style="{ width: `${diskUsagePercent}%` }">{{ diskUsageLabel }}</span></div>
      <small v-if="diskLoading">读取中</small>
    </div>
  </section>
  <SystemInformationPanel :active="active" @installed-at="emit('installedAt', $event)" />
  </div>
</template>
