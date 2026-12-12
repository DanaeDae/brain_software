<script setup lang="ts">
import { ref } from 'vue'
import { ElSelect, selectProps, type SelectInstance } from 'element-plus'
import 'element-plus/es/components/select/style/css'
import '../../assets/tokens.css'

defineOptions({ inheritAttrs: false })
defineProps({ popperClass: selectProps.popperClass })

const select = ref<SelectInstance>()
defineExpose({ focus: () => select.value?.focus(), blur: () => select.value?.blur() })
</script>

<template>
  <ElSelect ref="select" class="app-select app-field-focus" fit-input-width :show-arrow="false" :offset="4"
    v-bind="$attrs" :popper-class="['app-select-popper', popperClass]">
    <template v-for="(_, name) in $slots" #[name]="slotProps">
      <slot :name="name" v-bind="slotProps ?? {}" />
    </template>
    <template v-if="!$slots.label" #label="{ label }"><span class="app-select-value">{{ label }}</span></template>
  </ElSelect>
</template>

<style scoped>
.app-select {
  --el-border-color: var(--eeg-color-input-border-mastergo);
  --el-color-primary: var(--eeg-color-brand-500);
  --el-fill-color-blank: #fafbfc;
  --el-text-color-regular: var(--eeg-color-text-strong);
  font-family: "Microsoft YaHei UI", var(--eeg-font-family);
}
.app-select :deep(.el-select__wrapper) {
  min-height: var(--eeg-control-large);
  padding: var(--eeg-space-4) var(--eeg-space-8);
  padding-inline-start: calc(var(--eeg-space-12) + var(--eeg-space-4) / 2);
  border-radius: var(--eeg-radius-control);
  font-size: var(--eeg-font-body-size);
  line-height: var(--eeg-font-size-20);
}
.app-select :deep(.el-select__input:focus-visible) { outline: none; }
.app-select :deep(.el-select__wrapper:not(.is-filterable, .is-disabled) .el-select__placeholder .app-select-value) {
  color: var(--eeg-color-text-strong);
}
.app-select :deep(.el-select__suffix) { min-width: var(--eeg-icon-default); justify-content: center; }
.app-select :deep(.el-select__caret) { color: var(--eeg-color-disabled); }
</style>

<style>
.app-select-popper.el-popper {
  --el-color-primary: var(--eeg-color-brand-500);
  max-width: calc(100vw - var(--eeg-space-32));
  border-color: var(--eeg-color-brand-100);
  border-radius: var(--eeg-radius-control);
  background: var(--eeg-color-surface);
  box-shadow: 0 8px 11px -4px rgb(45 54 67 / 4%), 0 20px 24px -4px rgb(45 54 67 / 4%);
  font-family: "Microsoft YaHei UI", var(--eeg-font-family);
}
.app-select-popper .el-select-dropdown__list {
  padding-block: calc(var(--eeg-space-8) + var(--eeg-space-4) / 2);
}
.app-select-popper .el-select-dropdown__item {
  display: flex;
  align-items: center;
  height: auto;
  min-height: var(--eeg-space-36);
  padding: var(--eeg-space-4) var(--eeg-space-16) var(--eeg-space-4) var(--eeg-space-20);
  color: var(--eeg-color-text-strong);
  font-size: var(--eeg-font-body-size);
  font-weight: 400;
  line-height: var(--eeg-font-body-line);
  white-space: normal;
  overflow-wrap: anywhere;
}
.app-select-popper .el-select-dropdown.is-multiple .el-select-dropdown__item { padding-inline-end: var(--eeg-space-40); }
.app-select-popper .el-select-dropdown__item.is-disabled { color: var(--el-text-color-placeholder); }
.app-select-popper .el-select-dropdown__item.is-hovering:not(.is-disabled) { background: #f9fafb; }
.app-select-popper .el-select-dropdown__item.is-selected:not(.is-disabled) {
  color: var(--eeg-color-brand-500);
  font-weight: 400;
  background: #f2f5ff;
}
.app-select-popper .el-select-dropdown__item:active:not(.is-disabled) { background: var(--eeg-color-brand-100); }
</style>
