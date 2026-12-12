<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, useId, watch } from 'vue'
import { ElSegmented } from 'element-plus'
import 'element-plus/es/components/segmented/style/css'
import AppDialog from '../../common/AppDialog.vue'
import { AppMessage } from '../../common/AppMessage'
import AppSelect from '../../common/AppSelect.vue'
import EegElectrodeMap from './EegElectrodeMap.vue'
import EegElectrodeMap3D from './EegElectrodeMap3D.vue'
import { eegElectrodes, type EegChannelCount, type ElectrodePresentation, type ElectrodeTone } from '../../../data/eegElectrodes'
import { ApiError } from '../../../api/client'
import { showRequestFailure } from '../../../app/requestFeedback'
import {
  readAcquisitionBoxImpedance, startAcquisitionBoxImpedance, stopAcquisitionBoxImpedance,
  type ImpedanceResult, type ImpedanceState,
} from '../../../api/settings'

const props = defineProps<{
  channels: EegChannelCount
  deviceId?: number
  // Component previews can supply readings without a device connection.
  readingsOhms?: Readonly<Partial<Record<number, number>>>
}>()
const emit = defineEmits<{ close: []; resultReceived: [deviceId: number] }>()

const effectiveLimitId = useId()
const effectiveLimit = ref(50)
const effectiveLimitOptions = [5, 10, 15, 20, 30, 40, 50].map(value => ({ value, label: `${value} kΩ` }))
const qualityLabels = { blue: '合格', yellow: '较差', red: '不合格' } as const
const displayOptions = [{ label: '名称', value: 'name' }, { label: '阻抗值', value: 'value' }]
const viewOptions = [{ label: '2D', value: '2d' }, { label: '3D', value: '3d' }]
const displayMode = ref<'name' | 'value'>(props.deviceId ? 'value' : 'name')
const mapView = ref<'3d' | '2d' | 'fallback'>('2d')
const result = shallowRef<ImpedanceResult>()
const measuring = ref(false)
const closing = ref(false)
const pollInterval = 500
let generation = 0
let conflictMessage: ReturnType<typeof AppMessage> | undefined
let active: {
  id: string
  polling: AbortController
  started: Promise<void>
  stopping?: Promise<void>
} | undefined

function stopActive() {
  const session = active
  if (!session) return
  session.polling.abort()
  session.stopping ??= (async () => {
    try {
      await session.started
    } catch (reason) {
      // A network failure can leave the outcome of the start request unknown.
      if (reason instanceof ApiError && reason.status !== 0) return
    }
    await stopAcquisitionBoxImpedance(session.id)
  })().then(() => {
    if (active === session) active = undefined
  }).finally(() => { session.stopping = undefined })
  return session.stopping
}

function errorMessage(reason: unknown, fallback: string) {
  return reason instanceof Error ? reason.message : fallback
}

async function measure(deviceId: number) {
  if (closing.value) return
  const attempt = ++generation
  result.value = undefined
  measuring.value = true
  try {
    await stopActive()
    if (attempt !== generation) return
    const id = crypto.randomUUID()
    const polling = new AbortController()
    active = { id, polling, started: startAcquisitionBoxImpedance(deviceId, id) }
    await active.started
    while (!polling.signal.aborted) {
      const { reading } = await readAcquisitionBoxImpedance(id, polling.signal)
      if (polling.signal.aborted) break
      if (reading && reading.window_seq !== result.value?.window_seq) {
        result.value = reading
        emit('resultReceived', deviceId)
      }
      await new Promise<void>(resolve => setTimeout(resolve, pollInterval))
    }
  } catch (reason) {
    if (attempt !== generation) return
    if (reason instanceof ApiError && reason.status === 409 && reason.message === '采集盒正在检测阻抗，请结束后再试。') {
      conflictMessage = AppMessage('error', '采集盒正在检测阻抗，请关闭弹窗后再试')
    } else {
      showRequestFailure(reason, errorMessage(reason, '阻抗检测失败，请重试。'))
    }
    result.value = undefined
    try {
      await stopActive()
    } catch (stopError) {
      if (attempt === generation) showRequestFailure(stopError, errorMessage(stopError, '未能确认阻抗检测已停止。'))
    }
  } finally {
    if (attempt === generation) measuring.value = false
  }
}

async function close() {
  if (closing.value) return
  closing.value = true
  generation++
  try {
    await stopActive()
    emit('close')
  } catch (reason) {
    showRequestFailure(reason, errorMessage(reason, '未能确认阻抗检测已停止。'))
    result.value = undefined
  } finally {
    closing.value = false
    measuring.value = false
  }
}

