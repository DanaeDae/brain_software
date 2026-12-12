<script setup lang="ts">
import AppButton from '../../common/AppButton.vue'
import AppIcon from '../../common/AppIcon.vue'
import AppInput from '../../common/AppInput.vue'
import AppSelect from '../../common/AppSelect.vue'
import { computed, nextTick, ref, useId, useTemplateRef, watch } from 'vue'
import { ElCheckbox, ElSelect } from 'element-plus'
import 'element-plus/es/components/checkbox/style/css'
import '../../../assets/eeg-waveform-dialog.css'
import type { DeviceDescriptor } from '../../../types/acquisition'
import { analysisPlots, type AnalysisPlot } from '../../../waveform/spectrum'
import { defaultVertScale, fixedVertScales, type VertScale } from '../../../waveform/verticalScale'

interface ExaminationSummary {
  patientName?: string
  examinationNumber?: string | null
  sampleRate?: number
  channelCount?: number
  gain?: number | null
}

const props = defineProps<{
  descriptor?: DeviceDescriptor
  validation?: string
  variant?: 'acquisition' | 'playback'
  examination?: ExaminationSummary
  advancedOptionsVisible?: boolean
}>()
const title = computed(() => props.variant === 'acquisition' ? '采集参数' : '显示参数')
const channels = defineModel<number[]>('channels', {
  required: true,
  set: selection => [...selection].sort((left, right) => left - right),
})
const sensitivity = defineModel<number | undefined>('sensitivity', { required: true })
const seconds = defineModel<number>('seconds', { required: true })
const extraPlot = defineModel<AnalysisPlot | undefined>('extraPlot')
const vertScale = defineModel<VertScale | undefined>('vertScale')
const periodicMeasurement = defineModel<boolean>('periodicMeasurement', { default: false })
watch(() => props.advancedOptionsVisible, visible => { if (!visible) periodicMeasurement.value = false })
const emit = defineEmits<{ sensitivityBlur: []; windowChange: []; defaults: []; apply: [] }>()
const lastFixedScale = ref<VertScale>(defaultVertScale)
const axisMode = computed({
  get: () => vertScale.value === undefined ? 'default' : 'fixed',
  set: mode => { vertScale.value = mode === 'fixed' ? lastFixedScale.value : undefined },
})
const scaleSelection = computed({
  get: () => vertScale.value ?? lastFixedScale.value,
  set: value => { lastFixedScale.value = value; vertScale.value = value },
})
function restoreDefaults() {
  vertScale.value = undefined
  lastFixedScale.value = defaultVertScale
  emit('defaults')
}
const sensitivityId = useId()
const windowId = useId()
const channelId = useId()
const extraPlotId = useId()
const axisModeId = useId()
const vertScaleId = useId()
const channelPicker = useTemplateRef('channelPicker')
const channelHeader = useTemplateRef('channelHeader')
const channelPopperOptions = { strategy: 'fixed' } as const
const channelOptions = computed(() => props.descriptor?.channels.map((channel, index) => ({
  id: channel.id,
  value: index,
  label: `${String(index + 1).padStart(2, '0')} CH${index + 1}`,
})) ?? [])
const channelCount = computed(() => `${channels.value.length} / ${channelOptions.value.length}`)
const allChannelsSelected = computed(() =>
  channelOptions.value.length > 0 && channels.value.length === channelOptions.value.length,
)

function toggleAllChannels() {
  channels.value = allChannelsSelected.value ? [] : channelOptions.value.map(channel => channel.value)
}

function resetChannelScroll(visible: boolean) {
  if (!visible) return
  requestAnimationFrame(() => {
    channelHeader.value?.closest('.el-select-dropdown')?.querySelector('.el-select-dropdown__wrap')?.scrollTo({ top: 0 })
  })
}

function closeChannelMenuOnBlur(event: FocusEvent) {
  if (event.relatedTarget && !channelPicker.value?.$el.contains(event.relatedTarget)) channelPicker.value?.blur()
}

async function returnToChannelPicker() {
  channelPicker.value?.blur()
  await nextTick()
  channelPicker.value?.focus()
}
</script>

