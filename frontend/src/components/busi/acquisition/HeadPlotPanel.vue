<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, shallowRef, useTemplateRef, watch } from 'vue'
import AppSelect from '../../common/AppSelect.vue'
import { electrodeMapPositions, electrodeMapSize } from './eegElectrodeMapLayout'
import { headActivity } from '../../../waveform/analysis'
import type { PlaybackDisplay } from '../../../waveform/playback'

type Activity = NonNullable<ReturnType<typeof headActivity>>
type Electrode = keyof typeof electrodeMapPositions
const props = defineProps<{
  display?: PlaybackDisplay
  channelNames: readonly string[]
  channelOrder: readonly number[]
  rate: number
  seekRevision?: number
  moving?: boolean
}>()
const canvas = useTemplateRef('canvas')
const intensity = ref(1)
const signed = ref(true)
const contours = ref(true)
const smoothing = ref(0.9)
const activity = shallowRef<Activity>()
const sample = computed(() => Math.floor(props.display?.position ?? 0))
const target = computed(() => props.moving ? Math.floor(sample.value / Math.max(1, props.rate / 5)) : sample.value)
const buffered = computed(() => !props.moving ? props.display?.chunks : undefined)
let lastSample: number | undefined
const points = computed(() => props.channelNames.flatMap((name, row) => {
  if (!Object.hasOwn(electrodeMapPositions, name)) return []
  const [x, y] = electrodeMapPositions[name as Electrode]
  return [{ name, row, x, y }]
}))
watch([target, () => props.seekRevision, () => props.channelOrder, () => props.rate, smoothing, buffered],
  ([, seek, order, rate, alpha], previous) => {
    const frame = props.display && headActivity(props.display, rate, order)
    const displaySample = sample.value
    const previousFrame = activity.value
    const weight = lastSample === undefined ? 0 : alpha ** ((displaySample - lastSample) / rate / 0.04)
    activity.value = frame && previousFrame && lastSample !== undefined && displaySample > lastSample && previous &&
      previous[1] === seek && previous[2] === order && previous[3] === rate && previous[4] === alpha
      ? frame.map((value, row) => ({
          ...value, value: value.value * (1 - weight) + (previousFrame[row]?.value ?? value.value) * weight,
        }))
      : frame
    lastSample = displaySample
  }, { immediate: true })

