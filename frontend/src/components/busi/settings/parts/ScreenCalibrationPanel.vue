<script setup lang="ts">
import AppInput from '../../../common/AppInput.vue'
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { ElSlider } from 'element-plus'
import 'element-plus/es/components/slider/style/css'
import calibrationLaptop from '../../../../assets/screen-calibration/calibration-illustration-laptop.svg'
import calibrationHand from '../../../../assets/screen-calibration/calibration-illustration-hand.svg'
import AppIcon from '../../../common/AppIcon.vue'
import { AppMessage, useStatusMessage } from '../../../common/AppMessage'
import { showRequestFailure } from '../../../../app/requestFeedback'
import { PX_PER_MM } from '../../../../waveform/playback'
import { MAX_CALIBRATION_PERCENT, MIN_CALIBRATION_PERCENT, SCREEN_CALIBRATION_CHANGED, automaticScreenCalibration, readScreenCalibration, saveScreenCalibration, screenCalibrationContext, loadScreenCalibrations, useScreenCalibrationSync } from '../../../../waveform/screenCalibration'
import { useSettingsAutoSave } from '../useSettingsAutoSave'

const props = defineProps<{ blocked: boolean }>()
const emit = defineEmits<{ dirty: [boolean]; busy: [boolean] }>()
const sync = useScreenCalibrationSync()
const context = ref(screenCalibrationContext())
const percent = ref<number | undefined>(calibrationPercent(context.value))
const displayPercent = computed(() => percent.value == null ? undefined : Math.round(percent.value))
const formatPercent = (value: number) => `${Math.round(value)}%`
const baseline = ref(percent.value)
const initialized = ref(false)
const dirty = computed(() => initialized.value && percent.value !== baseline.value)
const saving = ref(false)
const contextChanged = ref(false)
useStatusMessage(() => contextChanged.value ? '屏幕显示设置已变化，请关闭后重新进行屏幕校准。' : '', 'warning', { duration: 0 })
const rulerArea = ref<HTMLElement | null>(null)
const availableWidth = ref(0)
const rulerEndPadding = 16
const pixelsPerMm = computed(() => PX_PER_MM * Math.min(MAX_CALIBRATION_PERCENT, Math.max(MIN_CALIBRATION_PERCENT, percent.value || 100)) / 100)
const centimeters = computed(() => Math.max(1, Math.min(3, Math.floor((availableWidth.value - 2 * rulerEndPadding) / (pixelsPerMm.value * 10)))))
const rulerLength = computed(() => centimeters.value * 10 * pixelsPerMm.value)
const rulerWidth = computed(() => rulerLength.value + 2 * rulerEndPadding)
const tickX = (millimeters: number) => rulerEndPadding + millimeters * pixelsPerMm.value
const disabled = computed(() => props.blocked || saving.value || !initialized.value || !!sync.error.value || contextChanged.value)
const canSave = computed(() => dirty.value && !saving.value && !sync.error.value && !contextChanged.value &&
  Number.isFinite(percent.value) && percent.value! >= MIN_CALIBRATION_PERCENT && percent.value! <= MAX_CALIBRATION_PERCENT)
const autoSave = useSettingsAutoSave(save)

function commitPercentInput(value: number | null | undefined) {
  percent.value = value == null ? undefined : Number(value.toFixed(1))
  autoSave.schedule()
}

function calibrationPercent(key: string) {
  const value = readScreenCalibration(key)
  return Number(((value.horizontal ?? value.vertical ?? PX_PER_MM) / PX_PER_MM * 100).toFixed(1))
}

function resetBaseline() {
  percent.value = calibrationPercent(context.value)
  baseline.value = percent.value
}

watch(sync.loaded, ready => {
  if (!ready || initialized.value) return
  resetBaseline()
  initialized.value = true
}, { immediate: true })
watch(dirty, value => emit('dirty', value), { immediate: true })
watch(saving, value => emit('busy', value), { flush: 'sync' })
defineExpose({ flush: autoSave.flush })
let disposed = false
let resize: ResizeObserver | undefined
let check: ReturnType<typeof setInterval> | undefined
function checkContext() {
  const next = screenCalibrationContext()
  if (next === context.value) return
  if (automaticScreenCalibration(next)) {
    if (saving.value) return
    autoSave.cancel()
    context.value = next
    contextChanged.value = false
    resetBaseline()
    return
  }
  contextChanged.value = true
}

function refreshCalibration() {
  checkContext()
  if (initialized.value && !contextChanged.value && !dirty.value && !saving.value &&
    automaticScreenCalibration(context.value)) resetBaseline()
}

