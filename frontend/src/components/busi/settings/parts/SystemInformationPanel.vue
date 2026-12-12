<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { Loading } from '@element-plus/icons-vue'
import { ElIcon } from 'element-plus'
import { hasGlobalRequestFeedback } from '../../../../app/requestFeedback'
import { AppMessage } from '../../../common/AppMessage'
import { readSystemInformation, type SystemInformation } from '../../../../platform/systemInformation'
const props = defineProps<{ active: boolean }>()
const emit = defineEmits<{ installedAt: [value: string | null] }>()
const info = ref<SystemInformation | null>(null)
const loading = ref(false)
const controller = new AbortController()
let failureMessage: ReturnType<typeof AppMessage> | undefined
onUnmounted(() => {
  controller.abort()
  failureMessage?.close()
})
async function load() {
  if (loading.value) return
  loading.value = true
  let globallyNotified = false
  const result = await readSystemInformation(controller.signal).catch(cause => {
    globallyNotified = hasGlobalRequestFeedback(cause)
    return null
  })
  if (controller.signal.aborted) return

  info.value = result
  emit('installedAt', result?.installed_at ?? null)
  loading.value = false
  const unsupportedInBrowser = !window.eegSystem && result?.reason === '系统信息读取仅支持 Windows'
  if (props.active && !globallyNotified && !unsupportedInBrowser && !rows.value.some(([, value]) => value)) {
    failureMessage = AppMessage('error', '系统信息获取失败，请重新打开设置后重试。')
  }
}
const rows = computed(() => [
  ['CPU', info.value?.cpu],
  ['内存', info.value?.memory_bytes ? `${(info.value.memory_bytes / 1024 ** 3).toFixed(2)} GB` : null],
  ['分辨率', info.value?.resolution],
  ['操作系统', info.value?.operating_system],
  ['装机时间', info.value?.installed_at ? new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
  }).format(new Date(info.value.installed_at)).replaceAll('/', '-') : null],
])
watch(() => props.active, active => {
  if (active) void load()
  else failureMessage?.close()
}, { immediate: true })
</script>
<template>
  <section class="settings-section system-information" aria-label="系统信息" :aria-busy="loading">
    <h3 class="app-section-title">系统信息</h3>
    <div v-if="loading" class="settings-loading settings-hint system-information-loading" role="status">
      <ElIcon class="is-loading" size="var(--eeg-icon-small)" aria-hidden="true"><Loading /></ElIcon>
      <span>正在读取系统信息…</span>
    </div>
    <ElDescriptions v-else :column="1" size="default" class="system-information-values">
      <ElDescriptionsItem v-for="[label, value] in rows" :key="label || ''" :label="label || ''">
        <span>{{ value || '—' }}</span>
      </ElDescriptionsItem>
    </ElDescriptions>
  </section>
</template>
<style scoped>
.system-information { margin-top: var(--eeg-space-24); }
.system-information-loading { display: flex; align-items: center; gap: var(--eeg-space-8); }
dl { margin: var(--eeg-space-16) 0 0; }
dl > div { display: grid; grid-template-columns: 80px minmax(0, 1fr); gap: var(--eeg-space-16); margin-top: var(--eeg-space-8); align-items: start; }
dt { padding-top: var(--eeg-space-8); }
dd { margin: 0; padding: var(--eeg-space-8) var(--eeg-space-12); border: 1px solid var(--eeg-color-divider); border-radius: var(--eeg-radius-small); background: var(--eeg-color-subtle); overflow-wrap: anywhere; white-space: pre-line; user-select: text; }
@media (max-width: 640px) { dl > div { grid-template-columns: minmax(0, 1fr); gap: var(--eeg-space-4); } }
</style>
