<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, shallowRef, watch } from 'vue'
import { ElButton } from 'element-plus'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import AppButton from '../../common/AppButton.vue'
import AppDialog from '../../common/AppDialog.vue'
import { AppMessage, useStatusMessage } from '../../common/AppMessage'
import type { EventDefinition, WaveformEventMarker } from '../../../types/events'
import PlaybackEventMarkers from '../records/parts/PlaybackEventMarkers.vue'
import WaveformEventToolbar from './WaveformEventToolbar.vue'
import EegWaveform from './EegWaveform.vue'
import WaveformAnalysisPlot from './WaveformAnalysisPlot.vue'
import WaveformDisplaySettings from './WaveformDisplaySettings.vue'
import WaveformMeasurementButton from './WaveformMeasurementButton.vue'
import WaveformMeasurementOverlay from './WaveformMeasurementOverlay.vue'
import ChannelInputSettingsDialog from './parts/ChannelInputSettingsDialog.vue'
import { acquisitionApi } from '../../../api/acquisition'
import { showRequestFailure } from '../../../app/requestFeedback'
import type { PlaybackSamples } from '../../../api/playback'
import type { Ab32TestSettings, AcquisitionSession, LiveMarker, PreviewFilterSettings } from '../../../types/acquisition'
import type { EegChannelCount } from '../../../data/eegElectrodes'
import { duration } from '../patients/format'
import { channelMedians, isOpenWaveformSelect, playbackLayout, type PlaybackDisplay } from '../../../waveform/playback'
import { LIVE_PREVIEW_HISTORY_SECONDS, PreviewBuffer, readPreviewWindow, retainPreviewPrefix } from '../../../waveform/previewBuffer'
import { LivePreviewClock } from '../../../waveform/livePreviewClock'
import { useLivePreviewPerformance } from '../../../waveform/useLivePreviewPerformance'
import { needsSpectrum, type AnalysisPlot, type LiveSpectrum, type SpectrumFrame, type SpectrumSource } from '../../../waveform/spectrum'
import { montageChannelOrder, montageElectrodeNames } from '../../../waveform/montage'
import { activeMontageFor, ensureActiveMontage } from '../../../stores/montage'
import { advancedAccessEnabled } from '../../../stores/auth'
import { backendService } from '../../../stores/backendService'
import { confirmedAcquisitionBox } from '../../../stores/acquisitionBoxConnection'
import { readScreenCalibration, screenCalibrationContext, SCREEN_CALIBRATION_CHANGED, useScreenCalibrationSync } from '../../../waveform/screenCalibration'

import type { VertScale } from '../../../waveform/verticalScale'

