<script setup lang="ts">
import { useId } from 'vue'
import AppDateInput from './AppDateInput.vue'

const start = defineModel<string>('start', { required: true })
const end = defineModel<string>('end', { required: true })
withDefaults(defineProps<{ disabled?: boolean; clearable?: boolean }>(), { clearable: true })
const emit = defineEmits<{ 'start-validity': [valid: boolean]; 'end-validity': [valid: boolean] }>()
const id = useId()
</script>

<template>
  <div class="app-date-range app-field-focus" role="group" aria-label="日期范围" :class="{ 'is-disabled': disabled }">
    <AppDateInput :id="`${id}-start`" v-model="start" aria-label="开始日期" placeholder="开始日期" :disabled="disabled"
      :clearable="clearable" :show-focus-ring="false" @validity-change="emit('start-validity', $event)" />
    <span class="app-date-range-separator" aria-hidden="true">至</span>
    <AppDateInput class="app-date-range-end" :id="`${id}-end`" v-model="end" aria-label="结束日期" placeholder="结束日期"
      :disabled="disabled" :clearable="clearable" :show-focus-ring="false" @validity-change="emit('end-validity', $event)" />
  </div>
</template>

<style scoped>
.app-date-range {
  --el-text-color-placeholder: var(--eeg-color-text-placeholder);
  display: grid;
  grid-template-columns: minmax(0, 1fr) var(--eeg-space-24) minmax(0, 1fr);
  width: var(--eeg-layout-date-range);
  max-width: 100%;
  min-height: var(--eeg-control-large);
  background: var(--eeg-color-surface-mastergo);
  border-radius: var(--eeg-radius-control);
  font-family: "Microsoft YaHei UI", var(--eeg-font-family);
}
.app-date-range.is-disabled { opacity: .6; }
.app-date-range-separator {
  line-height: var(--eeg-control-large);
  text-align: center;
  color: var(--eeg-color-text-muted);
  font-size: var(--eeg-font-caption-size);
}
.app-date-range :deep(.el-date-editor.el-input) { display: flex; width: 100%; height: var(--eeg-control-large); }
.app-date-range :deep(.el-input__wrapper) {
  min-width: 0;
  min-height: var(--eeg-control-large);
  padding-inline: var(--eeg-space-12);
  background: transparent;
  box-shadow: none;
}
.app-date-range :deep(.el-input__wrapper:focus-within) { outline: none; }
.app-date-range :deep(.el-input__inner) { text-align: center; }
.app-date-range :deep(.el-input__prefix) { color: var(--eeg-color-text-strong); }
.app-date-range-end :deep(.el-input__prefix) { display: none; }
.app-date-range :deep(.date-input-error) { padding: 0 var(--eeg-space-8) var(--eeg-space-4); }
@media (max-width: 479px) {
  .app-date-range { grid-template-columns: minmax(0, 1fr); }
  .app-date-range-separator { display: none; }
  .app-date-range :deep(.el-input__inner) { text-align: start; }
  .app-date-range-end :deep(.el-input__prefix) { display: inline-flex; }
}
</style>
