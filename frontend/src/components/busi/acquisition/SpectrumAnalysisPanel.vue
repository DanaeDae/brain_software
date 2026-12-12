<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import AppSelect from '../../common/AppSelect.vue'
import SpectrogramCanvas from './SpectrogramCanvas.vue'
import { bandPowers, powerBands } from '../../../waveform/analysis'
import { spectrumSmoothingOptions, type SpectrumFrame, type SpectrumSource } from '../../../waveform/spectrum'
import { useSmoothedSpectrum } from '../../../waveform/useSmoothedSpectrum'

const props = defineProps<{
  kind: 'band-power' | 'spectrogram'
  rate: number
  channelNames: readonly string[]
  channelOrder: readonly number[]
  spectrum?: SpectrumFrame
  seekRevision?: number
  unavailable?: boolean
}>()
const source = defineModel<SpectrumSource>('source', { required: true })
const smoothing = defineModel<number>('smoothing', { required: true })
const channelOptions = computed(() => props.channelNames.map((label, value) => ({ label, value })))
const selected = ref<number[]>([])
const upper = ref<number[]>([])
const lower = ref<number[]>([])
const maxFrequency = ref(40)
const minutes = ref(3)
const logarithmic = ref(true)
const title = computed(() => props.kind === 'band-power' ? 'Band Power' : 'Spectrogram')

watch(() => props.channelNames.length, count => {
  selected.value = Array.from({ length: count }, (_, i) => i)
  upper.value = selected.value.filter(i => i % 2 === 0)
  lower.value = selected.value.filter(i => i % 2 === 1)
}, { immediate: true })

const smoothed = useSmoothedSpectrum({
  spectrum: () => props.spectrum, revision: () => props.seekRevision, source: () => source.value,
  smoothing: () => smoothing.value, rate: () => props.rate,
})
const sources = (channels: number[]) => channels.map(channel => props.channelOrder[channel] ?? channel)
const powers = computed(() => smoothed.value && bandPowers(smoothed.value, props.rate, sources(selected.value)))
const topSources = computed(() => sources(upper.value))
const bottomSources = computed(() => sources(lower.value))
const historyKey = computed(() => JSON.stringify([
  source.value, smoothing.value, props.seekRevision, props.spectrum?.continuity_start,
  topSources.value, bottomSources.value,
]))
const scaleTicks = [0.1, 1, 10, 100]
function barTop(value: number) {
  return 192 - (Math.log10(Math.min(100, Math.max(0.1, value))) + 1) * 56
}
const formatPower = new Intl.NumberFormat('zh-CN', { maximumSignificantDigits: 4 })
</script>

<template>
  <aside class="eeg-analysis-panel" :aria-label="title">
    <h3>{{ title }}</h3>
    <div class="eeg-analysis-controls">
      <label v-if="kind === 'band-power'">频带通道
        <AppSelect v-model="selected" aria-label="频带通道" :options="channelOptions" multiple collapse-tags collapse-tags-tooltip />
      </label>
      <template v-else>
        <label>上方通道
          <AppSelect v-model="upper" aria-label="上方通道" :options="channelOptions" multiple collapse-tags collapse-tags-tooltip />
        </label>
        <label>下方通道
          <AppSelect v-model="lower" aria-label="下方通道" :options="channelOptions" multiple collapse-tags collapse-tags-tooltip />
        </label>
        <label>最大频率
          <AppSelect v-model="maxFrequency" aria-label="最大频率">
            <ElOption v-for="value in [20, 40, 60, 100, 120, 250]" :key="value" :value="value" :label="`${value} Hz`"
              :disabled="rate > 0 && value > rate / 2" />
          </AppSelect>
        </label>
        <label>时间窗
          <AppSelect v-model="minutes" aria-label="频谱时间窗">
            <ElOption v-for="value in [30, 6, 3, 1.5, 1]" :key="value" :value="value" :label="`${value} 分钟`" />
          </AppSelect>
        </label>
        <label>颜色刻度
          <AppSelect v-model="logarithmic" aria-label="颜色刻度">
            <ElOption label="对数" :value="true" />
            <ElOption label="线性" :value="false" />
          </AppSelect>
        </label>
      </template>
      <label>信号来源
        <AppSelect v-model="source" aria-label="信号来源">
          <ElOption label="滤波" value="filtered" />
          <ElOption label="原始" value="raw" />
        </AppSelect>
      </label>
      <label>平滑
        <AppSelect v-model="smoothing" aria-label="平滑">
          <ElOption v-for="value in spectrumSmoothingOptions" :key="value" :value="value" :label="String(value)" />
        </AppSelect>
      </label>
    </div>
    <div class="eeg-analysis-graphic">
      <svg v-if="kind === 'band-power'" viewBox="0 0 400 245" role="img" aria-label="频带功率图" class="eeg-band-power">
        <text x="44" y="13">功率 (µV²/Hz)</text>
        <g v-for="tick in scaleTicks" :key="tick">
          <line x1="45" x2="390" :y1="barTop(tick)" :y2="barTop(tick)" />
          <text x="39" :y="barTop(tick) + 4" text-anchor="end">{{ tick }}</text>
        </g>
        <g v-for="(band, i) in powerBands" :key="band.label">
          <rect v-if="powers" :x="57 + i * 69" :y="barTop(powers[i]!)" width="45" :height="192 - barTop(powers[i]!)"
            :fill="`var(--eeg-color-${band.color})`">
            <title>{{ band.label }}：{{ formatPower.format(powers[i]!) }} µV²/Hz</title>
          </rect>
          <text :x="79 + i * 69" y="212" text-anchor="middle">{{ band.label }}</text>
          <text :x="79 + i * 69" y="230" text-anchor="middle">{{ band.min }}–{{ band.max }} Hz</text>
        </g>
      </svg>
      <SpectrogramCanvas v-else :spectrum="smoothed" :rate="rate" :upper="topSources" :lower="bottomSources"
        :history-key="historyKey" :seconds="minutes * 60" :max-frequency="maxFrequency" :logarithmic="logarithmic" />
      <p v-if="unavailable" role="status">暂时无法显示频谱</p>
      <p v-else-if="!smoothed?.amplitudes" role="status">等待连续样本</p>
      <p v-else-if="kind === 'band-power' && !selected.length" role="status">请选择频带通道</p>
      <p v-else-if="kind === 'spectrogram' && !upper.length && !lower.length" role="status">请选择时频图通道</p>
    </div>
  </aside>
</template>

<style scoped>
.eeg-band-power { width: 100%; height: 100%; }
.eeg-band-power line { stroke: var(--eeg-color-divider); }
.eeg-band-power text { font-size: var(--eeg-font-caption-size); fill: var(--eeg-color-secondary); }
</style>