const props = defineProps<{
  patient: { id: string; name: string }
  minutes: number | null
  channelCount?: EegChannelCount
  previewFilters?: PreviewFilterSettings
  ab32?: Ab32TestSettings
  initialSession?: AcquisitionSession
}>()
const emit = defineEmits<{ close: []; history: [] }>()
const route = useRoute()
const router = useRouter()
useScreenCalibrationSync()
const patientsPath = '/workstation/patients'
const session = shallowRef(props.initialSession)
const connectionAvailable = computed(() => {
  const box = confirmedAcquisitionBox.value
  const deviceId = props.ab32?.device_id ?? session.value?.snapshot?.device_id
  return box !== null && (deviceId == null || box.id === deviceId)
})
type PreviewUpdate = { samples: PlaybackSamples; chunks: PlaybackSamples[]; breakSamples: number[]; pauseSamples: number[] }
const preview = shallowRef<PreviewUpdate & { position: number }>()
const extraPlot = ref<AnalysisPlot>()
const vertScale = ref<VertScale>()
const fftSmoothing = ref(0.9)
const fftSource = ref<SpectrumSource>('filtered')
const liveSpectrum = shallowRef<LiveSpectrum>()
const spectrum = computed<SpectrumFrame | undefined>(() => {
  const frame = liveSpectrum.value
  if (!frame) return
  const { end_sample, window_size, raw, filtered } = frame
  return { end_sample, window_size, amplitudes: fftSource.value === 'raw' || filtered === undefined ? raw : filtered }
})
const spectrumUnavailable = computed(() => !spectrum.value?.amplitudes && Boolean(
  terminal.value || liveSpectrum.value?.unavailable ||
  (fftSource.value === 'filtered' && liveSpectrum.value?.raw && liveSpectrum.value.filtered === null),
))
const channelBaseline = shallowRef<number[]>()
const previewClock = new LivePreviewClock()
let latestPreview: PreviewUpdate | undefined
let previewFrame: number | undefined
const descriptor = computed(() => session.value?.descriptor ?? undefined)
const examination = computed(() => ({
  patientName: props.patient.name,
  examinationNumber: session.value?.examination_code,
  sampleRate: descriptor.value?.sample_rate_hz ?? props.ab32?.sample_rate_hz,
  channelCount: descriptor.value?.channels.length ?? props.channelCount,
  gain: session.value?.snapshot?.gain ?? props.ab32?.gain,
}))
const displayDescriptor = computed(() => descriptor.value && {
  ...descriptor.value,
  channels: descriptor.value.channels.map((channel, index) => ({ ...channel, name: `CH${index + 1}` })),
})
const montage = computed(() => activeMontageFor(descriptor.value?.channels.length ?? 0))
const channelOrder = computed(() => montageChannelOrder(montage.value, descriptor.value?.channels.length ?? 0))
const electrodeNames = computed(() => montageElectrodeNames(channelOrder.value, montage.value))
const channelNames = computed(() => displayDescriptor.value?.channels.map(channel => channel.name) ?? [])
const previewFilters = computed(() => session.value?.snapshot?.preview_filters)
const unfilteredPreview = computed(() => {
  const filters = previewFilters.value
  return !filters || (filters.notch === 'off' && filters.low_hz == null && filters.high_hz == null)
})
const buffer = new PreviewBuffer(LIVE_PREVIEW_HISTORY_SECONDS)
const liveMarkers = shallowRef<WaveformEventMarker[]>([])
const markerRows = ref(0)
const eventToolbar = ref<InstanceType<typeof WaveformEventToolbar>>()
const scroller = ref<HTMLElement>()
const viewport = reactive({ width: 0, height: 0, left: 0, top: 0 })
const spacing = reactive({ padding: 0, minimumRowHeight: 0, headerHeight: 0 })
const selectedChannels = ref<number[]>([])
const draft = reactive<{ sensitivity: number | undefined; seconds: number }>({ sensitivity: 50, seconds: 10 })
const settings = reactive({ sensitivity: 50, seconds: 10 })
const validation = ref('')
const verticalPixelsPerMm = ref<number>()
const layout = computed(() => playbackLayout(
  viewport.height, selectedChannels.value.length, spacing.padding, spacing.minimumRowHeight, spacing.headerHeight * Math.max(1, markerRows.value),
))
const display = computed<PlaybackDisplay | undefined>(() => preview.value && ({
  ...preview.value.samples,
  chunks: preview.value.chunks,
  position: preview.value.position,
  breakSamples: preview.value.breakSamples,
  channelOrder: channelOrder.value,
  visibleChannels: selectedChannels.value,
  sensitivity: settings.sensitivity,
  seconds: settings.seconds,
  viewport: { ...viewport },
  layout: layout.value,
  verticalPixelsPerMm: verticalPixelsPerMm.value,
  gain: session.value?.snapshot?.gain ?? props.ab32?.gain ?? 12,
  channelBaseline: unfilteredPreview.value ? channelBaseline.value : undefined,
}))
watch(() => descriptor.value?.channels.length, count => {
  selectedChannels.value = Array.from({ length: count || 0 }, (_, i) => i)
}, { immediate: true })
let resizeObserver: ResizeObserver | undefined
function measureViewport() {
  const element = scroller.value
  if (!element) return
  viewport.width = element.clientWidth
  viewport.height = element.clientHeight
  viewport.top = element.scrollTop
  const styles = getComputedStyle(element)
  spacing.padding = parseFloat(styles.getPropertyValue('--eeg-space-panel'))
  spacing.minimumRowHeight = parseFloat(styles.getPropertyValue('--eeg-space-28'))
  spacing.headerHeight = parseFloat(styles.getPropertyValue('--eeg-space-24'))
}
watch(scroller, element => {
  resizeObserver?.disconnect()
  if (!element) return
  resizeObserver = new ResizeObserver(measureViewport)
  resizeObserver.observe(element)
  measureViewport()
}, { flush: 'post' })
function syncCalibration() {
  verticalPixelsPerMm.value = readScreenCalibration(screenCalibrationContext()).vertical ?? undefined
}
function applySensitivity() {
  const value = draft.sensitivity
  validation.value = value != null && Number.isFinite(value) && value >= 1 && value <= 1000
    ? '' : '灵敏度请输入 1–1000 µV/mm。'
  if (!validation.value) settings.sensitivity = value!
}
function applyWindow() { settings.seconds = draft.seconds }
function applyDisplay() { applySensitivity(); if (!validation.value) applyWindow() }
function restoreDisplay() {
  selectedChannels.value = descriptor.value?.channels.map((_, i) => i) || []
  draft.sensitivity = 50
  draft.seconds = 10
  applyDisplay()
}
const now = ref(Date.now())
const busy = ref(false)
const saveDialogOpen = ref(false)
const returnAfterSave = ref(false)
const captureStates: AcquisitionSession['state'][] = ['recording', 'pausing', 'paused', 'resuming']
const capturing = computed(() => session.value != null && captureStates.includes(session.value.state))
const pausePending = computed(() => session.value?.state === 'pausing' || session.value?.state === 'resuming')
const hardwareSettingsOpen = ref(false)
const hardwareSettingsAvailable = computed(() => advancedAccessEnabled.value && session.value?.state === 'paused')
watch(hardwareSettingsAvailable, (available) => { if (!available) hardwareSettingsOpen.value = false })
const previewFrozen = computed(() => session.value?.state === 'paused' || session.value?.state === 'resuming')
const previewPerformance = useLivePreviewPerformance(() => session.value?.state === 'recording')
const markerDisabled = computed(() => session.value?.state !== 'recording' || busy.value)
const error = ref('')
const readTimedOut = computed(() => session.value?.error?.code === 'read_timeout')
const displayedError = computed(() => {
  const sessionError = session.value?.error
  if (sessionError?.code === 'pause_failed' || sessionError?.code === 'resume_failed') {
    return [sessionError.message, sessionError.cleanup_warning].filter(message => message && message !== error.value).join(' ')
  }
  const message = readTimedOut.value ? sessionError?.cleanup_warning : sessionError?.message
  return message && message !== error.value ? message : ''
})
const connected = ref(false)
useStatusMessage(displayedError, 'error', { duration: 0 })
useStatusMessage(() => backendService.ready.value && session.value?.state === 'recording' && !connected.value && !displayedError.value && !error.value
  ? '波形预览暂未更新，采集状态以上次确认结果为准。' : '', 'warning', { duration: 0 })
