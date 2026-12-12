<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, shallowRef, watch, watchPostEffect } from 'vue'
import type { DeviceDescriptor } from '../../../types/acquisition'
import type { MeasurementPoint } from '../../../waveform/measurement'
import { hitWaveformPoint, projectWaveformPoint, type WaveformSamplePoint } from '../../../waveform/pointMeasurement'
import { drawPlayback, playbackPlotBounds, PLAYBACK_LABEL_WIDTH, type PlaybackDisplay } from '../../../waveform/playback'
import { autoVerticalBounds, type VertScale, type VerticalBounds } from '../../../waveform/verticalScale'
const props = defineProps<{ descriptor?: DeviceDescriptor; playback?: PlaybackDisplay; live?: boolean; channelNames?: string[]; pointMeasurementDisabled?: boolean; firstTimestamp?: number; vertScale?: VertScale; axisRevision?: number; moving?: boolean }>()
const emit = defineEmits<{ waveformDrawn: [position: number, revision?: number] }>()
const canvas = ref<HTMLCanvasElement | null>(null)
const cursor = ref<MeasurementPoint | null>(null)
const pinned = ref<WaveformSamplePoint[]>([])
const coordinates = ref<HTMLElement | null>(null)
const coordinatePosition = ref<MeasurementPoint | null>(null)
let dismissedAt: MeasurementPoint | null = null
let coordinateGap = 8
const emptyBounds: Readonly<Record<number, VerticalBounds>> = {}
const autoAxis = shallowRef(emptyBounds)
let lastAxisPosition = -Infinity
let lastAxisDisplay: PlaybackDisplay | undefined
let lastAxisRevision: number | undefined
watch([() => props.playback, () => props.vertScale, () => props.descriptor?.sample_rate_hz,
  () => props.axisRevision, () => props.moving], ([display, scale, rate, revision, moving]) => {
  if (scale !== 'auto' || !display || !rate) {
    lastAxisDisplay = undefined
    autoAxis.value = emptyBounds
    return
  }
  const firstVisibleSample = lastAxisPosition < 1 && display.position >= 1
  const refresh = !moving || firstVisibleSample || revision !== lastAxisRevision || display.position < lastAxisPosition ||
    display.position - lastAxisPosition >= rate || !lastAxisDisplay ||
    display.seconds !== lastAxisDisplay.seconds || display.visibleChannels !== lastAxisDisplay.visibleChannels ||
    display.channelOrder !== lastAxisDisplay.channelOrder || display.gain !== lastAxisDisplay.gain ||
    display.channelBaseline !== lastAxisDisplay.channelBaseline
  if (refresh) {
    autoAxis.value = autoVerticalBounds(display, rate)
    lastAxisPosition = display.position
    lastAxisDisplay = display
    lastAxisRevision = revision
  }
}, { immediate: true })
const displayForDraw = computed(() => props.playback && (props.vertScale === undefined ? props.playback : {
  ...props.playback, verticalAxis: props.vertScale === 'auto' ? autoAxis.value : props.vertScale,
}))
const hovered = computed(() => cursor.value ? pointAt(cursor.value) : null)
const timeAxis = computed(() => props.playback ? playbackPlotBounds(props.playback).bottom : 0)
const projectedPoints = computed(() => {
  const playback = displayForDraw.value
  const { descriptor } = props
  if (!playback || !descriptor) return []
  return pinned.value.map(point => projectWaveformPoint(playback, descriptor.sample_rate_hz, point))
    .filter(point => point !== null)
})

function localPoint(event: MouseEvent): MeasurementPoint | null {
  const rect = canvas.value?.getBoundingClientRect()
  return rect ? { x: event.clientX - rect.left, y: event.clientY - rect.top } : null
}
function pointAt(point: MeasurementPoint) {
  const playback = displayForDraw.value
  const { descriptor, pointMeasurementDisabled } = props
  return playback && descriptor && !pointMeasurementDisabled
    ? hitWaveformPoint(playback, descriptor.sample_rate_hz, point) : null
}
function moveCursor(event: PointerEvent) {
  if (event.pointerType !== 'mouse' || props.pointMeasurementDisabled) return
  if (dismissedAt?.x === event.clientX && dismissedAt.y === event.clientY) return
  dismissedAt = null
  cursor.value = localPoint(event)
}
function clearHover() {
  cursor.value = null
  coordinatePosition.value = null
  dismissedAt = null
}
function pinPoint(event: MouseEvent) {
  const local = localPoint(event)
  const point = local && pointAt(local)
  if (!point) return
  const { channel, sampleIndex } = point
  if (!pinned.value.some(pin => pin.channel === channel && pin.sampleIndex === sampleIndex)) pinned.value.push({ channel, sampleIndex })
  clearHover()
  dismissedAt = { x: event.clientX, y: event.clientY }
}

