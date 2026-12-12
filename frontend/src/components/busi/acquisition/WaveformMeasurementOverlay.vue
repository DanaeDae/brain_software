<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { formatMeasurement, measureSelection, selectMeasurement, type MeasurementPoint, type MeasurementSelection, type MeasurementResult } from '../../../waveform/measurement'
import { playbackPlotBounds, type PlaybackDisplay } from '../../../waveform/playback'

const props = defineProps<{
  display: PlaybackDisplay; sampleRate: number; channelNames: string[]; disabled?: boolean
  periodic?: boolean; pauseSamples?: number[]
}>()
const layer = ref<HTMLElement | null>(null)
const label = ref<HTMLElement | null>(null)
const selection = ref<MeasurementSelection | null>(null)
const result = ref<MeasurementResult | null>(null)
const invalidSelection = ref(false)
const text = computed(() => invalidSelection.value
  ? { amplitude: '请重新框选连续波形', duration: '', details: '' }
  : result.value ? formatMeasurement(result.value) : null)
const bounds = computed(() => playbackPlotBounds(props.display))
const selectionStyle = computed(() => selection.value ? {
  left: `${selection.value.left}px`, top: `${selection.value.top}px`,
  width: `${selection.value.width}px`, height: `${selection.value.height}px`,
} : {})
const labelPosition = ref({ left: 0, top: 0 })
const labelStyle = computed(() => ({
  left: `${labelPosition.value.left}px`, top: `${labelPosition.value.top}px`,
  maxWidth: `${Math.max(0, bounds.value.right - bounds.value.left)}px`,
}))
let activePointer: number | null = null
let anchor: MeasurementPoint | null = null
let moved = false

function releasePointer() {
  const pointer = activePointer
  activePointer = null
  anchor = null
  if (pointer !== null && layer.value?.hasPointerCapture(pointer)) layer.value.releasePointerCapture(pointer)
}
function clear() {
  releasePointer()
  selection.value = null
  result.value = null
  invalidSelection.value = false
}
function pointerPosition(event: PointerEvent): MeasurementPoint {
  const rect = layer.value!.getBoundingClientRect()
  return { x: event.clientX - rect.left, y: event.clientY - rect.top }
}
function start(event: PointerEvent) {
  if (props.disabled || props.display.position < 2 || event.button !== 0 || !event.isPrimary) return
  const point = pointerPosition(event)
  const { left, right, top, bottom } = bounds.value
  if (point.x < left || point.x > right || point.y < top || point.y >= bottom) return
  releasePointer()
  activePointer = event.pointerId
  anchor = point
  moved = false
  layer.value!.setPointerCapture(event.pointerId)
  event.preventDefault()
}
function move(event: PointerEvent) {
  if (activePointer !== event.pointerId || !anchor) return
  const point = pointerPosition(event)
  if (!moved && Math.hypot(point.x - anchor.x, point.y - anchor.y) < 1) return
  moved = true
  selection.value = selectMeasurement(props.display, props.sampleRate, anchor, point)
  result.value = null
  invalidSelection.value = false
}
async function finish(event: PointerEvent) {
  if (activePointer !== event.pointerId) return
  move(event)
  const selected = selection.value
  if (moved && selected) {
    const { display, periodic } = props
    const breaks = display.breakSamples ?? []
    const hasGap = breaks.some(sample => sample > selected.startSample && sample < selected.endSample)
    const context = periodic ? { position: display.position, breakSamples: [...breaks, ...(props.pauseSamples ?? [])] } : undefined
    result.value = hasGap ? null : measureSelection(selected, display.chunks ?? [display], props.channelNames, props.sampleRate, display.channelOrder, context)
    if (!result.value) {
      invalidSelection.value = Boolean(periodic)
      if (!invalidSelection.value) selection.value = null
    }
  }
  releasePointer()
  await nextTick()
  if (!selected || selected !== selection.value || !label.value) return
  const { offsetWidth: width, offsetHeight: height } = label.value
  const { left: plotLeft, right, top: plotTop, bottom } = bounds.value
  const gap = (props.display.layout?.padding ?? 0) / 2
  const left = Math.max(plotLeft, Math.min(selected.left, right - width))
  const top = Math.max(plotTop, Math.min(selected.top, bottom - height))
  const candidates = [
    { left, top: selected.top - height - gap },
    { left, top: selected.top + selected.height + gap },
    { left: selected.left + selected.width + gap, top },
    { left: selected.left - width - gap, top },
  ]
  labelPosition.value = candidates.find(candidate => candidate.left >= plotLeft && candidate.left + width <= right
    && candidate.top >= plotTop && candidate.top + height <= bottom) ?? { left, top }
}
function outside(event: PointerEvent) {
  const box = selection.value
  if (!box || !layer.value) return
  const { x, y } = pointerPosition(event)
  if (x < box.left || x > box.left + box.width || y < box.top || y > box.top + box.height) clear()
}
watch(() => {
  const { position, seconds, sensitivity, viewport, layout, visibleChannels, verticalPixelsPerMm, channelOrder } = props.display
  return [position, seconds, sensitivity, viewport.width, viewport.height, viewport.top, layout?.rowHeight,
    layout?.padding, layout?.headerHeight, visibleChannels, verticalPixelsPerMm, channelOrder, props.disabled, props.periodic]
}, clear)
onMounted(() => window.addEventListener('pointerdown', outside, true))
onBeforeUnmount(() => {
  window.removeEventListener('pointerdown', outside, true)
  releasePointer()
})
defineExpose({ clear })
</script>

<template>
  <div ref="layer" class="playback-measure-layer" @pointerdown="start" @pointermove="move"
    @pointerup="finish" @pointercancel="clear" @lostpointercapture="activePointer !== null && clear()">
    <div v-if="selection" class="playback-measure-box" :style="selectionStyle" />
    <div v-if="text" ref="label" class="playback-measure-label" :style="labelStyle" role="status" aria-label="测量结果" aria-live="polite">
      <div>{{ text.amplitude }}</div>
      <div v-if="text.duration">{{ text.duration }}</div>
      <div v-if="text.details">{{ text.details }}</div>
    </div>
  </div>
</template>

<style scoped>
.playback-measure-layer { position: absolute; inset: 0; cursor: crosshair; touch-action: none; user-select: none; }
.playback-measure-box { position: absolute; box-sizing: border-box; background: color-mix(in srgb, var(--eeg-color-primary) 8%, transparent); pointer-events: none; }
.playback-measure-label { width: max-content; position: absolute; box-sizing: border-box; padding: var(--eeg-space-4) var(--eeg-space-8); border-radius: var(--eeg-radius-small); box-shadow: var(--eeg-shadow-popup); background: var(--eeg-color-surface); color: var(--eeg-color-text); font-size: var(--eeg-font-body-size); line-height: var(--eeg-font-body-line); overflow-wrap: anywhere; pointer-events: none; }
</style>