const requestKey = crypto.randomUUID()
const sessionProgress = {
  preparing: 0, ready: 1, recording: 2, pausing: 2, paused: 2, resuming: 2, stopping: 3,
  completed: 4, cancelled: 4, failed: 4, interrupted: 4,
} satisfies Record<AcquisitionSession['state'], number>
const terminal = computed(() => session.value && sessionProgress[session.value.state] === sessionProgress.completed)
const measurementEnabled = ref(false)
const periodicMeasurement = ref(false)
// 测量使用静止的预览帧，仅在暂停已确认或采集已完成时开放。
const measurementStateAllowed = computed(() => session.value?.state === 'paused' || session.value?.state === 'completed')
const measurementAvailable = computed(() => {
  const frame = preview.value
  const first = frame?.chunks[0]?.first_sample_index
  return measurementStateAllowed.value && selectedChannels.value.length > 0
    && frame !== undefined && first !== undefined && frame.position - first >= 2
})
watch(measurementAvailable, available => { if (!available) measurementEnabled.value = false })
function toggleMeasurement() {
  if (measurementAvailable.value) measurementEnabled.value = !measurementEnabled.value
}
function measurementEscape(event: KeyboardEvent) {
  if (event.key !== 'Escape' || isOpenWaveformSelect(event) || !measurementEnabled.value) return
  event.preventDefault(); event.stopImmediatePropagation(); measurementEnabled.value = false
}
const limit = computed(() => session.value ? session.value.snapshot?.duration_minutes : props.minutes)
const elapsed = computed(() => {
  const current = session.value
  if (!current?.started_at) return 0
  return Math.max(0, Math.floor(
    (current.paused_at ?? current.ended_at ?? now.value / 1000) - current.started_at - (current.paused_seconds ?? 0),
  ))
})
const timeText = computed(() => duration(limit.value ? Math.max(0, limit.value * 60 - elapsed.value) : elapsed.value))
const status = computed(() => {
  if (terminal.value && readTimedOut.value) return '采集已停止'
  switch (session.value?.state) {
    case 'ready': return connectionAvailable.value ? '采集盒已就绪' : '采集盒未连接'
    case 'recording': return '正在采集'
    case 'pausing': return '正在暂停采集'
    case 'paused': return '采集已暂停'
    case 'resuming': return '正在继续采集'
    case 'stopping': return !session.value.started_at ? '正在取消采集' : '正在保存检查'
    case 'completed': return ''
    case 'failed':
    case 'interrupted': return '采集中断，未生成完整检查'
    case 'cancelled': return '采集已取消'
    default: return '正在准备采集盒'
  }
})

