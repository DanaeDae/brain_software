import { computed, ref, shallowRef, watch } from 'vue'
import { getSessionGeneration } from '../api/client'
import { recordPerformance, type PlaybackOperation } from '../api/performance'
import { playbackApi, type PlaybackMetadata, type PlaybackSamples } from '../api/playback'
import { showRequestFailure } from '../app/requestFeedback'
import { channelMedians, playbackReadBlockSize } from './playback'

export function usePlaybackSession(options: {
  patientId: () => string
  recordId: () => number
  seconds: () => number
  playbackRate: () => number
  onMetadata: (metadata: PlaybackMetadata) => void
  beforeAdvance: (now: number) => void
}) {
  const metadata = ref<PlaybackMetadata | null>(null)
  const loading = ref(true)
  const error = ref('')
  const playing = ref(false)
  const position = ref(0)
  const seekRevision = ref(0)
  // Immutable sample snapshots are replaced as blocks, without proxying every
  // sample on each animation frame.
  const samples = shallowRef<PlaybackSamples | null>(null)
  const history = shallowRef<PlaybackSamples[]>([])
  const breakSamples = computed(() => history.value.flatMap(chunk => chunk.break_samples ?? []))
  const channelBaseline = shallowRef<number[]>()
  const rate = computed(() => metadata.value?.descriptor.sample_rate_hz || 1)
  const total = computed(() => metadata.value?.sample_count || 0)
  const blockSize = computed(() => playbackReadBlockSize(options.seconds(), rate.value))
  const windowStart = computed(() => Math.floor(Math.min(position.value, Math.max(0, total.value - 1)) / blockSize.value) * blockSize.value)

  const cached = new Map<string, PlaybackSamples>()
  let controller: AbortController | undefined
  let prefetch: {
    key: string
    controller: AbortController
    result: Promise<PlaybackSamples | undefined>
  } | undefined
  let active = true
  let sequence = 0
  let animation = 0
  let previous = 0
  let pendingAdvance = 0
  const generation = getSessionGeneration()
  let openingStarted: number | undefined
  let initialWindowReady = false
  let seekReport: ReturnType<typeof setTimeout> | undefined
  let pendingFrame: {
    operation: 'playback_first_frame' | 'playback_seek_frame'
    started: number
    revision: number
    position: number
  } | undefined

  function recordDuration(operation: PlaybackOperation, started: number) {
    if (document.hidden) return
    const elapsed = Math.max(0, Math.round(performance.now() - started))
    const submit = () => recordPerformance({ operation, elapsed_ms: elapsed }, generation)
    // Report the last completed seek in a drag. Capture its duration at the draw,
    // before the debounce, so logging does not change the measurement.
    if (operation === 'playback_seek_frame') seekReport = setTimeout(submit, 200)
    else submit()
  }

  function clearFrameTiming() {
    clearTimeout(seekReport)
    pendingFrame = undefined
  }

  function discardTimings() {
    clearFrameTiming()
    openingStarted = undefined
  }

  function discardHiddenTimings() {
    if (document.hidden) discardTimings()
  }

  function observeWaveformDrawn(drawnPosition: number, revision?: number) {
    const pending = pendingFrame
    if (!active || !pending || loading.value || revision !== pending.revision || drawnPosition < 1) return
    if (pending.operation === 'playback_first_frame' && drawnPosition <= pending.position) return
    pendingFrame = undefined
    recordDuration(pending.operation, pending.started)
  }

  function save(key: string, data: PlaybackSamples) {
    cached.delete(key); cached.set(key, data)
    while (cached.size > 3) cached.delete(cached.keys().next().value!)
  }
  async function loadWindow() {
    if (!metadata.value || !active) return
    const start = windowStart.value
    const count = blockSize.value
    const identity = ++sequence
    controller?.abort()
    // Promote an in-flight read at the block boundary. Cancel it only when
    // the user seeks or changes the time window to a different block.
    const nextRead = prefetch?.key === `${start}:${count}` ? prefetch : undefined
    if (!nextRead) {
      prefetch?.controller.abort()
      prefetch = undefined
    }
    controller = new AbortController()
    const { signal } = controller
    error.value = ''
    loading.value = true
    try {
      const starts = start > 0 ? [start - count, start] : [start]
      const windows = await Promise.all(starts.map(async first => {
        const key = `${first}:${count}`
        const cachedWindow = cached.get(key) ?? (key === nextRead?.key ? await nextRead.result : undefined)
        if (signal.aborted) throw signal.reason
        return cachedWindow ?? playbackApi.samples(options.patientId(), options.recordId(), first, count, signal)
      }))
      if (!active || identity !== sequence) return
      if (metadata.value.preview_filters_active === false && !channelBaseline.value) {
        // Use the same opening segment across seeks and display window changes.
        const baselineCount = Math.min(10 * rate.value, total.value)
        const opening = windows.find(window => window.first_sample_index === 0 && window.sample_count >= baselineCount)
          ?? await playbackApi.samples(options.patientId(), options.recordId(), 0, baselineCount, signal)
        if (!active || identity !== sequence) return
        channelBaseline.value = channelMedians(opening, baselineCount)
      }
      for (const data of windows) save(`${data.first_sample_index}:${count}`, data)
      history.value = windows
      samples.value = windows[windows.length - 1]!
      if (!initialWindowReady && samples.value.sample_count > 0) {
        initialWindowReady = true
        if (openingStarted !== undefined) recordDuration('playback_window', openingStarted)
        openingStarted = undefined
      }
      prefetch = undefined
      const next = start + count
      const nextKey = `${next}:${count}`
      if (next < total.value && !cached.has(nextKey)) {
        const prefetchController = new AbortController()
        const result = playbackApi.samples(options.patientId(), options.recordId(), next, count, prefetchController.signal)
          .then(data => {
            if (active && !prefetchController.signal.aborted) save(nextKey, data)
            return data
          }, () => undefined) // A failed prefetch retries when its window is needed.
        prefetch = { key: nextKey, controller: prefetchController, result }
      }
    } catch (cause) {
      if (!active || identity !== sequence) return
      discardTimings()
      playing.value = false
      error.value = showRequestFailure(cause, cause instanceof Error ? cause.message : '回放数据读取失败，请重新打开回放。')
      samples.value = null
    } finally { if (active && identity === sequence) loading.value = false }
  }
  async function initialize() {
    controller?.abort(); controller = new AbortController()
    loading.value = true; error.value = ''
    try {
      const result = await playbackApi.metadata(options.patientId(), options.recordId(), controller.signal)
      if (!active) return
      metadata.value = result
      options.onMetadata(result)
      await loadWindow()
    } catch (cause) {
      if (!active) return
      discardTimings()
      error.value = showRequestFailure(cause, cause instanceof Error ? cause.message : '检查暂时无法回放，请重新打开回放。')
      loading.value = false
    }
  }
  function seek(value: number) {
    pause()
    const previous = position.value
    position.value = Math.min(total.value, Math.max(0, Math.round(value * rate.value)))
    seekRevision.value++
    if (position.value >= 1 && position.value !== previous && !document.hidden) {
      pendingFrame = {
        operation: 'playback_seek_frame', started: performance.now(),
        revision: seekRevision.value, position: position.value,
      }
    }
  }
  function toggle() {
    if (playing.value) { pause(); return }
    clearTimeout(seekReport)
    if (position.value >= total.value) { position.value = 0; seekRevision.value++ }
    previous = performance.now()
    if (!document.hidden) {
      pendingFrame = {
        operation: 'playback_first_frame', started: previous,
        revision: seekRevision.value, position: position.value,
      }
    }
    playing.value = true
  }
  function tick(now: number) {
    if (!active) return
    options.beforeAdvance(now)
    if (now > previous) {
      const delta = now - previous
      previous = now
      if (playing.value && !loading.value && samples.value && !error.value) {
        const end = samples.value.first_sample_index + samples.value.sample_count
        const target = position.value + pendingAdvance + delta / 1000 * options.playbackRate() * rate.value
        position.value = Math.min(total.value, end, target)
        // Retain elapsed progress across window boundaries, but never advance
        // through unread samples. Loading time itself does not add progress.
        pendingAdvance = target - position.value
        if (position.value >= total.value) pause()
      }
    }
    animation = requestAnimationFrame(tick)
  }

  function clearPendingAdvance() { pendingAdvance = 0 }
  function pause() {
    playing.value = false
    clearFrameTiming()
    clearPendingAdvance()
  }

  function start() {
    if (!document.hidden) openingStarted = performance.now()
    document.addEventListener('visibilitychange', discardHiddenTimings)
    // Register after the view's FFT and marker observers so seeks keep their request order.
    watch([windowStart, () => Math.max(1, options.seconds())], () => {
      if (metadata.value) void loadWindow()
    })
    void initialize()
    previous = performance.now()
    animation = requestAnimationFrame(tick)
  }

  function retry() {
    if (!initialWindowReady && !document.hidden) openingStarted = performance.now()
    return metadata.value ? loadWindow() : initialize()
  }

  function dispose() {
    active = false
    discardTimings()
    document.removeEventListener('visibilitychange', discardHiddenTimings)
    sequence++
    controller?.abort()
    prefetch?.controller.abort()
    cancelAnimationFrame(animation)
    cached.clear()
  }

  return {
    metadata, samples, history, breakSamples, channelBaseline, loading, error, playing, position,
    rate, total, seekRevision, start, dispose, retry, pause, seek, toggle, clearPendingAdvance, observeWaveformDrawn,
  }
}
