<script setup lang="ts">
import AppButton from '../../common/AppButton.vue'
import AppInput from '../../common/AppInput.vue'
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, useId, watch } from 'vue'
import { ElSlider, ElSwitch } from 'element-plus'
import 'element-plus/es/components/input/style/css'
import 'element-plus/es/components/slider/style/css'
import 'element-plus/es/components/switch/style/css'
import AppIcon from '../../common/AppIcon.vue'
import { useStatusMessage } from '../../common/AppMessage'
import PlaybackEventMarkers from './parts/PlaybackEventMarkers.vue'
import { usePlaybackEventMarkers } from '../../../waveform/usePlaybackEventMarkers'
import type { EventDefinition } from '../../../types/events'
import EegWaveform from '../acquisition/EegWaveform.vue'
import WaveformAnalysisPlot from '../acquisition/WaveformAnalysisPlot.vue'
import WaveformDisplaySettings from '../acquisition/WaveformDisplaySettings.vue'
import WaveformEventToolbar from '../acquisition/WaveformEventToolbar.vue'
import WaveformMeasurementButton from '../acquisition/WaveformMeasurementButton.vue'
import WaveformMeasurementOverlay from '../acquisition/WaveformMeasurementOverlay.vue'
import { isOpenWaveformSelect, PX_PER_MM, playbackLayout, playbackPlotBounds, playbackScale, type PlaybackDisplay } from '../../../waveform/playback'
import { usePlaybackSession } from '../../../waveform/usePlaybackSession'
import { usePlaybackSpectrum } from '../../../waveform/usePlaybackSpectrum'
import { needsSpectrum, type AnalysisPlot } from '../../../waveform/spectrum'
import { SCREEN_CALIBRATION_CHANGED, readScreenCalibration, screenCalibrationContext, useScreenCalibrationSync } from '../../../waveform/screenCalibration'
import { montageChannelOrder, montageElectrodeNames } from '../../../waveform/montage'
import { activeMontageFor, ensureActiveMontage } from '../../../stores/montage'
import { advancedAccessEnabled } from '../../../stores/auth'

import type { VertScale } from '../../../waveform/verticalScale'

