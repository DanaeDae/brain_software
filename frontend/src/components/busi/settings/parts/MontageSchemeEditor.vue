<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElDropdown, ElDropdownItem, ElDropdownMenu } from 'element-plus'
import 'element-plus/es/components/dropdown/style/css'
import historyIcon from '../../../../assets/icons/montage-history.png'
import { eegElectrodes, type EegChannelCount, type EegElectrodeName, type ElectrodePresentation } from '../../../../data/eegElectrodes'
import type { MontageInput, MontageReferenceMode, MontageScheme } from '../../../../types/settings'
import { DEFAULT_MONTAGE_ID } from '../../../../waveform/montage'
import AppButton from '../../../common/AppButton.vue'
import AppDialog from '../../../common/AppDialog.vue'
import AppInput from '../../../common/AppInput.vue'
import { AppMessage } from '../../../common/AppMessage'
import AppSelect from '../../../common/AppSelect.vue'
import EegElectrodeMap from '../../acquisition/EegElectrodeMap.vue'

const props = defineProps<{
  count: EegChannelCount
  existing?: MontageScheme
  history: MontageScheme[]
  saving: boolean
}>()
const emit = defineEmits<{ close: []; save: [input: MontageInput, asCopy: boolean] }>()

const references = [
  { value: 'ears', label: '同侧耳电极参考导联' },
  { value: 'average', label: '平均参考' },
  { value: 'custom', label: '自定义' },
] satisfies { value: MontageReferenceMode; label: string }[]

const name = ref(props.existing?.name ?? '')
const reference = ref<MontageReferenceMode>(props.existing?.reference_mode ?? 'ears')
const customReference = ref(props.existing?.custom_reference ?? '')
const electrodes = ref<(EegElectrodeName | '')[]>(
  props.existing ? [...props.existing.electrodes] : Array<EegElectrodeName | ''>(props.count).fill(''),
)
const discard = ref(false)
const activeChannel = ref(0)
const savingCopy = ref(false)
const title = computed(() => props.existing ? '方案编辑' : '新增方案')
const assignedElectrodes = computed(() => electrodes.value.filter(point => point !== ''))
const presentation = computed<ElectrodePresentation>(() => Object.fromEntries(
  electrodes.value.flatMap((point, index) => point
    ? [[point, { tone: 'blue', label: `${point}，CH${index + 1}` }]]
    : []),
))
const snapshot = () => JSON.stringify([name.value, reference.value, customReference.value, electrodes.value])
const baseline = snapshot()

function channelLabel(index: number) {
  return `CH${String(index + 1).padStart(2, '0')}`
}

function bind(index: number, selected: EegElectrodeName | '' | null | undefined) {
  if (props.saving) return
  activeChannel.value = index
  const point = selected ?? ''
  const previous = point ? electrodes.value.indexOf(point) : -1
  if (previous >= 0 && previous !== index) electrodes.value[previous] = ''
  electrodes.value[index] = point
}

function importScheme(id: string) {
  const scheme = props.history.find(item => item.id === id)
  if (!scheme) return
  reference.value = scheme.reference_mode
  customReference.value = scheme.custom_reference ?? ''
  electrodes.value = [...scheme.electrodes]
}

function requestClose() {
  if (props.saving) return
  if (snapshot() === baseline) emit('close')
  else discard.value = true
}

function submit(asCopy = false) {
  if (props.saving) return
  const trimmedName = name.value.trim()
  if (!trimmedName) {
    AppMessage('warning', '请输入方案名称')
    return
  }
  const mapping = assignedElectrodes.value
  if (mapping.length !== props.count) {
    AppMessage('warning', '请为每个通道选择电极')
    return
  }
  if (reference.value === 'custom' && !customReference.value.trim()) {
    AppMessage('warning', '请输入自定义参考电极')
    return
  }
  savingCopy.value = asCopy
  emit('save', {
    name: trimmedName,
    channel_count: props.count,
    reference_mode: reference.value,
    custom_reference: reference.value === 'custom' ? customReference.value.trim() : null,
    electrodes: mapping,
    version: asCopy ? 0 : props.existing?.version ?? 0,
  }, asCopy)
}
</script>

