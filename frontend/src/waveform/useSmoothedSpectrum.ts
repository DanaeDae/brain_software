import { shallowRef, watch } from 'vue'
import { smoothAmplitudeSpectrum, type SpectrumFrame, type SpectrumSource } from './spectrum'

export function useSmoothedSpectrum(options: {
  spectrum: () => SpectrumFrame | undefined
  revision: () => number | undefined
  source: () => SpectrumSource
  smoothing: () => number
  rate: () => number
}) {
  const smoothed = shallowRef<SpectrumFrame>()
  watch([options.spectrum, options.revision, options.source, options.smoothing, options.rate],
    ([frame, revision, source, alpha, rate], previous) => {
      const last = smoothed.value
      const elapsed = last && frame ? (frame.end_sample - last.end_sample) / rate : 0
      if (frame?.amplitudes && last?.amplitudes && elapsed > 0 && previous &&
        previous[1] === revision && previous[2] === source && previous[3] === alpha &&
        previous[4] === rate && last.window_size === frame.window_size &&
        last.continuity_start === frame.continuity_start) {
        smoothed.value = { ...frame, amplitudes: smoothAmplitudeSpectrum(frame.amplitudes, last.amplitudes, alpha, elapsed) }
      } else smoothed.value = frame
    }, { immediate: true })
  return smoothed
}