const props = defineProps<{ patientId: string; recordId: number }>()
useScreenCalibrationSync()
const timeFormatId = useId()
const naturalTime = ref(false)
const scroller = ref<HTMLElement | null>(null)
const viewport = reactive({ width: 0, height: 0, left: 0, top: 0 })
const spacing = reactive({ padding: 0, minimumRowHeight: 0, headerHeight: 0 })
let resize: ResizeObserver | undefined
function measure() {
  const element = scroller.value
  if (!element) return
  viewport.width = element.clientWidth; viewport.height = element.clientHeight
  viewport.left = element.scrollLeft; viewport.top = element.scrollTop
  const styles = getComputedStyle(element)
  spacing.headerHeight = parseFloat(styles.getPropertyValue('--eeg-space-24'))
  spacing.padding = parseFloat(styles.getPropertyValue('--eeg-space-panel'))
  spacing.minimumRowHeight = parseFloat(styles.getPropertyValue('--eeg-space-28'))
}
const screenContext = ref(screenCalibrationContext())
const calibration = ref(readScreenCalibration(screenContext.value))
const verticalPixelsPerMm = computed(() => calibration.value.vertical ?? PX_PER_MM)
const horizontalPixelsPerMm = computed(() => calibration.value.horizontal ?? PX_PER_MM)
let lastScreenCheck = 0
const draft = reactive<{ channels: number[]; sensitivity: number | undefined; seconds: number; scanSpeed: number | null }>({
  channels: [], sensitivity: 50, seconds: 10, scanSpeed: null,
})
const applied = reactive({ channels: [] as number[], sensitivity: 50, seconds: 10, scanSpeed: null as number | null })
const validation = ref('')
const playbackRate = computed(() => {
  if (applied.scanSpeed === null) return 1
  // Keep the selected time window fitted to the plot. A manual mm/s setting
  // converts calibrated screen travel to the corresponding record time.
  const { pixelsPerSecond } = playbackScale(viewport.width, applied.seconds)
  return pixelsPerSecond > 0 ? applied.scanSpeed * horizontalPixelsPerMm.value / pixelsPerSecond : 1
})
const session = usePlaybackSession({
  patientId: () => props.patientId,
  recordId: () => props.recordId,
  seconds: () => applied.seconds,
  playbackRate: () => playbackRate.value,
  onMetadata: metadata => {
    const channels = metadata.descriptor.channels.map((_, i) => i)
    draft.channels = [...channels]; applied.channels = [...channels]
  },
  beforeAdvance: now => {
    // A different display may have the same scale and not dispatch resize.
    if (now - lastScreenCheck >= 1000) { lastScreenCheck = now; refreshCalibration() }
  },
})
const { metadata, samples, history, breakSamples, channelBaseline, loading, error, playing, position, rate, total, seekRevision } = session
const examination = computed(() => ({
  patientName: metadata.value?.patient_name,
  examinationNumber: metadata.value?.eeg_number,
  sampleRate: metadata.value?.descriptor.sample_rate_hz,
  channelCount: metadata.value?.descriptor.channels.length,
  gain: metadata.value?.gain || undefined,
}))
const firstTimestamp = computed(() => {
  const timestamp = metadata.value?.first_timestamp
  if (typeof timestamp === 'number' && Number.isFinite(new Date(timestamp * 1000).getTime())) return timestamp
})
const displayDescriptor = computed(() => metadata.value ? {
  ...metadata.value.descriptor,
  channels: metadata.value.descriptor.channels.map((channel, index) => ({ ...channel, name: `CH${index + 1}` })),
} : undefined)
const extraPlot = ref<AnalysisPlot>()
const vertScale = ref<VertScale>()
const fftSmoothing = ref(0.9)
const { source: fftSource, spectrum, unavailable: spectrumUnavailable } = usePlaybackSpectrum({
  patientId: () => props.patientId, recordId: () => props.recordId,
  enabled: computed(() => needsSpectrum(extraPlot.value) && metadata.value !== null),
  playing, position, rate, seekRevision,
})
watch(extraPlot, value => { if (!value) fftSource.value = 'filtered' })
const duration = computed(() => total.value / rate.value)
const markerHeaderRows = ref(1)
const layout = computed(() => playbackLayout(viewport.height, applied.channels.length, spacing.padding, spacing.minimumRowHeight, spacing.headerHeight * markerHeaderRows.value))
const montage = computed(() => activeMontageFor(metadata.value?.descriptor.channels.length ?? 0))
const channelOrder = computed(() => montageChannelOrder(montage.value, metadata.value?.descriptor.channels.length ?? 0))
const electrodeNames = computed(() => montageElectrodeNames(channelOrder.value, montage.value))
const channelNames = computed(() => displayDescriptor.value?.channels.map(channel => channel.name) ?? [])
const display = computed<PlaybackDisplay | undefined>(() => samples.value ? {
  ...samples.value, position: position.value, chunks: history.value, breakSamples: breakSamples.value, channelOrder: channelOrder.value,
  verticalPixelsPerMm: verticalPixelsPerMm.value, layout: layout.value, visibleChannels: applied.channels,
  sensitivity: applied.sensitivity, seconds: applied.seconds, viewport: { ...viewport }, gain: metadata.value?.gain ?? 12,
  channelBaseline: channelBaseline.value,
} : undefined)
const pauseDuration = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 })
const pauseLabels = computed(() => {
  const frame = display.value
  if (!frame) return []
  const bounds = playbackPlotBounds(frame)
  const span = frame.seconds * rate.value
  const start = frame.position - span
  if (bounds.right <= bounds.left || bounds.bottom <= bounds.top || span <= 0) return []
  return history.value.flatMap(chunk => chunk.pauses ?? [])
    .filter(pause => pause.sample_index >= start && pause.sample_index <= Math.floor(frame.position))
    .map(pause => {
      const fraction = (pause.sample_index - start) / span
      return {
        index: pause.sample_index,
        label: `暂停采集 ${pauseDuration.format(pause.duration_seconds)} 秒`,
        left: fraction > 0.5,
        style: {
          left: `${bounds.left + fraction * (bounds.right - bounds.left)}px`,
          top: `${bounds.top}px`,
          height: `${bounds.bottom - bounds.top}px`,
        },
      }
    })
})
const markerLayer = ref<InstanceType<typeof PlaybackEventMarkers>>()
const eventToolbar = ref<InstanceType<typeof WaveformEventToolbar>>()
const draggingUid = ref<string | null>(null)
const markerControlsDisabled = computed(() => loading.value || Boolean(error.value) || !samples.value || !applied.channels.length)
const eventState = usePlaybackEventMarkers({ patientId: () => props.patientId, recordId: () => props.recordId,
  display, sampleRate: rate, sampleCount: total, draggingUid, playing })
