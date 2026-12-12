import type { PlaybackSamples } from '../api/playback'
import { playbackScale, playbackPlotBounds, PLAYBACK_LABEL_WIDTH, type PlaybackDisplay } from './playback'
import { measurePeriods, type PeriodicMeasurement } from './periodicMeasurement'

export interface MeasurementPoint { x: number; y: number }
export interface MeasurementSelection {
  left: number; top: number; width: number; height: number
  startSample: number; endSample: number; channels: number[]
}
export interface MeasurementResult { channel: number; name: string; amplitude: number; durationMs: number; periodic?: PeriodicMeasurement }
interface PeriodicContext { position: number; breakSamples?: number[] }

export function selectMeasurement(display: PlaybackDisplay, rate: number, anchor: MeasurementPoint, cursor: MeasurementPoint): MeasurementSelection | null {
  const { width, top: scrollTop } = display.viewport
  const { plotWidth, pixelsPerSecond } = playbackScale(width, display.seconds)
  const bounds = playbackPlotBounds(display)
  const padding = bounds.top
  const { rowHeight, bottom } = bounds
  if (rate <= 0 || plotWidth <= 0 || rowHeight <= 0 || anchor.x < PLAYBACK_LABEL_WIDTH || anchor.x > PLAYBACK_LABEL_WIDTH + plotWidth || anchor.y < padding || anchor.y >= bottom) return null
  const windowStart = display.position - display.seconds * rate
  const playedEnd = Math.floor(display.position)
  const dataLeft = PLAYBACK_LABEL_WIDTH + Math.max(0, -windowStart) / rate * pixelsPerSecond
  const dataRight = PLAYBACK_LABEL_WIDTH + (playedEnd - windowStart) / rate * pixelsPerSecond
  const left = Math.max(dataLeft, Math.min(anchor.x, cursor.x))
  const right = Math.min(dataRight, Math.max(anchor.x, cursor.x))
  const upper = Math.max(padding, Math.min(anchor.y, cursor.y))
  const lower = Math.min(bottom, Math.max(anchor.y, cursor.y))
  const startSample = Math.max(0, Math.round(windowStart + (left - PLAYBACK_LABEL_WIDTH) / pixelsPerSecond * rate))
  const endSample = Math.min(playedEnd, Math.round(windowStart + (right - PLAYBACK_LABEL_WIDTH) / pixelsPerSecond * rate))
  if (right <= left || lower <= upper || endSample - startSample < 2) return null
  const channels = display.visibleChannels.filter((_, row) => {
    const rowTop = padding + row * rowHeight - scrollTop
    return rowTop < lower && rowTop + rowHeight > upper
  })
  if (!channels.length) return null
  return { left, top: upper, width: right - left, height: lower - upper, startSample, endSample, channels }
}

export function measureSelection(selection: MeasurementSelection, chunks: PlaybackSamples[], names: string[], rate: number, channelOrder?: number[], context?: PeriodicContext): MeasurementResult | null {
  const { startSample, endSample } = selection
  if (rate <= 0 || endSample - startSample < 2) return null
  let contextStart = startSample - Math.ceil(rate / 2)
  let contextEnd = Math.min(endSample + Math.ceil(rate / 2), Math.floor(context?.position ?? endSample))
  if (context && endSample > contextEnd) return null
  for (const boundary of context?.breakSamples ?? []) {
    if (startSample < boundary && boundary < endSample) return null
    if (boundary <= startSample) contextStart = Math.max(contextStart, boundary)
    if (boundary >= endSample) contextEnd = Math.min(contextEnd, boundary)
  }
  let result: MeasurementResult | null = null
  for (const channel of [...selection.channels].sort((a, b) => a - b)) {
    const sourceChannel = channelOrder?.[channel] ?? channel
    const sampleAt = (index: number) => {
      const chunk = chunks.find(block => index >= block.first_sample_index && index < block.first_sample_index + block.sample_count)
      return chunk?.eeg[sourceChannel]?.[index - chunk.first_sample_index]
    }
    let minimum = Infinity; let maximum = -Infinity
    const selected = context ? [] as number[] : undefined
    for (let index = startSample; index < endSample; index++) {
      const value = sampleAt(index)
      if (value === undefined || !Number.isFinite(value)) return null
      minimum = Math.min(minimum, value); maximum = Math.max(maximum, value)
      selected?.push(value)
    }
    const peakToPeak = maximum - minimum
    let reading: Pick<MeasurementResult, 'amplitude' | 'periodic'> = { amplitude: peakToPeak }
    if (selected) {
      const before: number[] = []
      for (let index = startSample - 1; index >= contextStart; index--) {
        const value = sampleAt(index)
        if (value === undefined || !Number.isFinite(value)) break
        before.push(value)
      }
      const values = [...before.reverse(), ...selected]
      for (let index = endSample; index < contextEnd; index++) {
        const value = sampleAt(index)
        if (value === undefined || !Number.isFinite(value)) break
        values.push(value)
      }
      reading = measurePeriods(values, before.length, before.length + selected.length, rate, peakToPeak)
    }
    if (!result || reading.amplitude > result.amplitude) {
      result = { channel, name: names[channel] || `CH${channel + 1}`, durationMs: (endSample - startSample) / rate * 1000, ...reading }
    }
  }
  return result
}

export function formatMeasurement(result: MeasurementResult) {
  const value = `${Number(result.amplitude.toFixed(1))} µV`
  const duration = `时长：${Math.round(result.durationMs)} ms`
  const { periodic } = result
  if (!periodic) return { amplitude: `最大幅值(${result.name})：${value}`, duration }

  const label = periodic.cycles >= 2 ? '峰峰值均值' : periodic.cycles === 1 ? '峰峰值' : '框选峰峰值'
  const details = periodic.frequencyHz === undefined ? '周期未确认' : `实测频率：${Number(periodic.frequencyHz.toFixed(2))} Hz`
  return {
    amplitude: `${label}(${result.name})：${value}`,
    duration,
    details: periodic.cycles ? `${details} · 完整周期：${periodic.cycles}` : details,
  }
}