let socket: WebSocket | undefined
let reconnect: ReturnType<typeof setTimeout> | undefined
let timer: ReturnType<typeof setInterval> | undefined
let disposed = false
let saveNotified = false
let canAutoStart = true

function previewEnd(samples: PlaybackSamples) {
  return samples.first_sample_index + samples.sample_count
}

function animatePreview(time: number) {
  previewFrame = undefined
  const update = latestPreview
  const rate = descriptor.value?.sample_rate_hz
  if (!update || !rate || previewFrozen.value) return
  const position = previewClock.advance(time, rate, update.chunks[0]!.first_sample_index, previewEnd(update.samples))
  previewPerformance.observeBuffer(previewClock.running, time)
  if (preview.value?.position !== position || preview.value.samples !== update.samples) {
    preview.value = { ...update, position }
  }
  if (previewClock.running) queuePreviewFrame()
}

function queuePreviewFrame() {
  if (previewFrame === undefined) previewFrame = requestAnimationFrame(animatePreview)
}

function receivePreview(update: PreviewUpdate) {
  if (latestPreview && previewEnd(update.samples) <= previewEnd(latestPreview.samples)) return
  if (unfilteredPreview.value && !channelBaseline.value) channelBaseline.value = channelMedians(update.samples)
  latestPreview = update
  if (previewFrozen.value) {
    if (!preview.value) preview.value = { ...update, position: previewEnd(update.samples) }
    return
  }
  queuePreviewFrame()
}

function cancelPreviewFrame() {
  if (previewFrame !== undefined) cancelAnimationFrame(previewFrame)
  previewFrame = undefined
}