const { markers, pending: markerPending, selectedUid } = eventState
useStatusMessage(() => {
  const count = metadata.value?.missing_sample_count
  return count ? `采集时丢失 ${count} 个采样点，回放仅显示已收到的样本。` : ''
}, 'warning', { duration: 0 })
function clearMarkerInteraction() {
  markerLayer.value?.dismissInteraction()
  selectedUid.value = null
}
async function createEvent(event: EventDefinition) {
  // Position is the exclusive end of the waveform. Mark the latest displayed sample.
  const sample = Math.min(total.value, Math.floor(position.value)) - 1
  if (markerControlsDisabled.value || sample < 0) return
  exitMeasurement()
  session.pause()
  if (!await eventState.createAt(sample, event)) void eventToolbar.value?.refresh()
}
const extent = computed(() => ({ height: `${layout.value.height}px` }))
function refreshCalibration(force = false) {
  const context = screenCalibrationContext()
  if (!force && context === screenContext.value) return
  const saved = readScreenCalibration(context)
  if (context !== screenContext.value || saved.horizontal !== calibration.value.horizontal || saved.vertical !== calibration.value.vertical) {
    session.pause()
  }
  screenContext.value = context
  calibration.value = saved
}
function screenResized() { refreshCalibration() }
function calibrationChanged() { refreshCalibration(true) }
function clock(sample: number) {
  const seconds = Math.floor(sample / rate.value)
  return `${String(Math.floor(seconds / 60)).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`
}
function seek(value: number | number[]) {
  if (!Array.isArray(value)) session.seek(value)
}
function toggle() {
  if (!playing.value) { exitMeasurement(); clearMarkerInteraction() }
  session.toggle()
}
function defaults() {
  draft.channels = metadata.value?.descriptor.channels.map((_, i) => i) || []
  draft.sensitivity = 50; draft.seconds = 10
  draft.scanSpeed = null
  naturalTime.value = false
  // Apply the defaults together and clear any pending advance from the old speed.
  apply()
}
function applySensitivity() {
  if (!Number.isFinite(draft.sensitivity) || !draft.sensitivity || draft.sensitivity < 1 || draft.sensitivity > 1000) {
    validation.value = '灵敏度请输入 1–1000 µV/mm。'; return false
  }
  validation.value = ''
  applied.sensitivity = draft.sensitivity
  return true
}
function applySeconds() {
  session.clearPendingAdvance()
  applied.seconds = draft.seconds
}
function applyScanSpeed() {
  if (applied.scanSpeed === draft.scanSpeed) return
  session.clearPendingAdvance()
  applied.scanSpeed = draft.scanSpeed
}
function apply() {
  if (!applySensitivity()) return
  applied.channels = [...draft.channels]
  applyScanSpeed()
  applySeconds()
}
const measurementEnabled = ref(false)
const periodicMeasurement = ref(false)
const measurement = ref<InstanceType<typeof WaveformMeasurementOverlay>>()
function exitMeasurement() { measurementEnabled.value = false }
function toggleMeasurement() {
  if (measurementEnabled.value) { exitMeasurement(); return }
  session.pause()
  clearMarkerInteraction(); measurementEnabled.value = true
}
function measurementEscape(event: KeyboardEvent) {
  if (event.key !== 'Escape' || isOpenWaveformSelect(event) || !measurementEnabled.value) return
  event.preventDefault(); event.stopImmediatePropagation(); exitMeasurement()
}
watch(() => [...draft.channels], channels => { applied.channels = channels })
watch([() => calibration.value.horizontal, screenContext], () => measurement.value?.clear())
watch(() => [applied.seconds, applied.channels, verticalPixelsPerMm.value], () => { void nextTick(measure) })
watch(scroller, element => {
  resize?.disconnect()
  if (element) { resize = new ResizeObserver(measure); resize.observe(element); measure() }
}, { flush: 'post' })
onMounted(() => {
  void ensureActiveMontage()
  window.addEventListener('keydown', measurementEscape, true)
  window.addEventListener(SCREEN_CALIBRATION_CHANGED, calibrationChanged); window.addEventListener('resize', screenResized)
  session.start()
})
onUnmounted(() => {
  window.removeEventListener('keydown', measurementEscape, true)
  window.removeEventListener(SCREEN_CALIBRATION_CHANGED, calibrationChanged); window.removeEventListener('resize', screenResized)
  resize?.disconnect(); session.dispose()
})
</script>

