<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, watch, type ComponentPublicInstance } from 'vue'
import { ElButton } from 'element-plus'
import EegElectrodeMap from './EegElectrodeMap.vue'
import { eegElectrodes, eegReferencePoints, splitElectrodeLabel, type EegChannelCount, type ElectrodePresentation } from '../../../data/eegElectrodes'
import type { createElectrodeScene, ElectrodeName, ProjectedElectrode } from './eegElectrodeScene'
import '../../../assets/tokens.css'

const props = withDefaults(defineProps<{
  channels?: EegChannelCount
  presentation?: ElectrodePresentation
  initialView?: 'default' | 'top'
  hideViewControls?: boolean
  matchPlanarScale?: boolean
}>(), { channels: 32 })
const emit = defineEmits<{ select: [electrode: ElectrodeName | undefined]; unavailable: [] }>()

const host = ref<HTMLElement>()
const fallback = ref(false)
const ready = ref(false)
const selected = ref<ElectrodeName>()
const labelElements = new Map<ElectrodeName, HTMLElement>()
const placements = shallowRef(new Map<ElectrodeName, ProjectedElectrode>())
let scene: ReturnType<typeof createElectrodeScene> | undefined
let disposed = false

const labels = computed(() => [
  ...eegElectrodes.slice(0, props.channels).map(({ name }) => ({
    name,
    label: props.presentation?.[name]?.label ?? name,
    text: props.presentation?.[name]?.text ?? name,
    tone: props.presentation?.[name]?.tone ?? 'neutral',
    reference: false,
  })),
  ...eegReferencePoints.map(({ name, role }) => ({ name, label: `${name}，${role}`, text: name, tone: 'neutral', reference: true })),
].map(point => ({ ...point, parts: splitElectrodeLabel(point.text) })))

function rememberLabel(name: ElectrodeName, element: Element | ComponentPublicInstance | null) {
  if (element instanceof HTMLElement) labelElements.set(name, element)
  else labelElements.delete(name)
}

function positionLabels(points: ProjectedElectrode[]) {
  const bounds = host.value
  if (!bounds) return
  const boxes: { left: number; top: number; right: number; bottom: number }[] = []
  const visible = new Map<ElectrodeName, ProjectedElectrode>()
  const focused = Array.from(labelElements).find(([, el]) => el === document.activeElement)?.[0]
  const withReading = new Set(labels.value.filter(point => point.tone !== 'neutral').map(point => point.name))
  const priority = (name: ElectrodeName) => {
    if (name === focused) return 3
    if (name === selected.value) return 2
    return Number(withReading.has(name))
  }
  points.sort((a, b) => priority(b.name) - priority(a.name) || a.depth - b.depth)
  for (const point of points) {
    const element = labelElements.get(point.name)
    if (!element) continue
    const halfWidth = element.offsetWidth / 2
    const box = {
      left: point.x - halfWidth - 1,
      right: point.x + halfWidth + 1,
      top: point.y - element.offsetHeight - 7,
      bottom: point.y - 4,
    }
    if (box.left < 0 || box.top < 0 || box.right > bounds.clientWidth || box.bottom > bounds.clientHeight) continue
    if (boxes.some(other => box.left < other.right && box.right > other.left && box.top < other.bottom && box.bottom > other.top)) continue
    boxes.push(box)
    visible.set(point.name, point)
  }
  placements.value = visible
}

function pick(name: ElectrodeName) {
  selected.value = selected.value === name ? undefined : name
  emit('select', selected.value)
}

function useFlatView() {
  scene?.dispose()
  scene = undefined
  fallback.value = true
  emit('unavailable')
}

watch([() => props.channels, () => props.presentation, selected], () => {
  if (selected.value && !labels.value.some(point => point.name === selected.value)) {
    selected.value = undefined
    emit('select', undefined)
  }
  scene?.update(props.channels, props.presentation, selected.value)
}, { deep: true, flush: 'post' })

onMounted(async () => {
  try {
    const { createElectrodeScene } = await import('./eegElectrodeScene')
    if (disposed || !host.value) return
    scene = createElectrodeScene(host.value, positionLabels, useFlatView, props.matchPlanarScale)
    if (props.initialView === 'top') scene.setView('top')
    scene.update(props.channels, props.presentation)
    ready.value = true
  } catch {
    if (!disposed) useFlatView()
  }
})
onBeforeUnmount(() => {
  disposed = true
  scene?.dispose()
})
</script>

