<script setup lang="ts">
import { computed } from 'vue'
import capOutline8 from '../../../assets/eeg-cap-outline-8.png'
import capOutline16And32 from '../../../assets/eeg-cap-outline-16-32.png'
import { eegElectrodes, eegReferencePoints, splitElectrodeLabel, type EegChannelCount, type EegElectrodeName, type ElectrodePresentation } from '../../../data/eegElectrodes'
import { electrodeMapPositions, electrodeMapSize } from './eegElectrodeMapLayout'
import '../../../assets/tokens.css'

const props = defineProps<{
  channels: EegChannelCount
  presentation?: ElectrodePresentation
  interactive?: boolean
  disabled?: boolean
  selectedElectrode?: EegElectrodeName
  additionalElectrodes?: readonly EegElectrodeName[]
}>()
const emit = defineEmits<{ select: [electrode: EegElectrodeName] }>()

function select(electrode: EegElectrodeName) {
  if (props.interactive && !props.disabled) emit('select', electrode)
}

const capOutline = computed(() => props.channels === 8 ? capOutline8 : capOutline16And32)
const references = eegReferencePoints.map(({ name, role }) => {
  const [x, y] = electrodeMapPositions[name]
  return { name, role, x, y, parts: splitElectrodeLabel(name) }
})
const nodes = computed(() => eegElectrodes
  .filter(({ name }, index) => index < props.channels || props.additionalElectrodes?.includes(name))
  .map(({ name }) => {
    const [x, y] = electrodeMapPositions[name]
    const presentation = props.presentation?.[name]
    const text = presentation?.text ?? name
    return {
      name, x, y, text,
      tone: presentation?.tone ?? 'neutral',
      label: presentation?.label ?? name,
      parts: splitElectrodeLabel(text),
    }
  }))
</script>

<template>
  <div class="eeg-electrode-map" :class="{ 'is-interactive': interactive }">
    <div class="eeg-electrode-scroll" role="region" :aria-label="`${channels} 通道电极点位图`" tabindex="0">
      <svg :viewBox="`0 0 ${electrodeMapSize.width} ${electrodeMapSize.height}`" role="group" aria-label="电极帽俯视图">
        <image :href="capOutline" x="23" y="9" width="498" height="464" aria-hidden="true" />
        <g v-for="point in references" :key="point.name" class="eeg-electrode-node is-reference"
          role="img" :aria-label="`${point.name}，${point.role}`">
          <title>{{ point.name }} · {{ point.role }}</title>
          <circle :cx="point.x" :cy="point.y" r="14.5" />
          <text :x="point.x" :y="point.y - 1.5">{{ point.parts[0] }}<tspan v-if="point.parts[1]" dx=".5" dy="3.5">{{ point.parts[1] }}</tspan></text>
        </g>
        <g v-for="node in nodes" :key="node.name" class="eeg-electrode-node"
          :class="[`is-${node.tone}`, { 'is-selectable': interactive && !disabled }]"
          :data-electrode="node.name" :role="interactive ? 'button' : 'img'" :aria-label="node.label"
          :tabindex="interactive && !disabled ? 0 : undefined" :aria-disabled="interactive && disabled ? true : undefined"
          :aria-pressed="interactive ? node.name === selectedElectrode : undefined"
          @click="select(node.name)" @keydown.enter.prevent="select(node.name)" @keydown.space.prevent="select(node.name)">
          <title v-if="!interactive">{{ node.label }}</title>
          <circle :cx="node.x" :cy="node.y" r="14.5" />
          <text :x="node.x" :y="node.y - (node.parts[1] ? 1.5 : 0)" :textLength="node.text.length > 4 ? 26 : undefined"
            lengthAdjust="spacingAndGlyphs">{{ node.parts[0] }}<tspan v-if="node.parts[1]" dx=".5" dy="3.5">{{ node.parts[1] }}</tspan></text>
        </g>
      </svg>
    </div>
    <p class="eeg-electrode-reference">A1、A2 参考电极 · M2 接地电极</p>
  </div>
</template>

<style scoped>
.eeg-electrode-map {
  display: grid;
  gap: var(--eeg-space-12);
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
.eeg-electrode-scroll {
  overflow-x: auto;
  background: var(--eeg-color-subtle);
  border-radius: var(--eeg-radius-panel);
}
.eeg-electrode-scroll:focus-visible {
  outline: 2px solid var(--eeg-color-primary);
  outline-offset: -2px;
}
.eeg-electrode-scroll svg {
  display: block;
  width: var(--electrode-map-width, 100%);
  min-width: var(--electrode-map-min-width, calc(var(--eeg-dialog-small) - var(--eeg-space-64)));
  max-width: 544px;
  margin-inline: auto;
}
.is-interactive {
  --electrode-highlight-bg: #E8EDFF;
}
.is-interactive .eeg-electrode-node:is(.is-blue, [aria-pressed="true"]) {
  --point-color: var(--eeg-color-brand-500);
  --point-bg: var(--electrode-highlight-bg);
}
.eeg-electrode-node circle {
  fill: var(--point-bg, #FAFBFC);
  stroke: var(--point-color, var(--eeg-color-input-border-mastergo));
  stroke-width: 1;
}
.is-interactive .eeg-electrode-node circle {
  /* Match the 28px outer diameter at the editor's 422px map width. */
  r: 17.4px;
  vector-effect: non-scaling-stroke;
}
.is-interactive .eeg-electrode-node[aria-pressed="true"] circle {
  r: 16.75px;
  stroke-width: 2;
}
.is-selectable {
  cursor: pointer;
  outline: none;
}
.is-selectable:focus-visible {
  outline: 1px dashed var(--eeg-color-brand-500);
  outline-offset: 2px;
}
.is-selectable:hover circle {
  fill: var(--electrode-highlight-bg);
}
.eeg-electrode-node text {
  fill: var(--point-color, var(--eeg-color-text-strong));
  font-family: "Microsoft YaHei UI", var(--eeg-font-family);
  font-size: var(--eeg-font-size-16);
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  text-anchor: middle;
  dominant-baseline: central;
}
.eeg-electrode-node tspan { font-size: var(--eeg-font-size-14); }
.eeg-electrode-reference {
  margin: 0;
  color: var(--eeg-color-secondary);
  font-size: var(--eeg-font-caption-size);
  line-height: var(--eeg-font-caption-line);
  text-align: center;
}
</style>