<template>
  <aside class="playback-settings" :class="{ 'waveform-detail-settings': variant, 'acquisition-detail-settings': variant === 'acquisition' }" :aria-label="title">
    <h3 class="waveform-settings-title">
      <button v-if="advancedOptionsVisible" type="button" class="waveform-settings-title-toggle"
        :aria-pressed="periodicMeasurement" aria-description="切换逐周期峰峰值测量"
        @click="periodicMeasurement = !periodicMeasurement">{{ title }}</button>
      <template v-else>{{ title }}</template>
    </h3>
    <template v-if="examination">
      <div class="playback-record-profile" role="group" aria-label="检查信息">
        <AppIcon name="playback-patient" />
        <div class="playback-record-identity">
          <strong>{{ examination.patientName ?? '—' }}</strong>
          <span :aria-label="variant === 'acquisition' ? '检查号' : `检查编号：${examination.examinationNumber ?? '—'}`">
            {{ examination.examinationNumber ?? '—' }}
          </span>
        </div>
      </div>
      <dl class="playback-record-facts">
        <div><dt>采样率</dt><dd>{{ examination.sampleRate == null ? '—' : `${examination.sampleRate} Hz` }}</dd></div>
        <div><dt>通道</dt><dd>{{ examination.channelCount ?? '—' }}</dd></div>
        <div><dt>增益</dt><dd>{{ examination.gain ?? '未记录' }}</dd></div>
      </dl>
    </template>
    <ElForm :label-position="variant ? 'left' : 'top'" @submit.prevent="$emit('apply')">
      <ElFormItem class="waveform-channel-field" label="显示通道" label-position="left" :for="channelId">
        <AppSelect ref="channelPicker" :id="channelId" v-model="channels" multiple aria-label="显示通道"
          popper-class="waveform-channel-menu" :teleported="false" :popper-options="channelPopperOptions"
          :disabled="!channelOptions.length" :placeholder="channelCount" @visible-change="resetChannelScroll">
          <template #tag>
            <span v-if="channels.length" class="waveform-channel-count">{{ channelCount }}</span>
          </template>
          <template #header>
            <div ref="channelHeader" class="waveform-channel-header" @mousedown.prevent
              @focusout="closeChannelMenuOnBlur" @keydown.esc.stop.prevent="returnToChannelPicker">
              <ElCheckbox :model-value="allChannelsSelected" :indeterminate="channels.length > 0 && !allChannelsSelected"
                @change="toggleAllChannels">全选</ElCheckbox>
              <span class="waveform-channel-count">{{ channelCount }}</span>
            </div>
          </template>
          <ElOption v-for="channel in channelOptions" :key="channel.id" :value="channel.value"
            :label="channel.label" :aria-label="channel.label">
            <ElCheckbox :model-value="channels.includes(channel.value)" :tabindex="-1" aria-hidden="true">
              {{ channel.label }}
            </ElCheckbox>
          </ElOption>
        </AppSelect>
      </ElFormItem>
      <ElFormItem :label="variant ? '灵敏度 (µV/mm)' : '灵敏度（µV/mm）'" :for="sensitivityId">
        <AppInput kind="number" :id="sensitivityId" v-model="sensitivity" aria-label="灵敏度" align="left" :min="1" :max="1000" :precision="1" :controls="false"
          :disabled="axisMode === 'fixed'" size="large" @blur="$emit('sensitivityBlur')" />
      </ElFormItem>
      <slot name="speed" />
      <ElFormItem label="显示时间窗" :for="windowId">
        <component :is="variant ? AppSelect : ElSelect" :id="windowId" v-model="seconds" aria-label="显示时间窗" @change="$emit('windowChange')">
          <ElOption v-for="window in [0.1, 0.5, 1, 2, 5, 10, 15, 20]" :key="window" :value="window" :label="`${window} 秒`" />
        </component>
      </ElFormItem>
      <slot name="time-format" />
      <ElFormItem v-if="advancedOptionsVisible" label="扩展图表" :for="extraPlotId">
        <AppSelect :id="extraPlotId" v-model="extraPlot" class="fft-plot-selector"
          aria-label="扩展图表" placeholder=" " clearable :value-on-clear="() => undefined">
          <ElOption v-for="plot in analysisPlots" :key="plot.value" :label="plot.label" :value="plot.value" />
        </AppSelect>
      </ElFormItem>
      <ElFormItem v-if="advancedOptionsVisible" label="纵坐标模式" :for="axisModeId">
        <AppSelect :id="axisModeId" v-model="axisMode" aria-label="纵坐标模式">
          <ElOption label="默认" value="default" />
          <ElOption label="固定坐标" value="fixed" />
        </AppSelect>
      </ElFormItem>
      <ElFormItem v-if="advancedOptionsVisible && axisMode === 'fixed'" label="Vert Scale" :for="vertScaleId">
        <AppSelect :id="vertScaleId" v-model="scaleSelection" aria-label="Vert Scale">
          <ElOption v-for="scale in fixedVertScales" :key="scale" :label="`${scale} µV`" :value="scale" />
          <ElOption label="Auto" value="auto" />
        </AppSelect>
      </ElFormItem>
      <p v-if="validation" role="alert" class="playback-validation">{{ validation }}</p>
      <div class="playback-apply">
        <AppButton :class="{ 'client-button': !variant }" :appearance="variant ? 'outline' : undefined"
          native-type="button" @click="restoreDefaults">恢复默认</AppButton>
        <AppButton :class="{ 'client-button accent': !variant }" :appearance="variant ? 'primary' : undefined"
          type="primary" native-type="submit" :disabled="!descriptor">应用</AppButton>
      </div>
    </ElForm>
  </aside>
</template>

<style scoped>
.waveform-settings-title { user-select: none; }
.waveform-settings-title-toggle {
  padding: 0;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  cursor: pointer;
}
.waveform-settings-title-toggle[aria-pressed="true"] {
  color: color-mix(in srgb, currentColor 78%, var(--eeg-color-brand-500));
  font-weight: 400;
}
.waveform-settings-title-toggle:focus-visible { outline: 2px solid var(--eeg-color-brand-500); outline-offset: 2px; }
</style>
