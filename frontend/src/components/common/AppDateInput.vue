<script setup lang="ts">
import { ref, watch } from 'vue'
import { ElDatePicker } from 'element-plus'
import 'element-plus/es/components/date-picker/style/css'

const props = withDefaults(defineProps<{
  modelValue: string | null
  id: string
  ariaLabel?: string
  placeholder?: string
  disabled?: boolean
  clearable?: boolean
  disabledDate?: (date: Date) => boolean
  showFocusRing?: boolean
}>(), { placeholder: 'YYYY-MM-DD', clearable: true, showFocusRing: true })
const emit = defineEmits<{ 'update:modelValue': [value: string]; 'validity-change': [valid: boolean] }>()
const root = ref<HTMLElement>()
const error = ref('')
const invalidDraft = ref(false)
let typedCommit = false
const invalidMessage = '请输入有效日期（YYYY-MM-DD），或清空后重新选择'

function strictDate(value: string) {
  if (!value) return true
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false
  const [year, month, day] = value.split('-').map(Number) as [number, number, number]
  const date = new Date(0)
  date.setFullYear(year, month - 1, day)
  return year >= 1 && date.getFullYear() === year && date.getMonth() === month - 1 && date.getDate() === day
}

function inspectInput(event: Event) {
  if (!(event.target instanceof HTMLInputElement)) return
  invalidDraft.value = !strictDate(event.target.value)
  event.target.setCustomValidity(invalidDraft.value ? invalidMessage : '')
  emit('validity-change', !invalidDraft.value)
  if (!invalidDraft.value) error.value = ''
}

// Capture raw text before the picker can normalize overflowing month/day values.
// The matching bubble phase ends this native-edit transaction; calendar picks
// are separate component updates and can always repair an invalid draft.
function beginCommit() { typedCommit = true; if (invalidDraft.value) error.value = invalidMessage }
function endCommit() { typedCommit = false }
function enter(event: KeyboardEvent) {
  if (invalidDraft.value) { error.value = invalidMessage; event.preventDefault(); event.stopPropagation() }
}
function clearError() {
  invalidDraft.value = false
  error.value = ''
  root.value?.querySelector('input')?.setCustomValidity('')
  emit('validity-change', true)
}
function update(value: string | null) {
  if (typedCommit && invalidDraft.value) return
  clearError()
  emit('update:modelValue', value || '')
}
watch(() => props.modelValue, clearError)
</script>

<template>
  <div ref="root" class="app-date-input" @input.capture="inspectInput" @focus.capture="inspectInput"
    @change.capture="beginCommit" @change="endCommit" @blur.capture="beginCommit"
    @focusout="endCommit" @keydown.enter.capture="enter">
    <ElDatePicker :id="id" :model-value="modelValue || ''" type="date" :class="{ 'app-field-focus': showFocusRing }"
      format="YYYY-MM-DD" value-format="YYYY-MM-DD" :placeholder="placeholder" popper-class="app-date-popper"
      :aria-label="ariaLabel" :aria-invalid="invalidDraft" :aria-describedby="error ? `${id}-error` : undefined"
      :disabled="disabled" :disabled-date="disabledDate" :clearable="clearable" @update:model-value="update" @clear="clearError" />
    <p v-if="error" :id="`${id}-error`" class="date-input-error" role="alert">{{ error }}</p>
  </div>
</template>

<style>
/* The panel is teleported to body, so scope overrides by its own popper class. */
.app-date-popper {
  --el-font-size-base: var(--eeg-font-body-size);
  --el-datepicker-text-color: var(--eeg-color-secondary);
  --el-datepicker-header-text-color: var(--eeg-color-secondary);
  --el-datepicker-active-color: var(--eeg-color-primary);
  --el-datepicker-hover-text-color: var(--eeg-color-primary);
  font-family: var(--eeg-font-family);
  font-size: var(--eeg-font-body-size);
  letter-spacing: normal;
}
.app-date-popper.el-popper { border-color: var(--eeg-color-divider); border-radius: var(--eeg-radius-panel); box-shadow: var(--eeg-shadow-popup); }
.app-date-popper .el-date-picker { font-size: var(--eeg-font-body-size); line-height: var(--eeg-font-body-line); width: 320px; max-width: calc(100vw - 2 * var(--eeg-space-panel)); }
.app-date-popper .el-date-picker .el-picker-panel__content { width: auto; margin: var(--eeg-space-panel); }
.app-date-popper .el-date-picker__header { padding: 0; line-height: var(--eeg-font-body-line); margin: var(--eeg-space-panel) var(--eeg-space-panel) 0; }
.app-date-popper .el-date-picker__header-label { padding: 0 var(--eeg-space-4); font-size: var(--eeg-font-body-size); font-weight: 500; line-height: var(--eeg-font-body-line); letter-spacing: normal; }
.app-date-popper .el-picker-panel__icon-btn { margin-top: 0; padding: 0; font-size: var(--eeg-font-body-size); width: 32px; height: 32px; line-height: 32px; }
.app-date-popper .el-date-table { font-size: var(--eeg-font-body-size); }
.app-date-popper .el-date-table th { padding: 0; font-size: var(--eeg-font-body-size); font-weight: 400; height: 32px; }
.app-date-popper .el-date-table td { padding: 0; height: 40px; }
.app-date-popper .el-date-table td .el-date-table-cell { height: 40px; padding: var(--eeg-space-4) 0; }
.app-date-popper .el-date-table td .el-date-table-cell__text { font-size: var(--eeg-font-body-size); width: 32px; height: 32px; line-height: 32px; }
.app-date-popper .el-year-table, .app-date-popper .el-month-table { font-size: var(--eeg-font-body-size); }
.app-date-popper .el-year-table td, .app-date-popper .el-month-table td { padding: var(--eeg-space-4) 0; }
.app-date-popper .el-year-table td .el-date-table-cell,
.app-date-popper .el-month-table td .el-date-table-cell { padding: var(--eeg-space-4) 0; height: 40px; }
.app-date-popper .el-year-table td .el-date-table-cell__text,
.app-date-popper .el-month-table td .el-date-table-cell__text { font-size: var(--eeg-font-body-size); width: 48px; height: 32px; line-height: 32px; }
</style>