watch(() => props.deviceId, deviceId => {
  conflictMessage?.close()
  conflictMessage = undefined
  if (deviceId) {
    displayMode.value = 'value'
    void measure(deviceId)
  } else {
    const attempt = ++generation
    result.value = undefined
    measuring.value = false
    void stopActive()?.catch(reason => {
      if (attempt === generation) showRequestFailure(reason, errorMessage(reason, '未能确认阻抗检测已停止。'))
    })
  }
}, { immediate: true })
onBeforeUnmount(() => {
  generation++
  conflictMessage?.close()
  void stopActive()?.catch(() => { /* The backend stops when polling expires. */ })
})

const deviceStates: Partial<Record<ImpedanceState, { label: string; tone: 'red' | 'neutral' }>> = {
  OPEN: { label: '开路', tone: 'red' },
  SAT: { label: '饱和', tone: 'red' },
  RAIL: { label: '顶轨', tone: 'red' },
  'REF!': { label: '参考异常', tone: 'red' },
  OFF: { label: '停用', tone: 'neutral' },
  SHORT: { label: '短接模式', tone: 'neutral' },
  TEST: { label: '测试模式', tone: 'neutral' },
  MUX: { label: '通道屏蔽', tone: 'neutral' },
  NONE: { label: '暂无读数', tone: 'neutral' },
}

function getReading(index: number): { text: string; label: string; tone: ElectrodeTone } {
  const state = result.value?.state[index]
  const status = state && deviceStates[state]
  if (status) return { ...status, text: status.tone === 'red' ? '异常' : '—' }
  const ohms = props.readingsOhms?.[index + 1]
  const reading = result.value ? result.value.kohm[index] : ohms === undefined ? undefined : ohms / 1000
  if (reading == null || !Number.isFinite(reading) || reading < 0) {
    return { text: '—', label: '暂无读数', tone: 'neutral' }
  }
  const limit = effectiveLimit.value
  const tone = reading <= limit ? 'blue' : reading <= limit * 2 ? 'yellow' : 'red'
  const text = reading.toFixed(1)
  return { tone, text, label: `${text} kΩ，${qualityLabels[tone]}` }
}

const presentation = computed<ElectrodePresentation>(() => Object.fromEntries(
  eegElectrodes.slice(0, props.channels).map(({ name }, index) => {
    const { tone, label, text } = getReading(index)
    return [name, { tone, label: `${name}，${label}`, text: displayMode.value === 'name' ? name : text }]
  }),
))
</script>

<template>
  <AppDialog title="阻抗检测" fullscreen class="impedance-dialog" :busy="closing" @close="close">
    <template #content>
      <div class="impedance-content" :class="{ 'impedance-content--2d': mapView !== '3d' }">
        <div class="impedance-display-settings">
          <div class="impedance-limit">
            <label :for="effectiveLimitId">有效阻抗上限</label>
            <AppSelect :id="effectiveLimitId" v-model="effectiveLimit" class="impedance-limit-select"
              :options="effectiveLimitOptions" :teleported="false" :disabled="closing" />
          </div>
          <div class="impedance-view-controls">
            <ElSegmented v-model="displayMode" :options="displayOptions" aria-label="点位显示" />
            <ElSegmented :model-value="mapView === '3d' ? '3d' : '2d'" :options="viewOptions" aria-label="视图模式"
              @update:model-value="mapView = $event === '3d' ? '3d' : '2d'" />
          </div>
        </div>
        <p v-if="mapView === 'fallback'" class="impedance-fallback-notice" role="status">当前无法显示 3D，已切换到平面视图。</p>
        <EegElectrodeMap3D v-if="mapView === '3d'" class="impedance-map" :channels="channels" :presentation="presentation"
          initial-view="top" match-planar-scale hide-view-controls @unavailable="mapView = 'fallback'" />
        <EegElectrodeMap v-else class="impedance-map impedance-map--2d" :channels="channels" :presentation="presentation" />
        <div class="impedance-legend">
          <span v-if="closing || measuring" role="status" :class="{ 'impedance-measuring': !closing }">
            <template v-if="closing">正在停止阻抗检测…</template>
            <template v-else>正在检测阻抗<span class="impedance-dots" aria-hidden="true"><span>.</span><span>.</span><span>.</span></span></template>
          </span>
          <ul class="impedance-ranges" aria-label="阻抗颜色图例">
            <li v-for="(label, tone) in qualityLabels" :key="tone" :class="`is-${tone}`">{{ label }}</li>
          </ul>
        </div>
      </div>
    </template>
  </AppDialog>
