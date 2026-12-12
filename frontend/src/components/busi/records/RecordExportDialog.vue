<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import AppButton from '../../common/AppButton.vue'
import AppDialog from '../../common/AppDialog.vue'
import AppIcon from '../../common/AppIcon.vue'
import edfCover from '../../../assets/record-export/edf.png'
import bdfCover from '../../../assets/record-export/bdf.png'
import '../../../assets/task-progress.css'
import { useRecordExport } from '../../../stores/useRecordExport'
import { AppMessage } from '../../common/AppMessage'
import type { Examination } from '../../../types/patients'
import type { ExportFormat } from '../../../types/exports'

const props = defineProps<{ records: Examination[] }>()
const emit = defineEmits<{ close: [] }>()
const formats = [
  { value: 'edf', label: 'EDF', description: '16 位 · 兼容常用脑电分析软件', cover: edfCover },
  { value: 'bdf', label: 'BDF', description: '24 位 · 保留更高的采样幅值精度', cover: bdfCover },
] as const
const format = ref<ExportFormat>('edf')
const closing = ref(false)
const { phase, choosing, running, saving, error, progress, start, cancel, dispose } = useRecordExport()
async function close() {
  if (closing.value || saving.value) return
  closing.value = true
  await cancel()
  emit('close')
}
async function submit() {
  const result = await start(props.records, format.value)
  if (result === 'saved') { emit('close'); AppMessage('success', '文件导出成功') }
}
onBeforeUnmount(dispose)
</script>

<template>
  <AppDialog v-if="phase === 'format'" title="数据导出" class="record-export-dialog" wide :busy="closing" @close="close">
    <template #content>
      <div class="record-export-body">
        <ElRadioGroup v-model="format" class="record-export-formats" aria-label="导出格式" :disabled="choosing">
          <ElRadio v-for="item in formats" :key="item.value" :value="item.value" class="record-format-card">
            <span class="record-format-content">
              <span class="record-format-copy">
                <span class="record-format-name">{{ item.label }}</span>
                <span class="record-format-detail">{{ item.description }}</span>
              </span>
              <img class="record-format-cover" :src="item.cover" alt="" width="552" height="240" />
            </span>
          </ElRadio>
        </ElRadioGroup>
      </div>
    </template>
    <template #footer>
      <AppButton native-type="button" class="client-button" :disabled="closing" @click="close">关闭</AppButton>
      <AppButton native-type="button" class="client-button accent" :loading="choosing" :disabled="choosing || closing" @click="submit">导出</AppButton>
    </template>
  </AppDialog>
  <AppDialog v-else title="正在导出检查数据" class="task-progress-dialog" width="var(--eeg-dialog-confirmation)"
    :busy="saving || closing" @close="close">
    <template #content>
      <div class="record-export-body record-export-progress">
        <div class="task-progress">
          <div class="task-progress-icon task-progress-icon--export" :class="{ 'is-active': running && !error && !closing }" aria-hidden="true">
            <AppIcon class="task-progress-base" name="export-progress-folder" />
            <AppIcon class="task-progress-overlay" name="export-progress-arrow" />
          </div>
          <ElProgress :percentage="progress" :stroke-width="12" :status="error ? 'exception' : undefined" aria-label="导出进度">
            <template #default="{ percentage }"><span class="task-progress-percent">{{ percentage }}%</span></template>
          </ElProgress>
        </div>
      </div>
    </template>
    <template #footer><AppButton native-type="button" :disabled="saving || closing" @click="close">{{ running ? '取消导出' : '关闭' }}</AppButton></template>
  </AppDialog>
</template>

<style scoped>
.record-export-body { display: grid; gap: var(--eeg-space-24); font-size: var(--eeg-font-body-size); line-height: var(--eeg-font-body-line); min-width: 0; overflow-wrap: anywhere; }
.record-export-formats {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--eeg-space-24);
  width: 100%;
}
.record-format-card.el-radio {
  --record-format-stroke: var(--eeg-color-brand-100);
  position: relative;
  align-items: stretch;
  height: auto;
  min-width: 0;
  margin: 0;
  padding: var(--eeg-space-4);
  border-radius: var(--eeg-radius-control);
  background: var(--eeg-color-surface);
  box-shadow: inset 0 0 0 1px var(--record-format-stroke);
}
.record-format-card.el-radio.is-checked {
  --record-format-stroke: var(--eeg-color-brand-500);
  border-radius: var(--eeg-radius-dialog);
  background: var(--eeg-color-brand-50);
  box-shadow: inset 0 0 0 1px var(--record-format-stroke), 0 1px 2px rgb(16 24 40 / 6%), 0 1px 3px rgb(16 24 40 / 10%);
}
.record-format-card:not(.is-disabled):hover { --record-format-stroke: var(--eeg-color-brand-500); }
.record-format-card:focus-within { outline: 2px solid var(--eeg-color-brand-500); outline-offset: 2px; }
.record-format-card :deep(.el-radio__input) {
  position: absolute;
  inset-inline-end: var(--eeg-space-16);
  top: var(--eeg-space-16);
}
.record-format-card :deep(.el-radio__inner) {
  width: var(--eeg-font-size-18);
  height: var(--eeg-font-size-18);
  border-color: var(--eeg-color-text-placeholder);
  border-radius: var(--eeg-radius-small);
  background: var(--eeg-color-workspace);
}
.record-format-card :deep(.el-radio__input.is-checked .el-radio__inner) {
  width: var(--eeg-icon-default);
  height: var(--eeg-icon-default);
  border-color: var(--eeg-color-brand-500);
  background: var(--eeg-color-brand-500);
}
.record-format-card :deep(.el-radio__input.is-checked .el-radio__inner::after) {
  width: 5px;
  height: 8px;
  border: solid var(--eeg-color-inverse);
  border-width: 0 1.5px 1.5px 0;
  border-radius: 0;
  background: transparent;
  transform: translate(-50%, -62%) rotate(45deg);
}
.record-format-card :deep(.el-radio__label) { width: 100%; padding: 0; white-space: normal; }
.record-format-content { display: flex; flex-direction: column; height: 100%; }
.record-format-copy {
  display: grid;
  gap: calc(var(--eeg-space-4) * 1.5);
  padding: var(--eeg-space-12);
}
.record-format-name {
  padding-inline-end: var(--eeg-space-20);
  color: var(--eeg-color-text-strong);
  font-size: var(--eeg-font-size-16);
  font-weight: bold;
  line-height: var(--eeg-font-control-line);
}
.record-format-detail {
  color: var(--eeg-color-text-muted);
  font-family: "PingFang SC", var(--eeg-font-family);
  font-size: var(--eeg-font-body-size);
  font-weight: 400;
  line-height: var(--eeg-font-caption-line);
}
.record-format-cover {
  display: block;
  width: 100%;
  height: auto;
  margin-block-start: auto;
  border-radius: var(--eeg-radius-panel);
}
.record-export-body.record-export-progress { gap: var(--eeg-space-8); }
@media (max-width: 639px) {
  .record-export-body { gap: var(--eeg-space-16); }
  .record-export-formats { gap: var(--eeg-space-12); }
  .record-format-copy { padding: var(--eeg-space-8); }
  .record-format-card :deep(.el-radio__input) { inset-inline-end: var(--eeg-space-12); top: var(--eeg-space-12); }
}
</style>