function fitCoordinateLabel(anchor: number, size: number, start: number, end: number) {
  const preferred = anchor + coordinateGap + size <= end ? anchor + coordinateGap : anchor - coordinateGap - size
  return Math.max(start, Math.min(preferred, end - size))
}
watchPostEffect(() => {
  const mouse = cursor.value
  const label = coordinates.value
  if (!hovered.value || !mouse || !label || !canvas.value) return
  const rect = canvas.value.getBoundingClientRect()
  coordinatePosition.value = {
    x: fitCoordinateLabel(mouse.x, label.offsetWidth, Math.max(0, -rect.left), Math.min(rect.width, window.innerWidth - rect.left)),
    y: fitCoordinateLabel(mouse.y, label.offsetHeight, Math.max(0, -rect.top), Math.min(rect.height, window.innerHeight - rect.top)),
  }
})
watch(() => props.pointMeasurementDisabled, disabled => { if (disabled) clearHover() })
let observer: ResizeObserver | undefined
let frame: number | undefined
function scheduleDraw() {
  if (frame !== undefined) return
  frame = requestAnimationFrame(() => { frame = undefined; draw() })
}
function draw() {
  const playback = displayForDraw.value
  const { descriptor, channelNames, firstTimestamp } = props
  if (!canvas.value || !descriptor || !playback) return
  if (drawPlayback(canvas.value, playback, channelNames || descriptor.channels.map(channel => channel.name),
    descriptor.sample_rate_hz, firstTimestamp)) {
    emit('waveformDrawn', playback.position, props.axisRevision)
  }
}
// Both views replace the display snapshot when playback or geometry changes.
// Deep watching it scans every sample again before the canvas can draw.
watch([displayForDraw, () => props.descriptor?.sample_rate_hz, () => props.channelNames, () => props.firstTimestamp], draw)
onMounted(() => {
  observer = new ResizeObserver(scheduleDraw)
  if (canvas.value) {
    coordinateGap = parseFloat(getComputedStyle(canvas.value).getPropertyValue('--eeg-space-8')) || coordinateGap
    observer.observe(canvas.value)
  }
  draw()
})
onUnmounted(() => {
  observer?.disconnect()
  if (frame !== undefined) cancelAnimationFrame(frame)
})
</script>
<template>
  <div class="eeg-waveform-viewport">
    <canvas ref="canvas" class="eeg-waveform" :aria-label="live ? '实时脑电波形' : '脑电回放波形'" :aria-description="playback?.channelBaseline ? '纵轴幅值相对通道固定基线' : undefined" :data-channel-count="playback?.visibleChannels.length" :data-sensitivity="playback?.sensitivity"
      @pointermove="moveCursor" @pointerleave="clearHover" @dblclick="pinPoint" />
    <div v-if="hovered" class="waveform-point-layer" :style="{ '--point-x': `${hovered.x}px`, '--point-y': `${hovered.y}px`, '--amplitude-axis': `${PLAYBACK_LABEL_WIDTH}px`, '--time-axis': `${timeAxis}px` }">
      <span class="waveform-point-guide horizontal" aria-hidden="true" />
      <span class="waveform-point-guide vertical" aria-hidden="true" />
      <div ref="coordinates" class="waveform-point-label" role="tooltip" :style="coordinatePosition
        ? { left: `${coordinatePosition.x}px`, top: `${coordinatePosition.y}px` } : { visibility: 'hidden' }">
        <span class="waveform-point-amplitude">纵坐标：{{ hovered.amplitude.toFixed(1) }}uV</span>
        <span class="waveform-point-time">横坐标：{{ hovered.time.toFixed(3) }}s</span>
      </div>
    </div>
    <span v-for="point in projectedPoints" :key="`${point.channel}:${point.sampleIndex}`" class="waveform-point-pin" role="img" aria-label="临时测量点"
      :style="{ left: `${point.x}px`, top: `${point.y}px` }" />
  </div>
</template>
<style scoped>
.eeg-waveform-viewport { position: relative; --point-color: var(--el-text-color-primary); }
.eeg-waveform { width: 100%; height: 896px; display: block; }
.waveform-point-layer { position: absolute; inset: 0; pointer-events: none; }
.waveform-point-guide { position: absolute; color: var(--point-color); }
.waveform-point-guide.horizontal { left: var(--amplitude-axis); top: var(--point-y); width: calc(var(--point-x) - var(--amplitude-axis)); border-top: 1px dashed; }
.waveform-point-guide.vertical { left: var(--point-x); top: var(--point-y); height: calc(var(--time-axis) - var(--point-y)); border-left: 1px dashed; }
.waveform-point-label { position: absolute; width: max-content; display: grid; padding: var(--eeg-space-4) var(--eeg-space-8); border-radius: var(--eeg-radius-small); background: var(--point-color); color: var(--eeg-color-inverse); font-size: var(--eeg-font-caption-size); line-height: var(--eeg-font-caption-line); white-space: nowrap; font-variant-numeric: tabular-nums; }
.waveform-point-pin { position: absolute; width: var(--eeg-space-8); height: var(--eeg-space-8); transform: translate(-50%, -50%); box-sizing: border-box; border: 1px solid var(--eeg-color-inverse); border-radius: 50%; background: var(--point-color); pointer-events: none; }
</style>
