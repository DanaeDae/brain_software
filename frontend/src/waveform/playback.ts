import type { PlaybackSamples } from '../api/playback'
import { splitElectrodeLabel } from '../data/eegElectrodes'
import { scaleDisplayAmplitude } from './gain'
import { defaultVertScale, type VerticalBounds } from './verticalScale'
export { displayGainScale } from './gain'
export interface PlaybackViewport { width: number; height: number; left: number; top: number }
export interface PlaybackDisplay extends PlaybackSamples {
  visibleChannels: number[]; sensitivity: number; seconds: number; viewport: PlaybackViewport
  channelOrder?: number[]
  gain?: number | null
  /** Number of samples already played; samples at or after this position stay hidden. */
  position: number; chunks?: PlaybackSamples[]; verticalPixelsPerMm?: number
  breakSamples?: number[]
  channelBaseline?: readonly number[]
  verticalAxis?: number | Readonly<Record<number, VerticalBounds>>
  layout?: { rowHeight: number; padding: number; headerHeight?: number }
}
export const PX_PER_MM = 96 / 25.4
export const PLAYBACK_ROW_MM = 10
export const PLAYBACK_ROW_HEIGHT = PLAYBACK_ROW_MM * PX_PER_MM
export const PLAYBACK_LABEL_WIDTH = 176
export const PLAYBACK_FOOTER_HEIGHT = 48
// Leave room for the centered zero label at the final vertical grid line.
export const PLAYBACK_RIGHT_PADDING = 8
const playbackTimeZone = 'Asia/Shanghai'
const naturalClock = new Intl.DateTimeFormat('en-GB', {
  timeZone: playbackTimeZone, hourCycle: 'h23', hour: '2-digit', minute: '2-digit', second: '2-digit',
})
const naturalDay = new Intl.DateTimeFormat('sv-SE', {
  timeZone: playbackTimeZone, year: 'numeric', month: '2-digit', day: '2-digit',
})

function naturalTimeLabel(epochMs: number, showMilliseconds: boolean) {
  const time = naturalClock.format(epochMs)
  if (!showMilliseconds) return time
  const milliseconds = ((epochMs % 1000) + 1000) % 1000
  return `${time}.${String(milliseconds).padStart(3, '0')}`
}

export function channelMedians(samples: PlaybackSamples, count = samples.sample_count): number[] {
  const end = Math.min(count, samples.sample_count)
  return samples.eeg.map(channel => {
    const sorted = channel.slice(0, end).filter(Number.isFinite).sort((a, b) => a - b)
    const length = sorted.length
    return length ? (sorted[Math.floor((length - 1) / 2)]! + sorted[Math.floor(length / 2)]!) / 2 : 0
  })
}

/** Fill up to sixteen rows; keep labels readable in short viewports. */
export function playbackLayout(height: number, count: number, padding: number, minimumRowHeight: number, headerHeight = 0) {
  const rows = Math.max(1, count)
  const available = Math.max(0, height - PLAYBACK_FOOTER_HEIGHT - padding * 2 - headerHeight)
  const rowHeight = Math.max(minimumRowHeight, available / Math.min(16, rows))
  return { rowHeight, padding, headerHeight, height: rows * rowHeight + padding * 2 + PLAYBACK_FOOTER_HEIGHT + headerHeight }
}

export function playbackScale(width: number, seconds: number) {
  const plotWidth = Math.max(0, width - PLAYBACK_LABEL_WIDTH - PLAYBACK_RIGHT_PADDING)
  const pixelsPerSecond = plotWidth / seconds
  return { plotWidth, pixelsPerSecond }
}

// Keep reads bounded without making network requests at the zoomed display cadence.
export function playbackReadBlockSize(seconds: number, sampleRate: number) {
  return Math.ceil(Math.max(1, seconds) * sampleRate)
}

export function isOpenWaveformSelect(event: KeyboardEvent) {
  return event.target instanceof HTMLElement &&
    event.target.matches('.playback-layout [role="combobox"][aria-expanded="true"]')
}

