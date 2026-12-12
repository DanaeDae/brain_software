import { scaleDisplayAmplitude } from './gain'
import type { PlaybackDisplay } from './playback'

export const fixedVertScales = [50, 100, 200, 400, 1000, 10000] as const
export const defaultVertScale = 200
export type VertScale = typeof fixedVertScales[number] | 'auto'
export interface VerticalBounds { min: number; max: number }

export function autoVerticalBounds(display: PlaybackDisplay, rate: number) {
  const end = Math.floor(display.position)
  const start = Math.max(0, Math.floor(display.position - display.seconds * rate))
  const bounds: Record<number, VerticalBounds> = {}
  for (const channel of display.visibleChannels) {
    const source = display.channelOrder?.[channel] ?? channel
    const reference = display.channelBaseline?.[source] ?? 0
    let min = Infinity, max = -Infinity
    for (const block of display.chunks ?? [display]) {
      const values = block.eeg[source]
      if (!values) continue
      const from = Math.max(0, start - block.first_sample_index)
      const to = Math.min(values.length, block.sample_count, end - block.first_sample_index)
      for (let index = from; index < to; index++) {
        const value = values[index]!
        if (Number.isFinite(value)) { min = Math.min(min, value); max = Math.max(max, value) }
      }
    }
    if (!Number.isFinite(min)) continue
    min = Math.floor(scaleDisplayAmplitude(min - reference, display.gain))
    max = Math.ceil(scaleDisplayAmplitude(max - reference, display.gain))
    bounds[channel] = min === max ? { min: min - 1, max: max + 1 } : { min, max }
  }
  return bounds
}
