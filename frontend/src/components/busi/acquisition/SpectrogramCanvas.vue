<script setup lang="ts">
import { onMounted, onUnmounted, useTemplateRef, watch } from 'vue'
import { averageSpectrum } from '../../../waveform/analysis'
import type { SpectrumFrame } from '../../../waveform/spectrum'

const props = defineProps<{
  spectrum?: SpectrumFrame
  rate: number
  upper: number[]
  lower: number[]
  historyKey: string
  seconds: number
  maxFrequency: number
  logarithmic: boolean
}>()
type Column = { end: number; nfft: number; upper?: Float32Array; lower?: Float32Array }
const canvas = useTemplateRef('canvas')
const history: Column[] = []
const frequencyPixels = 100
const maxColumns = 900
const raster = document.createElement('canvas')
raster.width = maxColumns
raster.height = 2 * frequencyPixels
const rasterContext = raster.getContext('2d')!
const historyPixels = rasterContext.createImageData(raster.width, raster.height)
const historyWords = new Uint32Array(historyPixels.data.buffer)
let colorKey = ''
let coloredColumns = new WeakMap<Column, Uint32Array>()
const palette = Array.from({ length: 177 }, (_, hue) => {
  const sector = hue * 6 / 256
  const middle = Math.round(204 * (1 - Math.abs(sector % 2 - 1)))
  return [[204, middle, 0], [middle, 204, 0], [0, 204, middle], [0, middle, 204], [middle, 0, 204]][Math.floor(sector)]!
})

function colorAmplitude(amplitude: number) {
  const intensity = Math.max(0, Math.min(160, 160 - amplitude * 20))
  return palette[Math.round(props.logarithmic ? Math.log10(Math.max(1, intensity)) * 80 : intensity)]!
}

function append() {
  const frame = props.spectrum
  if (!frame || props.rate <= 0) return
  const old = history.at(-1)
  if (old && frame.end_sample < old.end) history.length = 0
  const end = frame.end_sample
  const samplesPerColumn = props.seconds * props.rate / maxColumns
  if (old && Math.floor(old.end / samplesPerColumn) === Math.floor(end / samplesPerColumn)) history.pop()
  history.push({
    end, nfft: frame.window_size, upper: averageSpectrum(frame, props.upper), lower: averageSpectrum(frame, props.lower),
  })
  const cutoff = end - props.seconds * props.rate
  while (history.length > maxColumns || (history[0]?.end ?? end) < cutoff) history.shift()
}

function columnColors(column: Column, maxHz: number) {
  const cached = coloredColumns.get(column)
  if (cached) return cached
  const data = new Uint8ClampedArray(raster.height * 4)
  for (let i = 0; i < raster.height; i++) {
    const isUpper = i < frequencyPixels
    const row = isUpper ? frequencyPixels - 1 - i : i - frequencyPixels
    const binsPerRow = maxHz * column.nfft / (props.rate * frequencyPixels)
    const bins = isUpper ? column.upper : column.lower
    const start = Math.ceil(row * binsPerRow)
    const end = Math.min((bins?.length ?? 0) - 1, Math.floor((row + 1) * binsPerRow))
    // When several bins fit in one raster row, keep a narrow peak visible.
    let amplitude = bins?.[start <= end ? start : Math.round((row + 0.5) * binsPerRow)]
    for (let bin = start; bins && bin <= end; bin++) amplitude = Math.max(amplitude ?? 0, bins[bin]!)
    const [r, g, b] = amplitude === undefined ? [0, 0, 0] : colorAmplitude(amplitude)
    data[i * 4] = r!; data[i * 4 + 1] = g!; data[i * 4 + 2] = b!; data[i * 4 + 3] = 255
  }
  const colors = new Uint32Array(data.buffer)
  coloredColumns.set(column, colors)
  return colors
}

