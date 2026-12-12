<script setup lang="ts">
import { computed } from 'vue'
import type { ReleaseInfo } from '../../../../types/settings'

const props = defineProps<{ version: ReleaseInfo | null; versionLoading: boolean; installedAt: string | null }>()
const currentUpdate = computed(() => {
  const version = props.version
  return version?.update_history?.find(entry => entry.version === version.product_version)
})
const releaseTime = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
})
function formatReleaseTime(value: string) {
  return releaseTime.format(new Date(value)).replaceAll('/', '-')
}
</script>

<template>
    <section class="settings-section settings-system-info" aria-labelledby="settings-info-title">
      <h3 id="settings-info-title" class="app-section-title">版本信息</h3>
      <div v-if="versionLoading" v-loading="versionLoading" class="settings-loading" role="status"><span class="settings-hint">正在读取版本信息…</span></div>
      <template v-else-if="version">
        <ElDescriptions size="default" class="settings-info-grid" :column="1">
          <ElDescriptionsItem label="软件版本">V{{ version.product_version }}</ElDescriptionsItem>
          <ElDescriptionsItem label="更新时间">{{ installedAt ? formatReleaseTime(installedAt) : '—' }}</ElDescriptionsItem>
        </ElDescriptions>
        <section class="update-history" aria-labelledby="settings-update-history-title">
          <h4 id="settings-update-history-title">更新记录</h4>
          <article v-if="currentUpdate">
            <time v-if="currentUpdate.released_at" :datetime="currentUpdate.released_at">{{ formatReleaseTime(currentUpdate.released_at) }}</time>
            <ol>
              <li v-for="(change, index) in currentUpdate.changes" :key="index">{{ change }}</li>
            </ol>
          </article>
          <p v-else class="settings-hint">暂无更新记录</p>
        </section>
      </template>
    </section>
</template>

<style scoped>
.settings-system-info { border-top: 1px solid var(--eeg-color-divider); }
.update-history { margin-top: var(--eeg-space-16); overflow-wrap: anywhere; }
.update-history h4 { font-size: var(--eeg-font-body-size); margin: 0 0 var(--eeg-space-8); }
.update-history time { color: var(--eeg-color-secondary); }
.update-history ol { margin: var(--eeg-space-4) 0 0; padding-inline-start: var(--eeg-space-24); }
.update-history li + li { margin-top: var(--eeg-space-4); }
</style>