function rememberMarkers(markers: LiveMarker[]) {
  const cutoff = (display.value?.position ?? 0) - (descriptor.value?.sample_rate_hz ?? 0) * 20
  const visible = new Map(liveMarkers.value.filter(marker => marker.sample_index >= cutoff)
    .map(marker => [marker.marker_uid, marker]))
  for (const { event, sample_index } of markers) {
    if (sample_index < cutoff) continue
    visible.set(event.marker_uid, {
      marker_uid: event.marker_uid, sample_index, version: 1,
      event_name_snapshot: event.name, event_color_snapshot: event.color,
    })
  }
  liveMarkers.value = Array.from(visible.values()).slice(-512)
}

async function markEvent(event: EventDefinition) {
  const current = session.value
  if (busy.value || current?.state !== 'recording') return
  try {
    const marker = await acquisitionApi.mark(current.id, {
      marker_uid: crypto.randomUUID(), event_uid: event.event_uid, event_version: event.version,
    })
    if (!disposed) rememberMarkers([marker])
  } catch (cause) {
    if (!disposed) {
      showRequestFailure(cause, cause instanceof Error ? cause.message : '标记未能保存', 'warning')
      void eventToolbar.value?.refresh()
    }
  }
}

function disconnect() {
  clearTimeout(reconnect)
  const previous = socket
  socket = undefined
  previous?.close()
  connected.value = false
}
function syncFftSubscription() {
  if (socket?.readyState !== WebSocket.OPEN) return
  socket.send(JSON.stringify({ type: 'fft', enabled: needsSpectrum(extraPlot.value) }))
}
watch(extraPlot, value => {
  if (!needsSpectrum(value)) liveSpectrum.value = undefined
  if (!value) fftSource.value = 'filtered'
  syncFftSubscription()
})
function apply(value: AcquisitionSession) {
  const previous = session.value
  if (disposed || terminal.value) return
  if (previous && (value.id !== previous.id || sessionProgress[value.state] < sessionProgress[previous.state])) return
  if (previous && (value.pause_revision ?? 0) < (previous.pause_revision ?? 0)) return
  session.value = value
  if (previewFrozen.value) {
    cancelPreviewFrame()
    previewClock.suspend()
  }
  if ((previous?.paused_seconds ?? 0) !== (value.paused_seconds ?? 0)) liveSpectrum.value = undefined
  if (terminal.value) {
    disconnect()
    cancelPreviewFrame()
    if (latestPreview) preview.value = { ...latestPreview, position: previewEnd(latestPreview.samples) }
  }
  if (value.state === 'completed' && !readTimedOut.value && !saveNotified) {
    saveNotified = true
    AppMessage('success', '已保存到历史检查')
  }
}
function connect() {
  const id = session.value?.id
  if (disposed || terminal.value || !id || socket) return
  const connection = acquisitionApi.stream(id)
  connection.binaryType = 'arraybuffer'
  let gapSamples: number[] = []
  let pauseSamples: number[] = []
  socket = connection
  connection.onopen = () => {
    if (socket !== connection) return
    connected.value = true
    if (needsSpectrum(extraPlot.value)) syncFftSubscription()
  }
  connection.onmessage = (event) => {
    if (socket !== connection) return
    if (event.data instanceof ArrayBuffer) {
      const current = descriptor.value
      if (!current) return
      const samples = readPreviewWindow(event.data, current.channels.length, current.sample_rate_hz)
      if (samples) {
        const first = samples.first_sample_index
        const history = current.sample_rate_hz * LIVE_PREVIEW_HISTORY_SECONDS - samples.sample_count
        const prefix = retainPreviewPrefix(latestPreview?.chunks ?? [], first, history)
        const priorBreaks = latestPreview?.breakSamples.filter(index =>
          index >= (prefix[0]?.first_sample_index ?? first) && index < first) ?? []
        if (prefix.length && previewEnd(prefix.at(-1)!) < first) priorBreaks.push(first)
        receivePreview({ samples, chunks: [...prefix, samples], pauseSamples, breakSamples: [...priorBreaks,
          ...gapSamples.filter(index => index >= first && index < previewEnd(samples))] })
      }
      gapSamples = []
      return
    }
    const message = JSON.parse(event.data)
    if (message.session_id !== id || message.schema_version !== 1) return
    if (message.type === 'state') {
      apply(message.payload)
      void startWhenReady()
    }
    if (message.type === 'markers') rememberMarkers(message.payload)
    if (message.type === 'fft' && !previewFrozen.value && needsSpectrum(extraPlot.value)) {
      liveSpectrum.value = message.payload
    }
    if (message.type === 'preview_gaps' && Array.isArray(message.payload)) {
      gapSamples = message.payload.filter(Number.isSafeInteger).sort((a: number, b: number) => a - b)
    }
    if (message.type === 'preview_pauses' && Array.isArray(message.payload)) {
      pauseSamples = message.payload.filter(Number.isSafeInteger)
    }
    if (message.type === 'preview' && descriptor.value) {
      buffer.append(message.payload, descriptor.value.sample_rate_hz)
      const chunks = buffer.visible().slice()
      const breakSamples = chunks.flatMap((batch, index) => {
        const indices = (batch.gaps ?? []).map(gap => gap.sample_index).filter(Number.isSafeInteger)
        if (index && previewEnd(chunks[index - 1]!) < batch.first_sample_index) indices.unshift(batch.first_sample_index)
        return indices
      })
      receivePreview({ samples: message.payload, chunks, breakSamples, pauseSamples })
    }
  }
  connection.onclose = () => {
    if (socket !== connection || disposed) return
    socket = undefined
    connected.value = false
    if (!previewFrozen.value) liveSpectrum.value = undefined
    reconnect = setTimeout(() => void refresh(), 1000)
  }
}
async function refresh() {
  const id = session.value?.id
  if (disposed || !id) return
  try {
    apply(await acquisitionApi.get(id))
    connect()
    void startWhenReady()
  } catch {
    if (!disposed && !terminal.value) reconnect = setTimeout(() => void refresh(), 2000)
  }
}
async function start() {
  if (disposed || busy.value) return
  canAutoStart = true
  error.value = ''
  if (!session.value) {
    if (!connectionAvailable.value || !props.ab32 || !props.channelCount) {
      error.value = '请先连接采集盒'
      AppMessage('error', error.value)
      return
    }
    busy.value = true
    try {
      apply(await acquisitionApi.prepare(
        props.patient.id, requestKey, props.minutes, props.channelCount, props.ab32, props.previewFilters,
      ))
    } catch (cause) {
      if (!disposed) error.value = showRequestFailure(cause, cause instanceof Error ? cause.message : '无法开始采集，请重试。')
      return
    } finally {
      busy.value = false
    }
  }
  connect()
  await startWhenReady()
}
async function startWhenReady() {
  const current = session.value
  if (disposed || busy.value || !canAutoStart || current?.state !== 'ready' || current.started_at != null) return
  canAutoStart = false
  if (!connectionAvailable.value) {
    error.value = '请先连接采集盒'
    AppMessage('error', error.value)
    return
  }
  busy.value = true
  try {
    apply(await acquisitionApi.start(current.id))
  } catch (cause) {
    if (disposed) return
    error.value = showRequestFailure(cause, cause instanceof Error ? cause.message : '无法开始采集，请重试。')
    void refresh()
  } finally {
    busy.value = false
  }
}