async function save() {
  checkContext()
  if (!canSave.value) return
  const saveContext = context.value
  const value = percent.value
  if (!value || !Number.isFinite(value) || value < MIN_CALIBRATION_PERCENT || value > MAX_CALIBRATION_PERCENT) {
    AppMessage('error', '请输入 70–400% 的标尺比例。'); return
  }
  saving.value = true
  try {
    const loaded = await loadScreenCalibrations().then(() => true, () => false)
    if (!loaded || screenCalibrationContext() !== saveContext) return
    const scale = PX_PER_MM * value / 100
    await saveScreenCalibration(saveContext, { horizontal: scale, vertical: scale })
    if (disposed) return
    baseline.value = value
  } catch (cause) { if (!disposed) showRequestFailure(cause, '屏幕校准无法保存，请检查本地服务后重试。') }
  finally { saving.value = false; checkContext() }
}
watch(rulerArea, element => {
  resize?.disconnect()
  if (element) {
    resize = new ResizeObserver(([entry]) => { availableWidth.value = entry.contentRect.width })
    resize.observe(element)
  }
}, { flush: 'post' })
onMounted(() => {
  window.addEventListener('resize', checkContext)
  window.addEventListener(SCREEN_CALIBRATION_CHANGED, refreshCalibration)
  check = setInterval(checkContext, 1000)
})
onUnmounted(() => {
  disposed = true
  window.removeEventListener('resize', checkContext)
  window.removeEventListener(SCREEN_CALIBRATION_CHANGED, refreshCalibration)
  resize?.disconnect()
  clearInterval(check)
})
</script>

<template>
  <section class="screen-calibration-panel settings-section" aria-label="屏幕校准">
    <p v-if="!initialized && !sync.error.value" role="status">正在读取屏幕校准…</p>
    <ElForm id="screen-calibration-form" label-position="top" @submit.prevent="autoSave.schedule">
      <ElFormItem class="screen-calibration-field" for="screen-calibration-percent">
        <template #label>
          <span class="screen-calibration-label">标尺比例<ElTooltip :trigger-keys="[]" :content="`请用实体尺对齐下方标尺的 0 和 ${centimeters} cm 刻度，调节比例，直到长度正好为 ${centimeters} cm。`" placement="top-start" popper-class="button-tooltip" :show-after="0"><ElButton native-type="button" class="icon-button screen-calibration-help" aria-label="标尺比例说明" @click.prevent><AppIcon name="help" /></ElButton></ElTooltip></span>
        </template>
        <div class="screen-calibration-controls">
          <div class="screen-calibration-slider">
            <span>{{ MIN_CALIBRATION_PERCENT }}%</span>
            <ElSlider
              :key="context"
              :disabled="disabled"
              :model-value="percent || 100"
              aria-label="标尺比例滑块"
              :min="MIN_CALIBRATION_PERCENT"
              :max="MAX_CALIBRATION_PERCENT"
              :step="0.1"
              :format-tooltip="formatPercent"
              :format-value-text="formatPercent"
              @input="value => percent = Number(value)"
              @change="autoSave.schedule"
            />
            <span>{{ MAX_CALIBRATION_PERCENT }}%</span>
          </div>
          <!-- Element Plus sets aria-disabled only on mount; remount when availability changes. -->
          <AppInput
            kind="number"
            :key="`${context}:${disabled}`"
            id="screen-calibration-percent"
            class="screen-calibration-percent"
            :disabled="disabled"
            :model-value="displayPercent"
            aria-label="标尺比例"
            align="center"
            :min="MIN_CALIBRATION_PERCENT"
            :max="MAX_CALIBRATION_PERCENT"
            :controls="false"
            size="small"
            @change="commitPercentInput"
            @keydown.enter.prevent="($event.target as HTMLInputElement).blur()"
          >
            <template #suffix><span aria-hidden="true">%</span></template>
          </AppInput>
        </div>
      </ElFormItem>
    </ElForm>
    <div ref="rulerArea" class="screen-calibration-ruler-area">
      <svg class="screen-calibration-ruler" :width="rulerWidth" height="92" role="img" :aria-label="`${centimeters}厘米横向校准标尺`">
        <line :x1="tickX(0)" y1="44" :x2="tickX(centimeters * 10)" y2="44" class="screen-calibration-ruler-baseline" stroke-width="2" />
        <line v-for="(_, mm) in centimeters * 10 + 1" :key="mm" :x1="tickX(mm)" :x2="tickX(mm)" :y1="mm % 10 === 0 ? 21 : 31" y2="39" stroke="currentColor" :stroke-width="mm % 10 === 0 ? 2 : 1" />
        <text v-for="(_, cm) in centimeters + 1" :key="cm" :x="tickX(cm * 10)" y="66" text-anchor="middle">{{ cm }}cm</text>
      </svg>
      <p class="screen-calibration-ruler-caption">请使用直尺完成校准（cm）</p>
      <div class="screen-calibration-illustration" aria-hidden="true">
        <img class="screen-calibration-illustration-laptop" :src="calibrationLaptop" alt="" />
        <img class="screen-calibration-illustration-hand" :src="calibrationHand" alt="" />
      </div>
    </div>
  </section>
