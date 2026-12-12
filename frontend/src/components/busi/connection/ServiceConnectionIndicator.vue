<script setup lang="ts">
import { computed } from 'vue'
import { backendService } from '../../../stores/backendService'
import AppIcon from '../../common/AppIcon.vue'

withDefaults(defineProps<{ icon?: 'link' | 'workstation-service' }>(), { icon: 'link' })

const status = computed(() => backendService.state.value.status)
const label = computed(() => status.value === 'ready' ? '本地服务已连接'
  : status.value === 'failed' ? '本地服务未连接'
    : status.value === 'starting' ? '正在启动本地服务' : '本地服务检测中')
</script>

<template>
  <span class="service-link-indicator" :class="status" role="img" :aria-label="label">
    <ElBadge is-dot :type="status === 'ready' ? 'success' : 'danger'" class="service-link-badge"><AppIcon :name="icon" /></ElBadge>
  </span>
</template>

<style scoped>
.service-link-indicator { position: relative; display: grid; place-items: center; width: var(--eeg-control-height); height: var(--eeg-control-height); flex-shrink: 0; background: transparent; color: var(--eeg-color-secondary); }
.service-link-indicator .app-icon { width: var(--eeg-icon-default); height: var(--eeg-icon-default); }
.service-link-badge { display: flex; }
.service-link-badge :deep(.el-badge__content) { width: var(--eeg-space-8); height: var(--eeg-space-8); top: auto; bottom: calc(-1 * var(--eeg-space-4)); right: calc(-1 * var(--eeg-space-4)); transform: none; border: 2px solid var(--service-indicator-backdrop, var(--eeg-color-page)); padding: 0; box-sizing: content-box; }
.service-link-indicator.ready :deep(.el-badge__content) { background: var(--eeg-color-service-online); }
</style>