async function stop() {
  if (busy.value || !session.value || terminal.value) return false
  canAutoStart = false
  busy.value = true
  error.value = ''
  try {
    apply(await acquisitionApi.stop(session.value.id))
    return true
  } catch (cause) {
    if (!disposed) {
      error.value = showRequestFailure(cause, cause instanceof Error ? cause.message : '停止结果未确认，请检查采集状态。')
      void refresh()
    }
    return false
  } finally {
    busy.value = false
  }
}
async function allowDeviceDisconnect(deviceId: number) {
  if (capturing.value) {
    AppMessage('warning', '数据采集中，无法断开连接')
    return false
  }
  if ((session.value?.snapshot?.device_id ?? props.ab32?.device_id) !== deviceId) return true
  if (busy.value) {
    AppMessage('warning', '采集操作进行中，请稍后再断开采集盒。')
    return false
  }
  if (!session.value || terminal.value || session.value.state === 'stopping') return true
  return stop()
}
defineExpose({ allowDeviceDisconnect })
async function toggleCapturePause() {
  const current = session.value
  if (busy.value || !current || (current.state !== 'recording' && current.state !== 'paused')) return
  busy.value = true
  error.value = ''
  try {
    const command = current.state === 'paused' ? acquisitionApi.resume : acquisitionApi.pause
    apply(await command(current.id))
  } catch (cause) {
    if (disposed) return
    error.value = showRequestFailure(cause, cause instanceof Error ? cause.message : '采集状态切换失败，请重试。')
    void refresh()
  } finally { busy.value = false }
}
function saveAndReturn() {
  if (busy.value || !capturing.value) return
  saveDialogOpen.value = false
  returnAfterSave.value = true
  void stop()
}