</template>

<style scoped>
.impedance-content {
  display: flex;
  flex: 1;
  flex-direction: column;
}
.impedance-map {
  flex: 1;
  grid-template-rows: minmax(var(--eeg-space-112), 1fr) auto;
}
.impedance-map--2d :deep(.eeg-electrode-scroll) {
  contain: size;
  background: transparent;
}
.impedance-map--2d :deep(.eeg-electrode-scroll > svg) {
  height: 100%;
  max-width: none;
}
.impedance-map--2d :deep(.eeg-electrode-node text) { font-size: var(--eeg-font-size-14); }
.impedance-map--2d :deep(.eeg-electrode-node tspan) { font-size: var(--eeg-font-size-12); }
.impedance-content--2d :deep(.is-blue) { --impedance-point-fill: #599EFF; }
.impedance-content--2d :deep(.is-yellow) { --impedance-point-fill: #FFA959; }
.impedance-content--2d :deep(.is-red) { --impedance-point-fill: #FF5961; }
.impedance-map--2d :deep(.eeg-electrode-node:is(.is-blue, .is-yellow, .is-red) circle) {
  r: 15px;
  fill: var(--impedance-point-fill);
  stroke: none;
}
.impedance-map--2d :deep(.eeg-electrode-node:is(.is-blue, .is-yellow, .is-red) text) {
  fill: var(--eeg-color-surface);
}
.impedance-display-settings {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--eeg-space-8) var(--eeg-space-16);
}
.impedance-limit {
  display: flex;
  align-items: center;
  gap: var(--eeg-space-8);
}
.impedance-limit label {
  font-size: var(--eeg-font-body-size);
  font-weight: bold;
}
.impedance-limit-select {
  width: var(--eeg-space-112);
}
.impedance-view-controls {
  display: flex;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: var(--eeg-space-8);
  margin-inline-start: auto;
}
.impedance-view-controls .el-segmented {
  --el-border-radius-base: var(--eeg-radius-panel);
  --el-segmented-bg-color: var(--eeg-color-surface);
  --el-segmented-color: var(--eeg-color-secondary);
  --el-segmented-padding: var(--eeg-space-4);
  --el-segmented-item-selected-bg-color: var(--eeg-color-brand-500);
  min-height: var(--eeg-space-36);
}
.impedance-view-controls :deep(.el-segmented__item) {
  padding-inline: var(--eeg-space-12);
}
.impedance-view-controls :deep(:is(.el-segmented__item, .el-segmented__item-selected)) {
  border-radius: var(--eeg-radius-small);
}
.impedance-legend, .impedance-ranges {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  column-gap: var(--eeg-space-12);
  row-gap: var(--eeg-space-8);
}
.impedance-measuring {
  font-weight: bold;
}
.impedance-dots > span {
  animation: impedance-dot-blink 1.2s ease-in-out infinite backwards;
}
.impedance-dots > span:nth-child(2) { animation-delay: 0.4s; }
.impedance-dots > span:nth-child(3) { animation-delay: 0.8s; }
@keyframes impedance-dot-blink {
  0%, 33%, 100% { opacity: 0.35; }
  10%, 23% { opacity: 1; }
}
.impedance-fallback-notice {
  margin: 0;
  color: var(--eeg-color-secondary);
}
.impedance-ranges {
  margin: 0;
  margin-inline-start: auto;
  padding: 0;
  list-style: none;
  font-size: var(--eeg-font-caption-size);
  line-height: var(--eeg-font-caption-line);
}
.impedance-ranges li {
  display: inline-flex;
  align-items: center;
  gap: var(--eeg-space-4);
}
.impedance-ranges li::before {
  content: '';
  width: var(--eeg-space-12);
  height: var(--eeg-space-12);
  border-radius: 50%;
  border: 1px solid var(--impedance-point-fill, var(--point-color));
  background: var(--impedance-point-fill, var(--point-bg));
}
.is-blue {
  --point-color: var(--eeg-color-info);
  --point-bg: var(--eeg-color-info-bg);
}
.is-yellow {
  --point-color: var(--eeg-color-warning);
  --point-bg: var(--eeg-color-warning-bg);
}
.is-red {
  --point-color: var(--eeg-color-error);
  --point-bg: var(--eeg-color-error-bg);
}
</style>
