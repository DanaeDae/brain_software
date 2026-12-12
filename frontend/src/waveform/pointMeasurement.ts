import { scaleDisplayAmplitude } from './gain'
import type { MeasurementPoint } from './measurement'
import { playbackPlotBounds, waveformYAxis, type PlaybackDisplay } from './playback'

export interface WaveformSamplePoint { channel: number; sampleIndex: number }
interface WaveformPoint extends WaveformSamplePoint, MeasurementPoint {
  amplitude: number
  time: number
}

function projection(display: PlaybackDisplay, rate: number, channel: number) {
  const row = display.visibleChannels.indexOf(channel)
  const bounds = playbackPlotBounds(display)
  if (row < 0 || rate <= 0 || bounds.right <= bounds.left) return
  const rowTop = bounds.top + row * bounds.rowHeight - display.viewport.top
  const clipTop = Math.max(rowTop, bounds.top)
  const clipBottom = Math.min(rowTop + bounds.rowHeight, bounds.bottom)
  const source = display.channelOrder?.[channel] ?? channel
  const reference = display.channelBaseline?.[source] ?? 0
  const axis = waveformYAxis(display, channel, bounds.rowHeight)
  const start = display.position - display.seconds * rate
  const end = Math.floor(display.position)
  const pixelsPerSample = (bounds.right - bounds.left) / (display.seconds * rate)

  function point(sampleIndex: number, value: number | undefined): WaveformPoint | null {
    if (value === undefined || !Number.isFinite(value) || sampleIndex < start || sampleIndex >= end) return null
    const amplitude = scaleDisplayAmplitude(value - reference, display.gain)
    const y = rowTop + axis.zero - amplitude * axis.pixelsPerUv
    if (y < clipTop || y >= clipBottom) return null
    return { channel, sampleIndex, amplitude, y,
      x: bounds.left + (sampleIndex - start) * pixelsPerSample,
      time: (sampleIndex - display.position) / rate }
  }
  return { bounds, start, end, source, pixelsPerSample, point }
}

export function projectWaveformPoint(display: PlaybackDisplay, rate: number, { channel, sampleIndex }: WaveformSamplePoint) {
  const geometry = projection(display, rate, channel)
  if (!geometry || sampleIndex < geometry.start || sampleIndex >= geometry.end || display.breakSamples?.includes(sampleIndex)) return null
  const chunk = (display.chunks ?? [display]).find(block => sampleIndex >= block.first_sample_index &&
    sampleIndex < block.first_sample_index + block.sample_count)
  return chunk ? geometry.point(sampleIndex, chunk.eeg[geometry.source]?.[sampleIndex - chunk.first_sample_index]) : null
}

export function hitWaveformPoint(display: PlaybackDisplay, rate: number, cursor: MeasurementPoint): WaveformPoint | null {
  const bounds = playbackPlotBounds(display)
  if (cursor.x < bounds.left || cursor.x > bounds.right || cursor.y < bounds.top || cursor.y >= bounds.bottom) return null
  const row = Math.floor((cursor.y - bounds.top + display.viewport.top) / bounds.rowHeight)
  const channel = display.visibleChannels[row]
  if (channel === undefined) return null
  const geometry = projection(display, rate, channel)
  if (!geometry) return null
  const { start, end, source, pixelsPerSample } = geometry
  const tolerance = 5
  const target = start + (cursor.x - bounds.left) / pixelsPerSample
  const first = Math.max(0, Math.ceil(start), Math.floor(target - (tolerance + 1) / pixelsPerSample) - 1)
  const last = Math.min(end, Math.floor(target + (tolerance + 1) / pixelsPerSample) + 1)
  let previous: WaveformPoint | null = null
  let closest: WaveformPoint | null = null
  let bestDistance = tolerance

  function consider(point: WaveformPoint, distance: number) {
    if (distance >= bestDistance) return
    bestDistance = distance
    closest = point
  }

  let next = first
  for (const chunk of display.chunks ?? [display]) {
    const values = chunk.eeg[source]
    if (!values) continue
    const from = Math.max(next, chunk.first_sample_index)
    const until = Math.min(last, chunk.first_sample_index + Math.min(chunk.sample_count, values.length))
    for (let index = from; index < until; index++) {
      const point = display.breakSamples?.includes(index) ? null : geometry.point(index, values[index - chunk.first_sample_index])
      if (point) {
        // At high zoom, a sample can occupy more than one canvas column.
        const left = Math.floor(point.x)
        const right = Math.max(left, Math.ceil(point.x + pixelsPerSample) - 1)
        const dx = Math.max(left - cursor.x, cursor.x - right, 0)
        consider(point, Math.hypot(dx, cursor.y - point.y))
        // A steep edge is clickable along its visible stroke and snaps to a sample.
        if (previous && previous.sampleIndex + 1 === index &&
          cursor.y >= Math.min(previous.y, point.y) && cursor.y <= Math.max(previous.y, point.y)) {
          const nearer = Math.abs(cursor.y - previous.y) < Math.abs(cursor.y - point.y) ? previous : point
          consider(nearer, Math.abs(cursor.x - left))
        }
      }
      previous = point
    }
    next = Math.max(next, until)
  }
  return closest
}