watch([() => session.value?.state, busy, returnAfterSave], ([state, commandPending, shouldReturn]) => {
  if (!capturing.value) saveDialogOpen.value = false
  if (!shouldReturn || commandPending || state === 'stopping') return
  returnAfterSave.value = false
  if (state !== 'completed') return
  if (router.options.history.state.back === patientsPath) router.back()
  else emit('close')
})

if (route.name === 'realtime-acquisition') {
  onBeforeRouteLeave(to => {
    if (to.path === '/login' || to.path === '/change-password') return true
    if (!busy.value && (!session.value || terminal.value)) return true
    if (to.path === patientsPath && capturing.value && !returnAfterSave.value) {
      saveDialogOpen.value = true
    } else {
      AppMessage('warning', '请先停止采集并保存，再返回')
    }
    return false
  })
}
onMounted(() => {
  void ensureActiveMontage()
  syncCalibration()
  window.addEventListener('keydown', measurementEscape, true)
  window.addEventListener('resize', syncCalibration)
  window.addEventListener(SCREEN_CALIBRATION_CHANGED, syncCalibration)
  timer = setInterval(() => { now.value = Date.now() }, 250)
  void start()
})
onUnmounted(() => {
  disposed = true
  resizeObserver?.disconnect()
  window.removeEventListener('keydown', measurementEscape, true)
  window.removeEventListener('resize', syncCalibration)
  window.removeEventListener(SCREEN_CALIBRATION_CHANGED, syncCalibration)
  clearInterval(timer)
  cancelPreviewFrame()
  disconnect()
})
</script>

