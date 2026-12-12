<script setup lang="ts">
import { ElButton, ElTooltip } from 'element-plus'
import AppIcon from '../../common/AppIcon.vue'

defineProps<{ active: boolean; disabled: boolean; disabledHint?: string }>()
const emit = defineEmits<{ toggle: [] }>()
</script>

<template>
  <ElTooltip :trigger-keys="[]" :content="(disabled && disabledHint) || '框选测量'" placement="bottom" popper-class="button-tooltip" :show-after="0">
    <span class="button-tooltip-trigger" :tabindex="disabled ? 0 : undefined">
      <ElButton class="icon-button playback-measure-toggle" native-type="button" aria-label="框选测量"
        :aria-pressed="active" :disabled="disabled" @click="emit('toggle')">
        <AppIcon name="ruler" class="playback-measure-icon" />
      </ElButton>
    </span>
  </ElTooltip>
</template>

<style scoped>
.playback-measure-toggle.el-button {
  padding: 0;
  border-radius: var(--eeg-radius-icon);
  background: var(--eeg-color-brand-50);
}
.playback-measure-toggle.el-button:not(:disabled):is(:hover, [aria-pressed="true"]) { background: var(--eeg-color-selected); }
.playback-measure-icon.app-icon { width: var(--eeg-space-24); height: var(--eeg-space-24); }
.playback-measure-toggle:disabled .playback-measure-icon { opacity: .5; }
</style>
