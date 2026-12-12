<script setup lang="ts">
import FftPlotPanel from './FftPlotPanel.vue'
import HeadPlotPanel from './HeadPlotPanel.vue'
import SpectrumAnalysisPanel from './SpectrumAnalysisPanel.vue'
import type { DeviceDescriptor } from '../../../types/acquisition'
import type { PlaybackDisplay } from '../../../waveform/playback'
import type { AnalysisPlot, SpectrumFrame, SpectrumSource } from '../../../waveform/spectrum'

defineProps<{
  kind: AnalysisPlot
  descriptor?: DeviceDescriptor
  display?: PlaybackDisplay
  channelNames: string[]
  channelOrder: number[]
  spectrum?: SpectrumFrame
  seekRevision?: number
  moving?: boolean
  unavailable?: boolean
}>()
const source = defineModel<SpectrumSource>('source', { required: true })
const smoothing = defineModel<number>('smoothing', { required: true })
</script>

<template>
  <FftPlotPanel v-if="kind === 'fft'" v-model:source="source" v-model:smoothing="smoothing"
    :descriptor="descriptor" :channel-order="channelOrder" :spectrum="spectrum"
    :seek-revision="seekRevision" :moving="moving" :unavailable="unavailable" />
  <HeadPlotPanel v-else-if="kind === 'head-plot'" :display="display" :channel-names="channelNames"
    :channel-order="channelOrder" :rate="descriptor?.sample_rate_hz ?? 0" :seek-revision="seekRevision" :moving="moving" />
  <SpectrumAnalysisPanel v-else v-model:source="source" v-model:smoothing="smoothing" :kind="kind"
    :rate="descriptor?.sample_rate_hz ?? 0" :channel-names="channelNames" :channel-order="channelOrder"
    :spectrum="spectrum" :seek-revision="seekRevision" :unavailable="unavailable" />
</template>
