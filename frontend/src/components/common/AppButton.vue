<script setup lang="ts">
import { ref } from 'vue'
import { ElButton, type ButtonInstance } from 'element-plus'
import 'element-plus/es/components/button/style/css'
import '../../assets/tokens.css'

defineProps<{ appearance?: 'default' | 'outline' | 'primary' }>()

const button = ref<ButtonInstance>()
defineExpose({ focus: () => button.value?.ref?.focus() })
</script>

<template>
  <ElButton ref="button" :class="{
    'app-button--outline': appearance === 'outline',
    'app-button--primary': appearance === 'primary',
  }">
    <template v-if="$slots.default" #default><slot /></template>
    <template v-if="$slots.icon" #icon><slot name="icon" /></template>
    <template v-if="$slots.loading" #loading><slot name="loading" /></template>
  </ElButton>
</template>

<style scoped>
.el-button:is(.app-button--outline, .app-button--primary) {
  --el-button-hover-text-color: var(--el-button-text-color);
  --el-button-active-text-color: var(--el-button-text-color);
  height: var(--eeg-control-large);
  padding-inline: var(--eeg-space-20);
  border-radius: var(--eeg-radius-control);
  font-family: "Microsoft YaHei UI", var(--eeg-font-family);
  font-size: var(--eeg-font-body-size);
  font-weight: bold;
  line-height: var(--eeg-font-control-line);
}
.el-button:is(.app-button--outline, .app-button--primary).el-button--large {
  height: calc(var(--eeg-font-control-line) + var(--eeg-space-20) + 2px);
  font-size: var(--eeg-font-size-16);
}
.el-button:is(.app-button--outline, .app-button--primary) > :deep(.el-icon) {
  flex-shrink: 0;
  font-size: var(--eeg-font-size-16);
}
.el-button:is(.app-button--outline, .app-button--primary) > :deep(.el-icon + span) {
  margin: 0;
  margin-inline-start: var(--eeg-space-4);
}
.el-button.app-button--outline {
  --el-button-text-color: var(--eeg-color-text-strong);
  --el-button-bg-color: var(--eeg-color-surface);
  --el-button-border-color: var(--eeg-color-border-light);
  --el-button-hover-bg-color: var(--eeg-color-selected);
  --el-button-hover-border-color: var(--el-button-border-color);
  --el-button-active-bg-color: var(--eeg-color-page);
  --el-button-active-border-color: var(--el-button-border-color);
  --el-button-disabled-text-color: var(--eeg-color-text-placeholder);
  --el-button-disabled-bg-color: var(--el-button-bg-color);
  --el-button-disabled-border-color: var(--el-button-border-color);
}
.el-button.app-button--primary {
  --el-button-text-color: var(--eeg-color-inverse);
  --el-button-bg-color: var(--eeg-color-brand-500);
  --el-button-border-color: var(--el-button-bg-color);
  --el-button-hover-bg-color: var(--eeg-color-brand-700);
  --el-button-hover-border-color: var(--el-button-hover-bg-color);
  --el-button-active-bg-color: var(--eeg-color-brand-600);
  --el-button-active-border-color: var(--el-button-active-bg-color);
  --el-button-disabled-text-color: var(--eeg-color-disabled);
  --el-button-disabled-bg-color: var(--eeg-color-disabled-bg);
  --el-button-disabled-border-color: var(--eeg-color-divider);
}
</style>