<template>
  <main class="record-playback workstation-waveform-page" aria-label="实时脑电采集">
    <div class="playback-layout" :class="{ 'with-analysis-plot': extraPlot !== undefined }">
      <section class="playback-main" aria-label="实时脑电波形">
        <WaveformEventToolbar ref="eventToolbar" :show-events="Boolean(descriptor?.capabilities.markers)" :disabled="markerDisabled" @mark="markEvent">
          <WaveformMeasurementButton :active="measurementEnabled" :disabled="!measurementAvailable"
            :disabled-hint="measurementStateAllowed ? '暂无可测量的波形' : '暂停或完成采集后可框选测量'" @toggle="toggleMeasurement" />
        </WaveformEventToolbar>
        <div ref="scroller" class="playback-wave-scroll" @scroll="measureViewport">
          <div v-if="descriptor && display && selectedChannels.length" class="playback-wave-content" :style="{ height: `${layout.height}px` }">
            <div class="playback-wave-viewport" :style="{ height: `${viewport.height}px` }">
              <EegWaveform :descriptor="displayDescriptor" :playback="display" :channel-names="electrodeNames" :vert-scale="vertScale" :moving="session?.state === 'recording'" :point-measurement-disabled="measurementEnabled && measurementAvailable"
                @waveform-drawn="previewPerformance.observeWaveformDrawn" live />
              <PlaybackEventMarkers :display="display" :sample-rate="descriptor.sample_rate_hz"
                :sample-count="display.position" :markers="liveMarkers" :enabled="false"
                :selected-uid="null" display-only @label-rows="markerRows = $event" />
              <WaveformMeasurementOverlay v-if="measurementEnabled && measurementAvailable" :display="display"
                :sample-rate="descriptor.sample_rate_hz" :channel-names="channelNames"
                :periodic="advancedAccessEnabled && periodicMeasurement" :pause-samples="preview?.pauseSamples" />
            </div>
          </div>
          <ElEmpty v-else class="playback-empty" :description="display ? '请选择需要显示的通道' : terminal ? '暂无波形' : '等待实时波形'" />
        </div>
        <div class="playback-transport">
          <div class="playback-controls realtime-controls">
            <ElButton v-if="session && !terminal" class="client-button accent" native-type="button" type="primary"
              :loading="busy || session.state === 'stopping'" @click="stop">停止采集</ElButton>
            <AppButton v-if="advancedAccessEnabled && capturing" appearance="outline" native-type="button"
              :disabled="busy || pausePending" @click="toggleCapturePause">
              {{ previewFrozen ? '继续采集' : '暂停采集' }}
            </AppButton>
            <AppButton v-if="advancedAccessEnabled && capturing" appearance="outline" native-type="button"
              :disabled="busy || !hardwareSettingsAvailable" @click="hardwareSettingsOpen = true">硬件设置</AppButton>
            <ElButton v-if="session?.state === 'completed'" class="client-button" native-type="button" @click="emit('history')">查看历史检查</ElButton>
            <ElButton v-if="terminal || (!session && !busy)" class="client-button" native-type="button" @click="emit('close')">关闭</ElButton>
            <span>{{ limit ? '剩余时间' : '已采集时长' }} <strong :aria-label="limit ? '剩余时间' : '已采集时长'">{{ timeText }}</strong></span>
            <span role="status">{{ status }}</span>
          </div>
        </div>
      </section>
      <WaveformAnalysisPlot v-if="extraPlot" :kind="extraPlot" v-model:source="fftSource" v-model:smoothing="fftSmoothing"
        :descriptor="displayDescriptor" :display="extraPlot === 'head-plot' ? display : undefined" :channel-names="electrodeNames"
        :channel-order="channelOrder" :spectrum="spectrum" :moving="session?.state === 'recording'" :seek-revision="session?.paused_seconds"
        :unavailable="spectrumUnavailable" />
      <WaveformDisplaySettings variant="acquisition" :examination="examination" :descriptor="displayDescriptor"
        v-model:channels="selectedChannels" v-model:extra-plot="extraPlot" v-model:vert-scale="vertScale"
        v-model:periodic-measurement="periodicMeasurement"
        :advanced-options-visible="advancedAccessEnabled"
        v-model:sensitivity="draft.sensitivity" v-model:seconds="draft.seconds" :validation="validation"
        @sensitivity-blur="applySensitivity" @window-change="applyWindow" @defaults="restoreDisplay" @apply="applyDisplay" />
    </div>
    <ChannelInputSettingsDialog v-if="hardwareSettingsOpen && hardwareSettingsAvailable && session"
      :session-id="session.id" @close="hardwareSettingsOpen = false" />
    <AppDialog v-if="saveDialogOpen" title="保存数据" message="本次采集数据是否保存？"
      width="var(--eeg-dialog-confirmation)" height="var(--eeg-dialog-confirmation-height)" @close="saveDialogOpen = false">
      <template #footer>
        <AppButton native-type="button" @click="saveDialogOpen = false">取消</AppButton>
        <AppButton native-type="button" class="accent" type="primary" :disabled="busy" @click="saveAndReturn">保存</AppButton>
      </template>
    </AppDialog>
  </main>
</template>

<style scoped>
.realtime-controls { flex-wrap: wrap; }
</style>
