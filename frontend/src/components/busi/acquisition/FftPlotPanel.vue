<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, useTemplateRef, watch } from 'vue'
import AppSelect from '../../common/AppSelect.vue'
import type { DeviceDescriptor } from '../../../types/acquisition'
import { drawSpectrum } from '../../../waveform/drawSpectrum'
import { spectrumSmoothingOptions, type SpectrumFrame, type SpectrumSource } from '../../../waveform/spectrum'

import { useSmoothedSpectrum } from '../../../waveform/useSmoothedSpectrum'

const props = defineProps<{
  descriptor?: DeviceDescriptor
  channelOrder: number[]
  spectrum?: SpectrumFrame
  moving?: boolean
  seekRevision?: number
  unavailable?: boolean
}>()
const source = defineModel<SpectrumSource>('source', { required: true })
const canvas = useTemplateRef('plotCanvas')
const channels = ref<number[]>([])
const maxFrequency = ref(60)
const maxAmplitude = ref(100)
const logarithmic = ref(true)
const smoothing = defineModel<number>('smoothing', { default: 0.9 })
const rate = computed(() => props.descriptor?.sample_rate_hz ?? 0)
const channelOptions = computed(() => props.descriptor?.channels.map((channel, value) => ({
  value, label: channel.name,
})) ?? [])
const channelCount = computed(() => channelOptions.value.length)
const frequencies = [20, 40, 60, 100, 120, 250, 500, 800]
const amplitudes = [10, 50, 100, 1000]
watch(channelCount, count => { channels.value = Array.from({ length: count }, (_, i) => i) }, { immediate: true })
const smoothed = useSmoothedSpectrum({
  spectrum: () => props.spectrum, revision: () => props.seekRevision, source: () => source.value,
  smoothing: () => smoothing.value, rate: () => rate.value,
})

const transitionMs = 160
const motionPreference = window.matchMedia('(prefers-reduced-motion: reduce)')
let displayed: SpectrumFrame | undefined
let transition: { from: SpectrumFrame; to: SpectrumFrame; started: number } | undefined
let animation: number | undefined

function draw(now = performance.now()) {
  if (!canvas.value) return
  drawSpectrum(canvas.value, {
    spectrum: transition?.to ?? displayed, from: transition?.from,
    progress: transition ? Math.min(1, Math.max(0, (now - transition.started) / transitionMs)) : undefined,
    rate: rate.value, maxFrequency: maxFrequency.value,
    maxAmplitude: maxAmplitude.value, logarithmic: logarithmic.value,
    selectedChannels: channels.value, channelOrder: props.channelOrder,
  })
}

function redraw() { draw() }

function cancelAnimation() {
  if (animation !== undefined) cancelAnimationFrame(animation)
  animation = undefined
  transition = undefined
}

function startTransition() {
  const next = smoothed.value
  if (transition || next === displayed) return
  if (!props.moving || motionPreference.matches || !displayed?.amplitudes || !next?.amplitudes ||
    next.window_size !== displayed.window_size || next.end_sample <= displayed.end_sample) {
    displayed = next
    draw()
    return
  }

  transition = { from: displayed, to: next, started: performance.now() }
  animation = requestAnimationFrame(paintTransition)
}

function paintTransition(now: number) {
  animation = undefined
  if (!transition) return
  draw(now)
  if (now - transition.started < transitionMs) {
    animation = requestAnimationFrame(paintTransition)
    return
  }
  displayed = transition.to
  transition = undefined
  // If another result arrived during this transition, use only the newest one.
  startTransition()
}

function snapToLatest() {
  cancelAnimation()
  displayed = smoothed.value
  draw()
}

let resize: ResizeObserver | undefined
watch([smoothed, () => props.moving, () => props.seekRevision, source, smoothing, rate], ([target, moving, revision, selectedSource, alpha, sampleRate], previous) => {
  if (!moving || !target?.amplitudes || revision !== previous[2] || selectedSource !== previous[3] ||
    alpha !== previous[4] || sampleRate !== previous[5]) snapToLatest()
  else startTransition()
}, { flush: 'post' })
watch([maxFrequency, maxAmplitude, logarithmic, channels, () => props.channelOrder], redraw, { flush: 'post' })
onMounted(() => {
  if (!canvas.value) return
  displayed = smoothed.value
  resize = new ResizeObserver(redraw)
  resize.observe(canvas.value)
  window.addEventListener('resize', redraw)
  motionPreference.addEventListener('change', snapToLatest)
})
onUnmounted(() => {
  cancelAnimation()
  resize?.disconnect()
  window.removeEventListener('resize', redraw)
  motionPreference.removeEventListener('change', snapToLatest)
})
</script>

<template>
  <aside class="eeg-analysis-panel" aria-label="FFT Plot">
    <h3>FFT Plot</h3>
    <div class="eeg-analysis-controls">
      <label>FFT 通道
        <AppSelect v-model="channels" aria-label="FFT 通道" multiple collapse-tags collapse-tags-tooltip
          :placeholder="`${channels.length} / ${channelCount}`" :disabled="!channelCount" :options="channelOptions" />
      </label>
      <label>信号来源
        <AppSelect v-model="source" aria-label="信号来源">
          <ElOption label="滤波" value="filtered" />
          <ElOption label="原始" value="raw" />
        </AppSelect>
      </label>
      <label>最大频率
        <AppSelect v-model="maxFrequency" aria-label="最大频率">
          <ElOption v-for="frequency in frequencies" :key="frequency" :value="frequency" :label="`${frequency} Hz`"
            :disabled="rate > 0 && frequency > rate / 2" />
        </AppSelect>
      </label>
      <label>最大幅值
        <AppSelect v-model="maxAmplitude" aria-label="最大幅值">
          <ElOption v-for="amplitude in amplitudes" :key="amplitude" :value="amplitude" :label="`${amplitude} µV`" />
        </AppSelect>
      </label>
      <label>纵轴刻度
        <AppSelect v-model="logarithmic" aria-label="纵轴刻度">
          <ElOption label="对数" :value="true" />
          <ElOption label="线性" :value="false" />
        </AppSelect>
      </label>
      <label>平滑
        <AppSelect v-model="smoothing" aria-label="平滑">
          <ElOption v-for="value in spectrumSmoothingOptions" :key="value" :value="value" :label="String(value)" />
        </AppSelect>
      </label>
    </div>
    <div class="eeg-analysis-graphic">
      <canvas ref="plotCanvas" class="eeg-analysis-canvas" role="img" aria-label="频率与幅值图" />
      <p v-if="unavailable" role="status">暂时无法显示频谱</p>
      <p v-else-if="!spectrum?.amplitudes" role="status">等待连续样本</p>
      <p v-else-if="!channels.length" role="status">请选择 FFT 通道</p>
    </div>
  </aside>
</template>
