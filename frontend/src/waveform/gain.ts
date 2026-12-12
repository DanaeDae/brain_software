export const ACQUISITION_BOX_DEFAULT_GAIN = 12

export function displayGainScale(gain: number | null | undefined) {
  if (gain == null || !Number.isFinite(gain) || gain <= 0) return 1
  return gain / ACQUISITION_BOX_DEFAULT_GAIN
}

export function scaleDisplayAmplitude(value: number, gain: number | null | undefined) {
  return value * displayGainScale(gain)
}
