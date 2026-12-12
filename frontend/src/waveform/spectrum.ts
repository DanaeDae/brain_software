export type SpectrumSource = 'raw' | 'filtered'
export const analysisPlots = [
  { value: 'fft', label: 'FFT Plot' },
  { value: 'band-power', label: 'Band Power' },
  { value: 'head-plot', label: 'Head Plot' },
  { value: 'spectrogram', label: 'Spectrogram' },
] as const
export type AnalysisPlot = typeof analysisPlots[number]['value']
export const spectrumSmoothingOptions = [0, 0.5, 0.75, 0.9, 0.95, 0.98, 0.99, 0.999]
export function needsSpectrum(plot: AnalysisPlot | undefined) {
  return plot !== undefined && plot !== 'head-plot'
}
type SpectrumPosition = { end_sample: number; window_size: number }
type Amplitudes = number[][] | null
export type SpectrumFrame = SpectrumPosition & { amplitudes: Amplitudes; continuity_start?: number }
export type LiveSpectrum = SpectrumPosition & { raw: Amplitudes; filtered?: Amplitudes; unavailable?: boolean }

const SMOOTHING_REFERENCE_SECONDS = 0.04
const FLOOR_UV = 0.01

export function smoothAmplitudeSpectrum(
  current: number[][], previous: number[][], alpha: number, elapsedSeconds: number,
) {
  // Match OpenBCI's log-power interpolation over actual sample time.
  const weight = alpha ** (elapsedSeconds / SMOOTHING_REFERENCE_SECONDS)
  return current.map((bins, channel) => bins.map((value, bin) => {
    const last = previous[channel]?.[bin]
    return last === undefined ? value : Math.exp(
      (1 - weight) * Math.log(Math.max(FLOOR_UV, value)) +
      weight * Math.log(Math.max(FLOOR_UV, last)),
    )
  }))
}