</template>

<style scoped>
.screen-calibration-panel { display: flex; flex-direction: column; gap: var(--eeg-space-section); padding-block: 0; font-size: var(--eeg-font-body-size); line-height: var(--eeg-font-body-line); }
.screen-calibration-field { margin-block-end: 0; }
.screen-calibration-field :deep(.el-form-item__label) { margin-block-end: 0; }
.screen-calibration-label { display: inline-flex; align-items: center; gap: var(--eeg-space-4); color: var(--eeg-color-text-strong); font-weight: 700; }
.screen-calibration-help { width: var(--eeg-space-24); height: var(--eeg-space-24); padding: 0; }
.screen-calibration-help:focus-visible { color: var(--eeg-color-primary-text); background: var(--eeg-color-selected); }
.screen-calibration-panel p { margin: 0; }
.screen-calibration-panel .el-form { margin: 0; }
.screen-calibration-controls {
  display: grid;
  grid-template-columns: minmax(0, 1fr) calc(var(--eeg-space-56) + var(--eeg-space-4));
  gap: var(--eeg-space-16);
  align-items: center;
  width: 100%;
  min-height: var(--eeg-control-large);
}
.screen-calibration-slider {
  display: grid;
  grid-template-columns: minmax(38px, max-content) minmax(0, 1fr) minmax(38px, max-content);
  gap: var(--eeg-space-8);
  align-items: center;
  color: var(--eeg-color-text-muted);
  text-align: center;
}
.screen-calibration-slider > span { white-space: nowrap; }
.screen-calibration-slider .el-slider {
  --el-slider-main-bg-color: var(--eeg-color-brand-500);
  --el-slider-runway-bg-color: var(--eeg-color-brand-100);
  --el-slider-button-size: var(--eeg-icon-small);
}
.screen-calibration-controls .screen-calibration-percent { width: 100%; min-width: 0; }
.screen-calibration-controls .screen-calibration-percent :deep(.el-input__wrapper) {
  min-height: 30px;
  padding: 0 var(--eeg-space-4);
  background: var(--eeg-color-brand-50);
  border: 0;
}
.screen-calibration-percent :deep(.el-input__inner) {
  field-sizing: content;
  flex: 0 1 auto;
  inline-size: auto;
  min-inline-size: 0;
}
@supports not (field-sizing: content) {
  .screen-calibration-percent :deep(.el-input__inner:not(:focus)) { inline-size: 3ch; }
}
.screen-calibration-controls .screen-calibration-percent.is-disabled :deep(.el-input__wrapper) { background: var(--eeg-color-disabled-bg); }
.screen-calibration-percent :deep(.el-input__suffix-inner > :first-child) { margin-inline-start: 0; color: var(--eeg-color-text-strong); }
.screen-calibration-ruler-area {
  display: grid;
  gap: var(--eeg-space-16);
  width: 100%;
  padding: var(--eeg-space-20);
  overflow-x: auto;
  box-sizing: border-box;
  background: var(--eeg-color-dialog-message);
  border: 1px solid var(--eeg-color-brand-100);
  border-radius: var(--eeg-radius-dialog);
}
.screen-calibration-ruler { display: block; margin-inline: auto; color: var(--eeg-color-brand-500); }
.screen-calibration-ruler-baseline { stroke: var(--eeg-color-text-strong); }
.screen-calibration-ruler text { fill: var(--eeg-color-text-strong); font-size: var(--eeg-font-caption-size); font-weight: 700; }
.screen-calibration-ruler-caption { color: var(--eeg-color-secondary); line-height: var(--eeg-font-caption-line); text-align: center; }
.screen-calibration-illustration {
  position: relative;
  justify-self: center;
  width: min(100%, 334px);
  aspect-ratio: 334 / 200;
}
.screen-calibration-illustration img { position: absolute; display: block; }
.screen-calibration-illustration-laptop { left: 16.59%; top: 9.05%; width: 66.82%; }
.screen-calibration-illustration-hand { left: 11.94%; top: 33.26%; width: 57.83%; }
@media (min-height: 860px) {
  .screen-calibration-illustration { margin-block: var(--eeg-space-48) var(--eeg-space-24); }
}
@media (prefers-reduced-motion: no-preference) {
  .screen-calibration-illustration-hand {
    animation: screen-calibration-align 2s cubic-bezier(0.33, 1, 0.68, 1) infinite,
      screen-calibration-reveal 2s linear infinite;
  }
}
@keyframes screen-calibration-align {
  0% { transform: translate(-6.2%, 10.7%); }
  60%, 100% { transform: translate(0, 0); }
}
@keyframes screen-calibration-reveal {
  0% { opacity: 0; }
  10%, 100% { opacity: 1; }
}
</style>
