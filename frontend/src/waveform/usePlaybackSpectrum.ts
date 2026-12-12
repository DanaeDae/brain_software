import { computed, onUnmounted, ref, shallowRef, watch, type Ref } from 'vue'
import { playbackApi } from '../api/playback'
import type { SpectrumFrame, SpectrumSource } from './spectrum'

export function usePlaybackSpectrum(options: {
  patientId: () => string
  recordId: () => number
  enabled: Readonly<Ref<boolean>>
  playing: Readonly<Ref<boolean>>
  position: Readonly<Ref<number>>
  rate: Readonly<Ref<number>>
  seekRevision: Readonly<Ref<number>>
}) {
  const source = ref<SpectrumSource>('filtered')
  const spectrum = shallowRef<SpectrumFrame>()
  const unavailable = ref(false)
  const endSample = computed(() => {
    const step = options.playing.value ? Math.max(1, Math.round(options.rate.value / 5)) : 1
    return Math.floor(options.position.value / step) * step
  })
  let pending: AbortController | undefined
  let lastEnd: number | undefined

  async function loadLatest() {
    const end = endSample.value
    if (!options.enabled.value || pending || (lastEnd !== undefined && end <= lastEnd)) return
    const controller = new AbortController()
    pending = controller
    lastEnd = end
    try {
      const result = await playbackApi.spectrum(
        options.patientId(), options.recordId(), end, source.value, controller.signal,
      )
      if (!controller.signal.aborted) {
        spectrum.value = result
        unavailable.value = false
      }
    } catch {
      if (!controller.signal.aborted) {
        spectrum.value = undefined
        unavailable.value = true
      }
    } finally {
      if (pending === controller) {
        pending = undefined
        void loadLatest()
      }
    }
  }

  function cancelPending() {
    pending?.abort()
    pending = undefined
  }

  watch([options.enabled, options.patientId, options.recordId, source, options.seekRevision], () => {
    cancelPending()
    lastEnd = undefined
    spectrum.value = undefined
    unavailable.value = false
    void loadLatest()
  })
  watch(options.playing, playing => {
    // On pause, use the exact cursor instead of publishing an in-flight playback step.
    if (!playing && pending && lastEnd !== endSample.value) cancelPending()
    void loadLatest()
  })
  watch(endSample, () => void loadLatest())
  onUnmounted(cancelPending)

  return { source, spectrum, unavailable }
}