<template>
  <section class="electrode-3d" aria-label="三维电极帽">
    <template v-if="fallback">
      <p class="electrode-3d-notice" role="status">当前无法显示 3D，已切换到平面视图。</p>
      <EegElectrodeMap :channels="channels" :presentation="presentation" />
    </template>
    <template v-else>
      <div class="electrode-3d-stage">
        <div v-if="!hideViewControls" class="electrode-3d-toolbar" role="group" aria-label="视角">
          <ElButton native-type="button" :disabled="!ready" @click="scene?.setView('top')">正俯视</ElButton>
          <ElButton native-type="button" :disabled="!ready" @click="scene?.setView('default')">恢复视角</ElButton>
        </div>
        <div class="electrode-3d-viewport" :aria-busy="!ready">
          <div ref="host" class="electrode-3d-canvas" />
          <button v-for="point in labels" :key="point.name" type="button" class="electrode-3d-label"
            :ref="element => rememberLabel(point.name, element)"
            :data-electrode="point.reference ? undefined : point.name" :data-tone="point.tone"
            :aria-label="point.label" :aria-pressed="selected === point.name"
            :style="{
              visibility: placements.has(point.name) ? 'visible' : 'hidden',
              left: `${placements.get(point.name)?.x ?? 0}px`,
              top: `${placements.get(point.name)?.y ?? 0}px`,
            }"
            @click="pick(point.name)">{{ point.parts[0] }}<sub v-if="point.parts[1]">{{ point.parts[1] }}</sub></button>
        </div>
      </div>
      <div class="electrode-3d-footer">
        <span class="electrode-3d-reference">A1、A2 参考电极 · M2 接地电极</span>
        <span class="electrode-3d-gesture-hint">拖动旋转 · 滚轮或双指缩放</span>
      </div>
    </template>
  </section>
</template>

<style scoped>
.electrode-3d {
  display: grid;
  gap: var(--eeg-space-12);
  min-width: 0;
  color: var(--eeg-color-text);
  font-size: var(--eeg-font-body-size);
  line-height: var(--eeg-font-body-line);
}
.electrode-3d-toolbar {
  display: flex;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: var(--eeg-space-8);
}
.electrode-3d-stage {
  display: grid;
  gap: var(--eeg-space-12);
}
.electrode-3d-viewport {
  position: relative;
  isolation: isolate;
  width: 100%;
  aspect-ratio: 4 / 3;
  min-height: calc(var(--eeg-space-112) * 2);
  max-height: var(--electrode-viewport-max-height, calc(var(--eeg-dialog-small) + var(--eeg-space-40)));
  overflow: hidden;
  border-radius: var(--eeg-radius-dialog);
  background: radial-gradient(ellipse at 48% 42%, var(--eeg-color-surface), var(--eeg-color-subtle) 65%, var(--eeg-color-page));
  box-shadow: inset 0 0 0 1px var(--eeg-color-divider);
}
.electrode-3d-canvas { position: absolute; inset: 0; }
.electrode-3d-canvas :deep(canvas) {
  display: block;
  width: 100%;
  height: 100%;
  touch-action: none;
  cursor: grab;
}
.electrode-3d-canvas :deep(canvas:active) { cursor: grabbing; }
.electrode-3d-label {
  position: absolute;
  z-index: 1;
  transform: translate(-50%, calc(-100% - var(--eeg-space-4)));
  border: 1px solid var(--eeg-color-divider);
  border-radius: var(--eeg-radius-small);
  background: var(--eeg-color-surface);
  color: var(--eeg-color-text);
  padding: 0 var(--eeg-space-4);
  font: inherit;
  font-weight: 600;
  line-height: var(--eeg-font-caption-line);
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
.electrode-3d-label[data-tone="blue"] { color: var(--eeg-color-info); background: var(--eeg-color-info-bg); }
.electrode-3d-label sub { font-size: 75%; line-height: 0; vertical-align: -.25em; }
.electrode-3d-label[data-tone="yellow"] { color: var(--eeg-color-warning); background: var(--eeg-color-warning-bg); }
.electrode-3d-label[data-tone="red"] { color: var(--eeg-color-error); background: var(--eeg-color-error-bg); }
.electrode-3d-label:hover, .electrode-3d-label[aria-pressed="true"] { border-color: var(--eeg-color-primary); }
.electrode-3d-label:focus-visible { outline-offset: 0; }
.electrode-3d-footer {
  display: flex;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--eeg-space-4) var(--eeg-space-12);
  color: var(--eeg-color-secondary);
}
.electrode-3d-notice { margin: 0; color: var(--eeg-color-secondary); }
</style>
