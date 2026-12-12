<script setup lang="ts">
import { onMounted, onUnmounted, ref, shallowRef, watch } from 'vue'
import { ElTooltip } from 'element-plus'
import AppButton from '../../common/AppButton.vue'
import AppIcon from '../../common/AppIcon.vue'
import { EVENT_DEFINITIONS_CHANGED, eventsApi } from '../../../api/events'
import { showRequestFailure } from '../../../app/requestFeedback'
import type { EventDefinition } from '../../../types/events'

const props = withDefaults(defineProps<{ disabled: boolean; showEvents?: boolean }>(), { showEvents: true })
const emit = defineEmits<{ mark: [EventDefinition] }>()
const definitions = shallowRef<EventDefinition[]>([])
const loading = ref(false)
const error = ref('')
let request: AbortController | undefined

async function refresh() {
  if (!props.showEvents) return
  request?.abort()
  const current = new AbortController()
  request = current
  loading.value = true
  error.value = ''
  try {
    const rows = await eventsApi.listDefinitions(current.signal)
    if (!current.signal.aborted) definitions.value = rows
  } catch (cause) {
    if (!current.signal.aborted) error.value = showRequestFailure(cause, cause instanceof Error ? cause.message : '事件列表读取失败')
  } finally {
    if (request === current) loading.value = false
  }
}

const strip = ref<HTMLElement>()
const viewport = ref<HTMLElement>()
const track = ref<HTMLElement>()
const overflow = ref(false)
const canScrollLeft = ref(false)
const canScrollRight = ref(false)
let resize: ResizeObserver | undefined

function updateScroll() {
  const list = viewport.value
  if (!list || !track.value || !strip.value) return
  overflow.value = track.value.scrollWidth > strip.value.clientWidth + 1
  canScrollLeft.value = list.scrollLeft > 1
  canScrollRight.value = list.scrollLeft < list.scrollWidth - list.clientWidth - 1
}

function scroll(direction: -1 | 1) {
  const list = viewport.value
  if (!list) return
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  list.scrollBy({ left: direction * list.clientWidth, behavior: reduceMotion ? 'instant' : 'smooth' })
}

watch(() => props.showEvents, show => { if (show) void refresh() })
watch([strip, viewport, track], elements => {
  resize?.disconnect()
  for (const element of elements) if (element) resize?.observe(element)
  updateScroll()
}, { flush: 'post' })
onMounted(() => {
  resize = new ResizeObserver(updateScroll)
  for (const element of [strip.value, viewport.value, track.value]) if (element) resize.observe(element)
  window.addEventListener(EVENT_DEFINITIONS_CHANGED, refresh)
  window.addEventListener('focus', refresh)
  void refresh()
})
onUnmounted(() => {
  request?.abort()
  resize?.disconnect()
  window.removeEventListener(EVENT_DEFINITIONS_CHANGED, refresh)
  window.removeEventListener('focus', refresh)
})
defineExpose({ refresh })
</script>

<template>
  <div class="waveform-event-toolbar" role="group" aria-label="事件标记">
    <template v-if="showEvents">
      <div class="waveform-event-heading">
        <span>事件标记：</span>
        <ElTooltip content="点击事件在当前时间点添加事件标记" :trigger-keys="[]" placement="bottom" popper-class="button-tooltip" :show-after="0">
          <AppButton text class="waveform-event-help" aria-label="事件标记说明"><AppIcon name="waveform-event-help" /></AppButton>
        </ElTooltip>
      </div>
      <span v-if="!error && !definitions.length" class="waveform-event-message" role="status">{{ loading ? '正在加载事件…' : '暂无可用事件' }}</span>
      <div v-show="definitions.length && !error" ref="strip" class="waveform-event-strip">
        <AppButton v-if="overflow" text class="waveform-event-arrow previous" aria-label="向左滑动事件标记"
          :disabled="!canScrollLeft" @click="scroll(-1)"><AppIcon name="chevron" /></AppButton>
        <div ref="viewport" class="waveform-event-scroll" @scroll.passive="updateScroll">
          <div ref="track" class="waveform-event-track">
            <AppButton v-for="event in definitions" :key="event.event_uid" appearance="outline" class="waveform-event-action"
              :disabled="disabled || loading" @click="emit('mark', event)">{{ event.name }}</AppButton>
          </div>
        </div>
        <AppButton v-if="overflow" text class="waveform-event-arrow" aria-label="向右滑动事件标记"
          :disabled="!canScrollRight" @click="scroll(1)"><AppIcon name="chevron" /></AppButton>
      </div>
    </template>
    <div v-if="$slots.default" class="waveform-event-tools"><slot /></div>
  </div>
</template>

<style scoped>
.waveform-event-toolbar { display: flex; align-items: center; min-width: 0; min-height: var(--eeg-control-medium); gap: var(--eeg-space-16); }
.waveform-event-heading { display: flex; align-items: center; flex: none; gap: var(--eeg-space-4); font-size: var(--eeg-font-body-size); font-weight: bold; color: var(--eeg-color-text-strong); }
.waveform-event-heading .waveform-event-help.el-button { width: var(--eeg-space-16); height: var(--eeg-space-16); padding: 0; color: var(--eeg-color-secondary); }
.waveform-event-help .app-icon, .waveform-event-arrow .app-icon { width: var(--eeg-space-16); height: var(--eeg-space-16); }
.waveform-event-message { display: flex; align-items: center; gap: var(--eeg-space-8); color: var(--eeg-color-secondary); font-size: var(--eeg-font-body-size); }
.waveform-event-strip { display: flex; align-items: center; flex: 1; min-width: 0; }
.waveform-event-scroll { flex: 1; min-width: 0; overflow: auto; scrollbar-width: none; }
.waveform-event-scroll::-webkit-scrollbar { display: none; }
.waveform-event-track { display: flex; align-items: center; width: max-content; gap: var(--eeg-space-8); }
.waveform-event-strip .waveform-event-action.el-button { flex: none; height: var(--eeg-control-medium); margin: 0; padding-inline: var(--eeg-space-16); border-radius: var(--eeg-radius-icon); }
.waveform-event-strip .waveform-event-arrow.el-button { flex: none; width: var(--eeg-space-20); height: var(--eeg-control-height); margin: 0; padding: 0; }
.waveform-event-arrow.previous .app-icon { transform: rotate(180deg); }
.waveform-event-tools { display: flex; align-items: center; flex: none; margin-inline-start: auto; }
</style>
