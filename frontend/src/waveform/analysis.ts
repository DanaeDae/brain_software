import type { PlaybackDisplay } from './playback'
import type { SpectrumFrame } from './spectrum'

/** The actual integration boundaries in OpenBCI DataProcessing.pde. */
export const powerBands = [
  { label: 'Delta', min: 1, max: 4, color: 'channel-07' },
  { label: 'Theta', min: 4, max: 8, color: 'channel-05' },
  { label: 'Alpha', min: 8, max: 13, color: 'channel-04' },
  { label: 'Beta', min: 13, max: 30, color: 'channel-03' },
  { label: 'Gamma', min: 30, max: 55, color: 'channel-02' },
] as const

export function bandPowers(frame: SpectrumFrame, rate: number, channels: readonly number[]) {
  const bins = channels.flatMap(channel => frame.amplitudes?.[channel] ? [frame.amplitudes[channel]!] : [])
  if (!bins.length || rate <= 0) return undefined
  const hzPerBin = rate / frame.window_size
  return powerBands.map(({ min, max }) => {
    let power = 0
    for (const channel of bins) {
      for (let index = Math.ceil(min / hzPerBin); index < channel.length && index * hzPerBin < max; index++) {
        const edge = index === 0 || index * 2 === frame.window_size
        power += channel[index]! ** 2 / hzPerBin / (edge ? 1 : 4)
      }
    }
    return power / bins.length
  })
}

export function averageSpectrum(frame: SpectrumFrame, channels: readonly number[]) {
  const bins = channels.flatMap(channel => frame.amplitudes?.[channel] ? [frame.amplitudes[channel]!] : [])
  if (!bins.length) return undefined
  const mean = new Float32Array(frame.window_size / 2 + 1)
  for (const channel of bins) for (let i = 0; i < mean.length; i++) mean[i] = mean[i]! + (channel[i] ?? 0) / bins.length
  return mean
}

/** OpenBCI-style latest-second deviation and polarity against the
 * strongest channel. Remove DC offsets before comparing directions. */
export function headActivity(display: PlaybackDisplay, rate: number, order: readonly number[]) {
  const end = Math.floor(display.position)
  const start = end - rate
  if (rate <= 0 || start < 0 || !order.length || display.breakSamples?.some(gap => start < gap && gap < end)) return
  const chunks = display.chunks ?? [display]
  const values = new Float64Array(rate * order.length)
  let cursor = start
  for (const chunk of chunks) {
    const from = Math.max(cursor, chunk.first_sample_index)
    const to = Math.min(end, chunk.first_sample_index + chunk.sample_count)
    if (to <= from) continue
    if (from !== cursor) return
    for (let row = 0; row < order.length; row++) {
      const channel = chunk.eeg[order[row]!]
      if (!channel || channel.length < to - chunk.first_sample_index) return
      for (let i = from; i < to; i++) values[row * rate + i - start] = channel[i - chunk.first_sample_index]!
    }
    cursor = to
    if (cursor === end) break
  }
  if (cursor !== end) return
  const deviations = order.map((_, row) => {
    let mean = 0, squares = 0
    for (let index = row * rate; index < (row + 1) * rate; index++) mean += values[index]! / rate
    for (let index = row * rate; index < (row + 1) * rate; index++) {
      const centered = values[index]! - mean
      values[index] = centered
      squares += centered ** 2
    }
    return Math.sqrt(squares / rate)
  })
  const reference = deviations.indexOf(Math.max(...deviations))
  return deviations.map((value, row) => {
    let dot = 0
    for (let i = 0; i < rate; i++) dot += values[reference * rate + i]! * values[row * rate + i]!
    return { value, polarity: dot < 0 ? -1 : 1 }
  })
}