<template>
  <AppDialog class="app-form-dialog montage-editor-dialog" :title="title" width="var(--eeg-dialog-settings)"
    :height="940" :busy="saving || discard" @close="requestClose">
    <template #content>
      <ElForm id="montage-editor-form" class="montage-editor" label-position="top"
        :disabled="saving" @submit.prevent="submit()">
        <div class="montage-editor-fields">
          <div class="montage-editor-field">
            <div class="montage-editor-field-heading">
              <label for="montage-name">方案名称</label>
              <ElDropdown trigger="click" placement="bottom" popper-class="montage-history-menu" :show-arrow="false"
                :popper-options="{ modifiers: [{ name: 'offset', options: { offset: [5, 2] } }] }"
                :max-height="200" :disabled="saving" @command="importScheme">
                <AppButton class="montage-history-button" native-type="button" :disabled="saving">
                  <template #icon><img :src="historyIcon" alt="" /></template>
                  引用历史方案
                </AppButton>
                <template #dropdown>
                  <ElDropdownMenu aria-label="引用历史方案">
                    <ElDropdownItem v-for="scheme in history" :key="scheme.id" :command="scheme.id">
                      <span class="montage-history-name">{{ scheme.name }}</span>
                      <span v-if="scheme.id === DEFAULT_MONTAGE_ID" class="montage-history-badge">内置方案</span>
                    </ElDropdownItem>
                  </ElDropdownMenu>
                </template>
              </ElDropdown>
            </div>
            <AppInput id="montage-name" v-model="name" maxlength="128" placeholder="请输入方案名称" />
          </div>
          <div class="montage-editor-field">
            <div class="montage-editor-field-heading"><label for="montage-reference">导联方式</label></div>
            <AppSelect id="montage-reference" v-model="reference" aria-label="导联方式">
              <ElOption v-for="mode in references" :key="mode.value" :label="mode.label" :value="mode.value" />
            </AppSelect>
          </div>
          <div v-if="reference === 'custom'" class="montage-editor-field">
            <div class="montage-editor-field-heading">
              <label for="montage-custom-reference">自定义参考电极</label>
            </div>
            <AppInput id="montage-custom-reference" v-model="customReference" maxlength="100"
              placeholder="请输入参考电极" />
          </div>
        </div>
        <div class="montage-editor-mapping">
          <section class="montage-editor-channels" aria-label="通道与电极">
            <div v-for="(point, index) in electrodes" :key="index" class="montage-editor-channel-row"
              :class="{ 'is-active': index === activeChannel }" @focusin="activeChannel = index">
              <label :for="`montage-electrode-${index}`">{{ channelLabel(index) }}</label>
              <AppSelect :id="`montage-electrode-${index}`" :model-value="point" :aria-label="`CH${index + 1} 电极`"
                placeholder="请选择电极" clearable filterable @update:model-value="bind(index, $event)">
                <ElOption v-for="electrode in eegElectrodes" :key="electrode.name"
                  :label="electrode.name" :value="electrode.name" />
              </AppSelect>
            </div>
          </section>
          <section class="montage-editor-map" aria-label="标准电极位置">
            <p class="montage-editor-hint">当前通道 {{ channelLabel(activeChannel) }}。可点选帽图或使用下拉框，重复选择会清空原通道的绑定。</p>
            <EegElectrodeMap :channels="count" :presentation="presentation" :selected-electrode="electrodes[activeChannel] || undefined"
              :additional-electrodes="assignedElectrodes" interactive :disabled="saving" @select="bind(activeChannel, $event)" />
          </section>
        </div>
      </ElForm>
    </template>
    <template #footer>
      <AppButton v-if="existing" class="montage-save-copy" appearance="outline" native-type="button"
        :disabled="saving && !savingCopy" :loading="saving && savingCopy" @click="submit(true)">另存为新方案</AppButton>
      <AppButton v-else appearance="outline" native-type="button" :disabled="saving" @click="requestClose">取消</AppButton>
      <AppButton appearance="primary" class="accent montage-save" native-type="submit" form="montage-editor-form"
        :disabled="saving && savingCopy" :loading="saving && !savingCopy">{{ existing ? '保存本方案' : '保存方案' }}</AppButton>
    </template>
  </AppDialog>
  <AppDialog v-if="discard" title="放弃未保存的更改" message="关闭后，本次导联方案更改将丢失。" @close="discard = false">
    <template #footer>
      <AppButton appearance="outline" @click="discard = false">继续编辑</AppButton>
      <AppButton type="danger" class="danger" @click="emit('close')">放弃更改</AppButton>
    </template>
  </AppDialog>
</template>

