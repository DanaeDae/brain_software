import { onBeforeUnmount, onMounted, watch } from 'vue'
import { getSessionGeneration } from '../api/client'
import { recordPerformance } from '../api/performance'

const SUMMARY_INTERVAL_MS = 60_000

export function useLivePreviewPerformance(isRecording: () => boolean) {
  const generation = getSessionGeneration()
  let timer: ReturnType<typeof setInterval> | undefined
  let started: number | undefined
  let previousFrame: number | undefined
  let previousPosition: number | undefined
  let waitingSince: number | undefined
  let waitMs = 0
  let maxGap = 0
  let frames = 0

  function observeBuffer(running: boolean, now: number) {
    if (!isRecording() || document.hidden) return
    started ??= now
    if (!running) waitingSince ??= now
    else if (waitingSince !== undefined) {
      waitMs += Math.max(0, now - waitingSince)
      waitingSince = undefined
    }
  }

  function observeWaveformDrawn(position: number) {
    if (!isRecording() || document.hidden || position === previousPosition) return
    const now = performance.now()
    started ??= now
    if (previousFrame !== undefined) maxGap = Math.max(maxGap, now - previousFrame)
    previousPosition = position
    previousFrame = now
    frames++
  }

  function flush(continueWindow: boolean) {
    if (started === undefined) return
    const now = performance.now()
    const windowMs = Math.max(0, Math.round(now - started))
    const elapsedWait = waitMs + (waitingSince === undefined ? 0 : Math.max(0, now - waitingSince))
    if (windowMs > 0) recordPerformance({
      operation: 'live_preview', window_ms: windowMs, frames,
      max_frame_gap_ms: Math.round(maxGap), buffer_wait_ms: Math.min(windowMs, Math.round(elapsedWait)),
    }, generation)
    started = continueWindow ? now : undefined
    waitingSince = continueWindow && waitingSince !== undefined ? now : undefined
    if (!continueWindow) {
      previousFrame = undefined
      previousPosition = undefined
    }
    waitMs = maxGap = frames = 0
  }

  function visibilityChanged() { if (document.hidden) flush(false) }
  watch(isRecording, recording => { if (!recording) flush(false) })
  onMounted(() => {
    document.addEventListener('visibilitychange', visibilityChanged)
    timer = setInterval(() => flush(isRecording() && !document.hidden), SUMMARY_INTERVAL_MS)
  })
  onBeforeUnmount(() => {
    clearInterval(timer)
    document.removeEventListener('visibilitychange', visibilityChanged)
    flush(false)
  })
  return { observeBuffer, observeWaveformDrawn }
}
