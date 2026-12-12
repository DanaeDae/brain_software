<script setup lang="ts">
import { computed } from 'vue'

const props = defineProps<{ percentage: number | null; appearance?: 'menu' }>()
const menuTone = computed(() => {
  if (props.appearance !== 'menu' || props.percentage === null) return undefined
  if (props.percentage > 50) return 'high'
  return props.percentage > 20 ? 'medium' : 'low'
})
</script>

<template>
  <span class="acquisition-battery" :class="{ 'acquisition-battery--menu': appearance === 'menu' }" :data-tone="menuTone">
    <span class="acquisition-battery-icon" aria-hidden="true">
      <span v-if="percentage !== null" class="acquisition-battery-fill" :style="{ width: `${percentage}%` }" />
    </span>
    <span>{{ percentage === null ? '电量暂无数据' : `${percentage}%` }}</span>
  </span>
</template>

<style scoped>
.acquisition-battery { display: inline-flex; align-items: center; gap: var(--eeg-space-4); white-space: nowrap; }
.acquisition-battery-icon {
  position: relative;
  display: flex;
  box-sizing: border-box;
  width: var(--eeg-icon-small);
  height: var(--eeg-space-8);
  padding: calc(var(--eeg-space-4) / 4);
  margin-inline-end: calc(var(--eeg-space-4) / 2);
  border: 1px solid currentColor;
  border-radius: 2px;
}
.acquisition-battery-icon::after {
  position: absolute;
  inset-inline-start: calc(100% + 1px);
  inset-block-start: 50%;
  width: 2px;
  height: var(--eeg-space-4);
  transform: translateY(-50%);
  border-radius: 0 1px 1px 0;
  background: currentColor;
  content: '';
}
.acquisition-battery-fill { background: currentColor; border-radius: 1px; }
.acquisition-battery--menu {
  color: #475c8e;
  font-size: var(--eeg-font-body-size);
  line-height: var(--eeg-font-size-20);
  font-variant-numeric: tabular-nums;
}
.acquisition-battery--menu .acquisition-battery-icon {
  flex: none;
  height: 11px;
  margin-inline-end: var(--eeg-space-4);
}
.acquisition-battery--menu .acquisition-battery-icon::after {
  inset-inline-start: calc(100% + var(--eeg-space-4));
  width: 1px;
  height: 6px;
}
.acquisition-battery--menu .acquisition-battery-fill { min-width: 1px; background: var(--acquisition-battery-color); }
.acquisition-battery--menu[data-tone='high'] { --acquisition-battery-color: var(--eeg-color-service-online); }
.acquisition-battery--menu[data-tone='medium'] { --acquisition-battery-color: #fc9219; }
.acquisition-battery--menu[data-tone='low'] { --acquisition-battery-color: #f53b3b; }
</style>