<style scoped>
.montage-editor {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-height: 0;
  gap: var(--eeg-space-24);
  container-type: inline-size;
}
.montage-editor-fields {
  display: grid;
  flex: none;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--eeg-space-12);
}
.montage-editor-field {
  display: grid;
  gap: calc(var(--eeg-space-12) / 2);
  min-width: 0;
}
.montage-editor-field-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-height: var(--eeg-space-28);
  gap: var(--eeg-space-4);
}
.montage-editor-field-heading label,
.montage-editor-channel-row label {
  color: var(--eeg-color-text-strong);
  font-size: var(--eeg-font-body-size);
  font-weight: 700;
  line-height: var(--eeg-font-size-18);
}
.montage-history-button.el-button {
  height: var(--eeg-space-28);
  padding: var(--eeg-space-4) var(--eeg-space-8);
  border: 1px solid var(--eeg-color-border-light);
  border-radius: var(--eeg-radius-icon);
  background: var(--eeg-color-surface);
  color: var(--eeg-color-text-strong);
  font-size: var(--eeg-font-caption-size);
  font-weight: 700;
  line-height: var(--eeg-font-size-18);
}
.montage-history-button :deep(.el-icon) { font-size: var(--eeg-font-body-size); }
.montage-history-button img { width: 1em; height: 1em; }
.montage-history-button :deep(.el-icon + span) { margin-inline-start: var(--eeg-space-4); }
.montage-history-button:not(:disabled):is(:hover, [aria-expanded="true"]) { background: var(--eeg-color-brand-50); }
.montage-history-button:disabled { color: var(--eeg-color-disabled); }
.montage-editor-mapping {
  flex: 1;
  display: grid;
  grid-template-columns: 264px minmax(0, 1fr);
  grid-template-rows: minmax(0, 1fr);
  gap: var(--eeg-space-8);
  min-height: var(--eeg-layout-detail);
}
.montage-editor-channels {
  display: grid;
  align-content: start;
  gap: var(--eeg-space-4);
  min-height: 0;
  padding-inline-end: var(--eeg-space-4);
  overflow-y: auto;
  scrollbar-gutter: stable;
}
.montage-editor-channel-row {
  display: grid;
  grid-template-columns: 60px minmax(0, 1fr);
  align-items: center;
  padding: var(--eeg-space-4);
  border-radius: var(--eeg-radius-panel);
}
.montage-editor-channel-row label { font-variant-numeric: tabular-nums; cursor: pointer; }
.montage-editor-channel-row:hover { background: var(--eeg-color-subtle); }
.montage-editor-channel-row.is-active { background: var(--eeg-color-selected); }
.montage-editor-channel-row.is-active label { color: var(--eeg-color-brand-500); }
.montage-editor-channel-row :deep(.el-select__wrapper) {
  min-height: var(--eeg-control-medium);
  height: var(--eeg-control-medium);
}
.montage-editor-map {
  --electrode-map-min-width: 0px;
  display: flex;
  flex-direction: column;
  gap: var(--eeg-space-16);
  min-width: 0;
  min-height: 0;
  padding: var(--eeg-space-20);
  border: 1px solid var(--eeg-color-brand-100);
  border-radius: var(--eeg-radius-dialog);
  background: var(--eeg-color-dialog-message) url('../../../../assets/montage-editor-pattern.png') center / cover;
}
.montage-editor-hint {
  margin: 0;
  color: var(--eeg-settings-detail-text);
  font-size: var(--eeg-font-body-size);
  line-height: var(--eeg-font-caption-line);
}
.montage-editor-map :deep(.eeg-electrode-map) {
  flex: 1;
  min-height: 0;
  grid-template-rows: minmax(0, 1fr) auto;
  gap: var(--eeg-space-16);
}
.montage-editor-map :deep(.eeg-electrode-scroll) {
  display: grid;
  place-items: center;
  overflow: hidden;
  background: transparent;
}
.montage-editor-map :deep(.eeg-electrode-scroll svg) {
  max-width: 422px;
  height: 100%;
  max-height: 407px;
}
.montage-editor-map :deep(.eeg-electrode-reference) { color: var(--eeg-settings-detail-text); }
@container (max-width: 39rem) {
  .montage-editor-mapping {
    flex: none;
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: none;
  }
  .montage-editor-channels { max-height: min(36dvh, 16rem); }
  .montage-editor-map { min-height: 320px; }
}
@container (max-width: 25rem) {
  .montage-editor-fields { grid-template-columns: minmax(0, 1fr); }
}
</style>

<style>
.montage-editor-dialog > .el-dialog__body > .app-dialog-content {
  display: flex;
  flex: 1;
  flex-direction: column;
}
.client-dialog.montage-editor-dialog:not(.is-fullscreen) > .dialog-actions .montage-save-copy { min-width: 136px; }
.client-dialog.montage-editor-dialog:not(.is-fullscreen) > .dialog-actions .montage-save { min-width: 120px; }
.montage-history-menu.el-popper {
  width: 240px;
  max-width: calc(100vw - var(--eeg-space-32));
  border: 1px solid var(--eeg-color-brand-100);
  border-radius: var(--eeg-radius-control);
  background: var(--eeg-color-surface);
  box-shadow: var(--eeg-shadow-message);
}
.montage-history-menu .el-dropdown-menu {
  padding-block: calc(var(--eeg-space-8) + var(--eeg-space-4) / 2);
}
.montage-history-menu .el-dropdown-menu__item {
  display: flex;
  justify-content: space-between;
  gap: var(--eeg-space-8);
  min-height: var(--eeg-control-medium);
  padding: 0 var(--eeg-space-16) 0 var(--eeg-space-20);
  color: var(--eeg-color-text-strong);
  font-size: var(--eeg-font-body-size);
}
.montage-history-menu .montage-history-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.montage-history-badge {
  flex: none;
  padding: calc(var(--eeg-space-4) / 2) calc(var(--eeg-space-12) / 2);
  border-radius: var(--eeg-radius-icon);
  background: color-mix(in srgb, var(--eeg-color-brand-500) 9%, transparent);
  color: var(--eeg-settings-detail-text);
  font-size: var(--eeg-font-caption-size);
  line-height: var(--eeg-font-size-18);
}
</style>