/** Shared viewport coordinates for traces, measurements and event lines. */
export function playbackPlotBounds(display: PlaybackDisplay) {
  const padding = display.layout?.padding ?? 0
  const headerHeight = display.layout?.headerHeight ?? 0
  const rowHeight = display.layout?.rowHeight ?? PLAYBACK_ROW_MM * (display.verticalPixelsPerMm || PX_PER_MM)
  const top = padding + headerHeight
  return { left: PLAYBACK_LABEL_WIDTH, right: display.viewport.width - PLAYBACK_RIGHT_PADDING, top,
    bottom: Math.max(top, Math.min(display.viewport.height - PLAYBACK_FOOTER_HEIGHT - padding, top + display.visibleChannels.length * rowHeight - display.viewport.top)), rowHeight }
}

/** Shared voltage-to-height mapping for waveform traces and measurement pins. */
export function waveformYAxis(display: PlaybackDisplay, channel: number, rowHeight: number) {
  const axis = display.verticalAxis
  if (axis === undefined) {
    const pixelsPerUv = (display.verticalPixelsPerMm || PX_PER_MM) / display.sensitivity
    const max = rowHeight / 2 / pixelsPerUv
    return { min: -max, max, zero: rowHeight / 2, pixelsPerUv }
  }
  const { min, max } = typeof axis === 'number' ? { min: -axis, max: axis }
    : axis[channel] ?? { min: -defaultVertScale, max: defaultVertScale }
  const pixelsPerUv = rowHeight / (max - min)
  return { min, max, zero: max * pixelsPerUv, pixelsPerUv }
}

function voltageTick(value: number) {
  const rounded = Number(Math.abs(value).toFixed(1))
  return `${rounded === 0 ? '' : value < 0 ? '−' : '+'}${rounded} µV`
}

function drawChannelLabel(ctx: CanvasRenderingContext2D, label: string, x: number, y: number, width: number, subscriptFont: string) {
  if (width <= 0) return
  const [main, subscript] = splitElectrodeLabel(label)
  if (subscript) {
    const mainFont = ctx.font
    const mainWidth = ctx.measureText(main).width
    ctx.font = subscriptFont
    const subscriptWidth = ctx.measureText(subscript).width
    ctx.font = mainFont
    if (mainWidth + subscriptWidth <= width) {
      ctx.fillText(main, x, y)
      ctx.font = subscriptFont
      ctx.fillText(subscript, x + mainWidth, y + 3)
      ctx.font = mainFont
      return
    }
  }
  if (ctx.measureText(label).width > width) {
    const characters = Array.from(label)
    while (characters.length && ctx.measureText(`${characters.join('')}…`).width > width) characters.pop()
    label = `${characters.join('')}…`
  }
  ctx.fillText(label, x, y, width)
}