<template>
  <main class="record-playback workstation-waveform-page" aria-label="数据回放">
    <div class="playback-layout" :class="{ 'with-analysis-plot': extraPlot !== undefined }">
      <section class="playback-main" aria-label="脑电回放">
        <WaveformEventToolbar ref="eventToolbar" :disabled="markerControlsDisabled || position < 1 || !total" @mark="createEvent">
          <WaveformMeasurementButton :active="measurementEnabled" :disabled="markerControlsDisabled" @toggle="toggleMeasurement" />
        </WaveformEventToolbar>
        <div ref="scroller" v-loading="loading" class="playback-wave-scroll" @scroll="measure" :aria-busy="loading">
          <div v-if="metadata && display && applied.channels.length" class="playback-wave-content" :style="extent">
            <div class="playback-wave-viewport" :style="{ height: `${viewport.height}px` }">
              <EegWaveform :descriptor="displayDescriptor" :playback="display" :channel-names="electrodeNames"
                @waveform-drawn="session.observeWaveformDrawn"
                :first-timestamp="naturalTime ? firstTimestamp : undefined" :vert-scale="vertScale" :axis-revision="seekRevision" :moving="playing" :point-measurement-disabled="measurementEnabled || loading || Boolean(error)" />
              <div v-for="pause in pauseLabels" :key="pause.index" class="playback-pause-line" :style="pause.style">
                <span class="playback-pause-label" :class="{ 'before-pause': pause.left }">{{ pause.label }}</span>
              </div>
              <PlaybackEventMarkers ref="markerLayer" :display="display" :sample-rate="rate" :sample-count="total" :markers="markers" :enabled="!markerControlsDisabled && !measurementEnabled" :selected-uid="selectedUid" :pending-u-i-ds="markerPending" @interact="session.pause" @move="eventState.moveTo" @delete="eventState.deleteByUid" @select="selectedUid = $event" @dragging="draggingUid = $event" @label-rows="markerHeaderRows = $event" />
              <WaveformMeasurementOverlay v-if="measurementEnabled" ref="measurement" :display="display"
                :sample-rate="rate" :channel-names="channelNames" :disabled="loading || Boolean(error)"
                :periodic="advancedAccessEnabled && periodicMeasurement" />
            </div>
          </div>
          <ElEmpty v-else-if="!loading && !error" class="playback-empty" description="请选择需要显示的通道" />
        </div>
        <div class="playback-transport">
          <ElSlider aria-label="回放位置" :model-value="position / rate" :min="0" :max="duration || 1" :step="1 / rate" :disabled="!metadata || Boolean(error)" :format-tooltip="value => clock(value * rate)" @input="seek" />
          <div class="playback-controls">
            <AppButton class="playback-toggle" native-type="button" :aria-label="playing ? '暂停' : '播放'"
              :disabled="loading || Boolean(error) || !samples" @click="toggle">
              <AppIcon :name="playing ? 'playback-pause' : 'playback-play'" />
            </AppButton>
            <span data-testid="playback-time">{{ clock(position) }} / {{ clock(total) }}</span>
          </div>
        </div>
      </section>
      <WaveformAnalysisPlot v-if="extraPlot" :kind="extraPlot" v-model:source="fftSource" v-model:smoothing="fftSmoothing"
        :descriptor="displayDescriptor" :display="extraPlot === 'head-plot' ? display : undefined" :channel-names="electrodeNames"
        :channel-order="channelOrder" :spectrum="spectrum" :moving="playing"
        :seek-revision="seekRevision" :unavailable="spectrumUnavailable" />
      <WaveformDisplaySettings variant="playback" :examination="examination" :descriptor="displayDescriptor"
        v-model:channels="draft.channels" v-model:extra-plot="extraPlot" v-model:vert-scale="vertScale"
        v-model:periodic-measurement="periodicMeasurement"
        :advanced-options-visible="advancedAccessEnabled"
        v-model:sensitivity="draft.sensitivity" v-model:seconds="draft.seconds" :validation="validation"
        @sensitivity-blur="applySensitivity" @window-change="applySeconds" @defaults="defaults" @apply="apply">
        <template #speed>
          <ElFormItem label="扫描速度 (mm/s)" for="playback-speed">
            <AppInput id="playback-speed" v-model="draft.scanSpeed" kind="number" aria-label="扫描速度" size="large"
              align="left" controls-position="right" :min="5" :max="150" :step="5" :precision="0"
              step-strictly disabled-scientific placeholder="自动（1×）" @blur="applyScanSpeed" />
          </ElFormItem>
        </template>
        <template #time-format>
          <ElFormItem label="显示时间形式" :for="timeFormatId">
            <ElSwitch :id="timeFormatId" v-model="naturalTime" class="playback-time-format"
              aria-label="显示时间形式" inactive-text="相对时间" active-text="自然时间" :disabled="firstTimestamp === undefined" />
          </ElFormItem>
        </template>
      </WaveformDisplaySettings>
    </div>
  </main>
</template>

<style scoped>
.playback-pause-line {
  position: absolute;
  border-left: 1px dashed var(--eeg-color-secondary);
  pointer-events: none;
}
.playback-pause-label {
  position: absolute;
  bottom: var(--eeg-space-8);
  left: var(--eeg-space-4);
  padding: 0 var(--eeg-space-4);
  border-radius: var(--eeg-radius-icon);
  background: var(--eeg-color-surface);
  color: var(--eeg-color-text);
  font-size: var(--eeg-font-caption-size);
  white-space: nowrap;
}
.playback-pause-label.before-pause {
  left: auto;
  right: var(--eeg-space-4);
}
</style>