const centerX = electrodeMapSize.width / 2
const centerY = 257
const radius = electrodeMapSize.headDiameter / 2
const image = document.createElement('canvas')
image.width = image.height = 80
const imageCtx = image.getContext('2d')!
const pixels = imageCtx.createImageData(image.width, image.height)
const interp = computed(() => {
  return Array.from({ length: image.width * image.height }, (_, i) => {
    const x = (i % image.width + 0.5) / image.width * 2 - 1
    const y = (Math.floor(i / image.width) + 0.5) / image.height * 2 - 1
    if (x * x + y * y > 1) return undefined
    const weights = points.value.map(point => 1 / Math.max(0.001, ((point.x - centerX) / radius - x) ** 2 + ((point.y - centerY) / radius - y) ** 2))
    const total = weights.reduce((acc, w) => acc + w, 0)
    return weights.map(w => w / total)
  })
})
function draw() {
  const element = canvas.value
  if (!element || !element.clientWidth || !element.clientHeight) return
  const width = element.clientWidth
  const height = element.clientHeight
  const dpr = devicePixelRatio || 1
  const bitmapWidth = Math.ceil(width * dpr), bitmapHeight = Math.ceil(height * dpr)
  if (element.width !== bitmapWidth) element.width = bitmapWidth
  if (element.height !== bitmapHeight) element.height = bitmapHeight
  const ctx = element.getContext('2d')!
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  ctx.clearRect(0, 0, width, height)
  const scale = Math.min(width / electrodeMapSize.width, height / electrodeMapSize.height)
  ctx.translate((width - electrodeMapSize.width * scale) / 2, (height - electrodeMapSize.height * scale) / 2)
  ctx.scale(scale, scale)
  const frame = activity.value
  if (frame) {
    const values = points.value.map(point => {
      const signal = frame[point.row]
      return signal ? signal.value * (signed.value ? signal.polarity : 1) : 0
    })
    const { data } = pixels
    interp.value.forEach((weights, index) => {
      const offset = index * 4
      data[offset + 3] = weights ? 255 : 0
      if (!weights) return
      const voltage = weights.reduce((sum, w, i) => sum + w * values[i]!, 0)
      const opacity = Math.min(1, Math.abs(voltage) * intensity.value / 200)
      const level = contours.value ? Math.floor(opacity * 12) / 12 : opacity
      const rgb = voltage >= 0 ? [186, 38, 43] : [37, 92, 171]
      for (let i = 0; i < 3; i++) data[offset + i] = 248 + (rgb[i]! - 248) * level
    })
    imageCtx.putImageData(pixels, 0, 0)
    ctx.drawImage(image, centerX - radius, centerY - radius, 2 * radius, 2 * radius)
  }
  ctx.strokeStyle = getComputedStyle(element).getPropertyValue('--eeg-color-secondary').trim()
  ctx.fillStyle = ctx.strokeStyle
  ctx.lineWidth = 3
  ctx.beginPath(); ctx.arc(centerX, centerY, radius, 0, Math.PI * 2); ctx.stroke()
  ctx.beginPath(); ctx.moveTo(centerX - 25, centerY - radius + 2); ctx.lineTo(centerX, 12)
  ctx.lineTo(centerX + 25, centerY - radius + 2); ctx.stroke()
  for (const ear of [-1, 1]) {
    ctx.beginPath()
    ctx.ellipse(centerX + ear * radius, centerY, 15, 35, 0,
      ear === -1 ? Math.PI / 2 : -Math.PI / 2, ear === -1 ? 3 * Math.PI / 2 : Math.PI / 2)
    ctx.stroke()
  }
  ctx.font = '14px sans-serif'
  ctx.textAlign = 'center'
  for (const point of points.value) {
    ctx.beginPath(); ctx.arc(point.x, point.y, 4, 0, Math.PI * 2); ctx.fill()
    ctx.fillText(point.name, point.x, point.y - 7)
  }
}
let resize: ResizeObserver | undefined
watch([activity, intensity, signed, contours, points], draw, { flush: 'post' })
onMounted(() => {
  resize = new ResizeObserver(draw)
  if (canvas.value) resize.observe(canvas.value)
})
onUnmounted(() => resize?.disconnect())
</script>

<template>
  <aside class="eeg-analysis-panel" aria-label="Head Plot">
    <h3>Head Plot</h3>
    <div class="eeg-analysis-controls">
      <label>强度
        <AppSelect v-model="intensity" aria-label="强度">
          <ElOption v-for="value in [4, 2, 1, 0.5, 0.2, 0.02]" :key="value" :value="value" :label="`${value}×`" />
        </AppSelect>
      </label>
      <label>极性
        <AppSelect v-model="signed" aria-label="极性">
          <ElOption label="正负" :value="true" />
          <ElOption label="仅强度" :value="false" />
        </AppSelect>
      </label>
      <label>等值显示
        <AppSelect v-model="contours" aria-label="等值显示">
          <ElOption label="开启" :value="true" />
          <ElOption label="关闭" :value="false" />
        </AppSelect>
      </label>
      <label>平滑
        <AppSelect v-model="smoothing" aria-label="头图平滑">
          <ElOption v-for="value in [0, 0.5, 0.75, 0.9, 0.95, 0.98]" :key="value" :value="value" :label="String(value)" />
        </AppSelect>
      </label>
    </div>
    <div class="eeg-analysis-graphic">
      <canvas ref="canvas" role="img" aria-label="头皮活动图" class="eeg-analysis-canvas" />
      <p v-if="!activity" role="status">等待连续样本</p>
    </div>
    <div class="eeg-head-legend">
      <span v-if="signed">蓝色 · 负相关</span><span>红色 · {{ signed ? '正相关' : '强度' }}</span>
      <span>色深 · 近一秒波动幅度</span>
    </div>
  </aside>
</template>

<style scoped>
.eeg-head-legend { display: flex; flex-wrap: wrap; gap: var(--eeg-space-8); font-size: var(--eeg-font-caption-size); color: var(--eeg-color-secondary); }
</style>