/** Fit the entire time window horizontally. The first sample's Unix timestamp enables natural-time labels. */
export function drawPlayback(canvas: HTMLCanvasElement, display: PlaybackDisplay, names: string[], rate: number, firstTimestamp?: number) {
  const { width, height, top } = display.viewport
  if (width <= 0 || height <= 0) return
  let drewWaveform = false
  canvas.style.width = `${width}px`; canvas.style.height = `${height}px`
  const ratio = devicePixelRatio || 1
  const bitmapWidth = Math.ceil(width * ratio); const bitmapHeight = Math.ceil(height * ratio)
  if (canvas.width !== bitmapWidth) canvas.width = bitmapWidth
  if (canvas.height !== bitmapHeight) canvas.height = bitmapHeight
  const ctx = canvas.getContext('2d')!
  // Set an absolute transform because steady frames now reuse the bitmap.
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0)
  const styles = getComputedStyle(canvas)
  const color = (name: string) => styles.getPropertyValue(`--eeg-color-${name}`).trim()
  const channelFont = styles.getPropertyValue('--eeg-font-message-family').trim()
  const channelNumberFont = `${styles.getPropertyValue('--eeg-font-body-size').trim()} ${channelFont}`
  const channelNameFont = `${styles.getPropertyValue('--eeg-font-size-24').trim()} ${channelFont}`
  const channelSubscriptFont = `${styles.getPropertyValue('--eeg-font-size-18').trim()} ${channelFont}`
  const nameColor = color('waveform-channel-label')
  const badgeCenter = 20
  const badgeRadius = 12
  const badgeBorder = 1.3
  const labelGap = 7
  const nameX = badgeCenter + badgeRadius + labelGap
  const amplitudeX = PLAYBACK_LABEL_WIDTH - 4
  const amplitudeGap = parseFloat(styles.getPropertyValue('--eeg-space-20'))
  const { plotWidth } = playbackScale(width, display.seconds)
  const verticalPixelsPerMm = display.verticalPixelsPerMm || PX_PER_MM
  const rowHeight = display.layout?.rowHeight ?? PLAYBACK_ROW_MM * verticalPixelsPerMm
  const bounds = playbackPlotBounds(display)
  const span = display.seconds * rate
  const gain = display.gain
  const windowStart = display.position - span
  const chunks = display.chunks || [display]
  const breaks = display.breakSamples || []
  const plotBottom = height - PLAYBACK_FOOTER_HEIGHT
  ctx.fillStyle = color('surface'); ctx.fillRect(0, 0, width, height)
  ctx.font = '14px sans-serif'
  ctx.strokeStyle = color('divider'); ctx.fillStyle = color('secondary')
  // Grid and labels share ticks. Reduce both together only when labels would
  // overlap, keeping the two endpoints and a label under every vertical line.
  const windowMs = Math.round(display.seconds * 1000)
  const tickMs = windowMs <= 100 ? 20 : windowMs < 1000 ? 100 : 1000
  const pauseBoundaries = firstTimestamp === undefined ? [] : chunks.flatMap(chunk =>
    (chunk.pauses ?? []).filter(pause => pause.sample_index > 0
      && pause.sample_index < chunk.first_sample_index + chunk.sample_count))
  function naturalTimestamp(delta: number) {
    const sample = Math.round(display.position + delta * rate / 1000)
    let paused = chunks[0]?.paused_seconds_before ?? 0
    for (const pause of pauseBoundaries) {
      if (pause.sample_index > sample) break
      paused += pause.duration_seconds
    }
    return Math.round((firstTimestamp! + display.position / rate + paused) * 1000 + delta)
  }
  const endMs = firstTimestamp === undefined ? undefined : naturalTimestamp(0)
  const natural = endMs !== undefined
  const endpointWidth = Math.max(0, (plotWidth - 4) / 2)
  const tickLabels = new Map<number, { text: string; width: number }>()
  let ticks: { x: number; label: string; left: number; right: number; align: CanvasTextAlign; maxWidth?: number }[] = []
  for (let step = tickMs; step <= windowMs; step += tickMs) {
    const offsets = Array.from({ length: Math.ceil(windowMs / step) }, (_, i) => i * step)
    offsets.push(windowMs)
    ticks = offsets.map(offset => {
      const delta = offset - windowMs
      let label = tickLabels.get(offset)
      if (!label) {
        const text = endMs === undefined ? String(delta / 1000) : naturalTimeLabel(naturalTimestamp(delta), tickMs < 1000)
        label = { text, width: ctx.measureText(text).width }
        tickLabels.set(offset, label)
      }
      const x = PLAYBACK_LABEL_WIDTH + offset / windowMs * plotWidth
      // Longer clock labels at the edges extend inward from their ticks.
      const align = !natural ? 'center' : offset === 0 ? 'left' : offset === windowMs ? 'right' : 'center'
      const maxWidth = align === 'center' ? undefined : endpointWidth
      const labelWidth = maxWidth === undefined ? label.width : Math.min(label.width, maxWidth)
      const left = align === 'left' ? x : align === 'right' ? x - labelWidth : x - labelWidth / 2
      return { x, label: label.text, align, maxWidth, left, right: left + labelWidth }
    })
    if (ticks.every((tick, i) => !i || tick.left - ticks[i - 1]!.right >= 4)) break
  }
  for (const { x } of ticks) {
    ctx.beginPath(); ctx.moveTo(x, bounds.top); ctx.lineTo(x, bounds.bottom); ctx.stroke()
  }
  display.visibleChannels.forEach((channel, row) => {
    const rowTop = bounds.top + row * rowHeight - top
    const visibleTop = bounds.top
    const visibleBottom = bounds.bottom
    if (rowTop + rowHeight <= visibleTop || rowTop >= visibleBottom) return
    const baseline = rowTop + rowHeight / 2
    const sourceChannel = display.channelOrder?.[channel] ?? channel
    const reference = display.channelBaseline?.[sourceChannel] ?? 0
    const yAxis = waveformYAxis(display, channel, rowHeight)
    const waveformBaseline = rowTop + yAxis.zero + scaleDisplayAmplitude(reference, gain) * yAxis.pixelsPerUv
    const channelColor = color(`channel-${String(channel + 1).padStart(2, '0')}`)
    // Clip the entire row, including labels, when scrolling a partial channel.
    ctx.save(); ctx.beginPath()
    ctx.rect(0, Math.max(visibleTop, rowTop), width, Math.max(0, Math.min(visibleBottom, rowTop + rowHeight) - Math.max(visibleTop, rowTop)))
    ctx.clip()
    const radius = Math.min(badgeRadius, (rowHeight - 2) / 2)
    ctx.fillStyle = channelColor
    ctx.beginPath(); ctx.arc(badgeCenter, baseline, radius - badgeBorder / 2, 0, Math.PI * 2)
    ctx.fill()
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.5)'; ctx.lineWidth = badgeBorder; ctx.stroke()
    ctx.font = channelNumberFont
    ctx.textBaseline = 'middle'
    ctx.textAlign = 'center'; ctx.fillStyle = color('inverse')
    ctx.fillText(String(channel + 1), badgeCenter, baseline)

    const upper = voltageTick(yAxis.max); const lower = voltageTick(yAxis.min)
    ctx.font = '12px sans-serif'
    ctx.textBaseline = 'alphabetic'
    ctx.textAlign = 'right'; ctx.fillStyle = color('secondary')
    const upperMetrics = ctx.measureText(upper)
    const lowerMetrics = ctx.measureText(lower)
    const upperY = rowTop + upperMetrics.actualBoundingBoxAscent + 1
    const lowerY = rowTop + rowHeight - lowerMetrics.actualBoundingBoxDescent - 1
    ctx.fillText(upper, amplitudeX, upperY)
    ctx.fillText(lower, amplitudeX, lowerY)

    ctx.font = channelNameFont
    ctx.textBaseline = 'middle'
    ctx.textAlign = 'left'; ctx.fillStyle = nameColor
    const nameWidth = amplitudeX - nameX - Math.max(upperMetrics.width, lowerMetrics.width) - amplitudeGap
    drawChannelLabel(ctx, names[channel] || `CH${channel + 1}`, nameX, baseline, nameWidth, channelSubscriptFont)

    ctx.strokeStyle = color('divider'); ctx.lineWidth = 1
    ctx.strokeRect(PLAYBACK_LABEL_WIDTH, rowTop, plotWidth, rowHeight)
    const clipTop = Math.max(visibleTop, rowTop)
    const clipBottom = Math.min(visibleBottom, rowTop + rowHeight)
    ctx.save(); ctx.beginPath(); ctx.rect(PLAYBACK_LABEL_WIDTH, clipTop, width - PLAYBACK_LABEL_WIDTH, Math.max(0, clipBottom - clipTop)); ctx.clip()
    ctx.strokeStyle = channelColor; ctx.lineWidth = 1
    ctx.beginPath()
    let connected = false
    let firstChunk = 0
    let firstBreak = 0
    // Keep the extrema in sample order so steep edges are drawn only once.
    for (let x = PLAYBACK_LABEL_WIDTH; x < width; x++) {
      const logical = x - PLAYBACK_LABEL_WIDTH
      const rawBegin = Math.floor(windowStart + logical / plotWidth * span)
      const begin = Math.max(0, rawBegin)
      const end = Math.min(Math.floor(display.position), Math.max(rawBegin + 1, Math.floor(windowStart + (logical + 1) / plotWidth * span)))
      if (begin >= end) { connected = false; continue }
      while (firstBreak < breaks.length && breaks[firstBreak]! < begin) firstBreak++
      if (firstBreak < breaks.length && breaks[firstBreak]! < end) { connected = false; continue }
      let low = Infinity; let high = -Infinity
      let lowAt = 0; let highAt = 0
      while (firstChunk < chunks.length && chunks[firstChunk]!.first_sample_index + chunks[firstChunk]!.sample_count <= begin) firstChunk++
      for (let index = firstChunk; index < chunks.length; index++) {
        const chunk = chunks[index]!
        if (chunk.first_sample_index >= end) break
        const values = chunk.eeg[sourceChannel] || []
        const from = Math.max(begin, chunk.first_sample_index)
        const until = Math.min(end, chunk.first_sample_index + Math.min(chunk.sample_count, values.length))
        for (let i = from; i < until; i++) {
          const value = scaleDisplayAmplitude(values[i - chunk.first_sample_index]!, gain)
          if (value < low) { low = value; lowAt = i }
          if (value > high) { high = value; highAt = i }
        }
      }
      if (low === Infinity) { connected = false; continue }
      const ascending = lowAt <= highAt
      const first = ascending ? low : high
      const last = ascending ? high : low
      const y = waveformBaseline - first * yAxis.pixelsPerUv
      if (!connected) ctx.moveTo(x, y)
      else { ctx.lineTo(x, y); drewWaveform = true }
      if (low !== high) {
        ctx.lineTo(x, waveformBaseline - last * yAxis.pixelsPerUv)
        drewWaveform = true
      }
      connected = true
    }
    ctx.stroke(); ctx.restore(); ctx.restore()
  })
  // Anchor both lines of axis text to the visible grid.
  const axisLineHeight = 20
  const tickBaseline = Math.min(plotBottom, bounds.bottom) + axisLineHeight
  ctx.fillStyle = color('surface'); ctx.fillRect(0, plotBottom, width, PLAYBACK_FOOTER_HEIGHT)
  if (plotWidth > 0) {
    const axisColor = '#C3DDFD'
    const tickRadius = 3
    ctx.save()
    ctx.fillStyle = axisColor
    ctx.fillRect(bounds.left, bounds.bottom - 1, plotWidth, 2)
    ctx.strokeStyle = axisColor
    ctx.lineWidth = 2
    ctx.fillStyle = color('inverse')
    ctx.beginPath()
    for (const { x } of ticks) {
      ctx.moveTo(x + tickRadius, bounds.bottom)
      ctx.arc(x, bounds.bottom, tickRadius, 0, Math.PI * 2)
    }
    ctx.fill(); ctx.stroke(); ctx.restore()
  }
  ctx.fillStyle = color('secondary')
  if (display.channelBaseline) {
    ctx.textAlign = 'left'
    ctx.fillText('幅值相对固定基线', 4, tickBaseline, PLAYBACK_LABEL_WIDTH - 20)
  }
  for (const { x, label, align, maxWidth } of ticks) {
    ctx.textAlign = align
    ctx.fillText(label, x, tickBaseline, maxWidth)
  }
  let axisTitle = '时间（s）'
  if (endMs !== undefined) {
    const startDay = naturalDay.format(naturalTimestamp(-windowMs))
    const endDay = naturalDay.format(endMs)
    axisTitle = startDay === endDay ? '自然时间（北京时间）' : `自然时间（北京时间 · ${startDay} → ${endDay}）`
  }
  ctx.textAlign = 'center'
  ctx.fillText(axisTitle, PLAYBACK_LABEL_WIDTH + plotWidth / 2, tickBaseline + axisLineHeight, natural ? plotWidth : undefined)
  return drewWaveform
}