function draw() {
  const element = canvas.value
  if (!element || !element.clientWidth || !element.clientHeight) return
  const w = element.clientWidth, h = element.clientHeight
  const dpr = devicePixelRatio || 1
  const bitmapWidth = Math.ceil(w * dpr), bitmapHeight = Math.ceil(h * dpr)
  if (element.width !== bitmapWidth) element.width = bitmapWidth
  if (element.height !== bitmapHeight) element.height = bitmapHeight
  const ctx = element.getContext('2d')!
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  const x = 40, top = 16, width = w - 56, height = h - 72
  if (width <= 0 || height <= 0) return
  const maxHz = Math.min(props.maxFrequency, props.rate > 0 ? props.rate / 2 : props.maxFrequency)
  ctx.clearRect(0, 0, w, h)
  ctx.fillStyle = '#151923'
  ctx.fillRect(x, top, width, height)
  const latest = history.at(-1)?.end ?? 0
  const span = props.rate * props.seconds
  const key = `${maxHz}:${props.rate}:${props.logarithmic}`
  if (key !== colorKey) {
    colorKey = key
    coloredColumns = new WeakMap()
  }
  historyWords.fill(0)
  // Keep even the newest single column visible after shrinking the raster.
  const slice = Math.ceil(raster.width * Math.max(1 / width, 0.2 / props.seconds))
  if (span > 0) for (const column of history) {
    const right = Math.round(raster.width * (1 - (latest - column.end) / span))
    if (right <= 0) continue
    const colors = columnColors(column, maxHz)
    for (let pixel = Math.max(0, right - slice); pixel < Math.min(right, raster.width); pixel++) {
      for (let row = 0; row < raster.height; row++) historyWords[row * raster.width + pixel] = colors[row]!
    }
  }
  rasterContext.putImageData(historyPixels, 0, 0)
  ctx.imageSmoothingEnabled = false
  ctx.drawImage(raster, x, top, width, height)
  ctx.strokeStyle = '#fff'
  ctx.beginPath(); ctx.moveTo(x, top + height / 2); ctx.lineTo(x + width, top + height / 2); ctx.stroke()
  ctx.font = '11px sans-serif'
  ctx.fillStyle = getComputedStyle(element).getPropertyValue('--eeg-color-secondary').trim()
  ctx.textAlign = 'right'
  ctx.fillText(`${maxHz} Hz`, x - 5, top + 8)
  ctx.fillText('0 Hz', x - 5, top + height / 2 + 4)
  ctx.fillText(`${maxHz} Hz`, x - 5, top + height)
  ctx.textAlign = 'center'
  ctx.fillText(`−${props.seconds} s`, x + 7, top + height + 14)
  ctx.fillText('0 s', x + width, top + height + 14)
  ctx.fillText('时间 (s)', x + width / 2, top + height + 29)
  const legendWidth = Math.min(80, width / 2)
  const legendX = x + (width - legendWidth) / 2
  const legendY = top + height + 39
  ctx.textAlign = 'right'
  ctx.fillText('0 µV', legendX - 5, legendY + 8)
  ctx.textAlign = 'left'
  ctx.fillText('≥8 µV', legendX + legendWidth + 5, legendY + 8)
  for (let i = 0; i < legendWidth; i++) {
    ctx.fillStyle = `rgb(${colorAmplitude(i * 8 / Math.max(1, legendWidth - 1)).join(',')})`
    ctx.fillRect(legendX + i, legendY, 1, 8)
  }
}

let resize: ResizeObserver | undefined
watch([() => props.spectrum, () => props.historyKey, () => props.rate], ([, key, rate], previous) => {
  if (key !== previous[1] || rate !== previous[2]) history.length = 0
  append(); draw()
}, { flush: 'post' })
watch([() => props.seconds, () => props.maxFrequency, () => props.logarithmic], draw, { flush: 'post' })
onMounted(() => {
  append()
  resize = new ResizeObserver(draw)
  if (canvas.value) resize.observe(canvas.value)
})
onUnmounted(() => resize?.disconnect())
</script>

<template>
  <canvas ref="canvas" role="img" aria-label="双通道组时频图" class="eeg-analysis-canvas" />
</template>
