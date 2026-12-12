<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { ElButton, ElDropdown, ElDropdownMenu, ElDropdownItem, type DropdownInstance } from 'element-plus'
import 'element-plus/es/components/dropdown/style/css'
import { colorContrast } from '../../../../events/colors'
import type { WaveformEventMarker } from '../../../../types/events'
import { layoutEventLabels } from '../../../../waveform/eventLabels'
import { markerSampleAt, markerXAt, hitMarkers } from '../../../../waveform/eventMarkers'
import { playbackPlotBounds, type PlaybackDisplay } from '../../../../waveform/playback'
const props = withDefaults(defineProps<{ display: PlaybackDisplay; sampleRate: number; sampleCount: number; markers: WaveformEventMarker[]; enabled: boolean; selectedUid: string | null; pendingUIDs?: Set<string>; displayOnly?: boolean }>(), { pendingUIDs: () => new Set<string>() })
const emit = defineEmits<{ move: [string, number, number]; delete: [string, number]; interact: []; select: [string | null]; dragging: [string | null]; 'label-rows': [number] }>()
const layer = ref<HTMLElement>()
const bounds = computed(() => playbackPlotBounds(props.display))
const drag = ref<{ uid: string | null; uids: string[]; original: number; sample: number; version: number; startX: number; startY: number; moved: boolean; pointer: number } | null>(null)
const menu = ref<DropdownInstance>()
const menuOpen = ref(false)
const selectOnly = ref(false)
const candidates = ref<WaveformEventMarker[]>([])
const hovered = ref(new Set<string>())
const menuPoint = ref({ x: 0, y: 0 })
const menuAnchor = { getBoundingClientRect: () => new DOMRect(menuPoint.value.x, menuPoint.value.y, 0, 0) }
const projected = computed(() => props.markers.map(row => ({ row, x: markerXAt(props.display, props.sampleRate, drag.value?.uid === row.marker_uid ? drag.value.sample : row.sample_index) })).filter((item): item is { row: WaveformEventMarker; x: number } => item.x !== null))
const labelFont = ref('14px sans-serif')
const rowHeight = ref(24)
const badgePadding = ref(24)
const badgeMinWidth = ref(52)
const labelShift = ref(40)
const labelGap = ref(4)
const textWidths = new Map<string, number>()
const textContext = document.createElement('canvas').getContext('2d')!
function measureName(text: string) {
  const key = `${labelFont.value}:${text}`
  if (!textWidths.has(key)) { textContext.font = labelFont.value; textWidths.set(key, textContext.measureText(text).width) }
  return textWidths.get(key)!
}
// Keep name lanes stable during a drag; resizing the plot would move its time axis.
const labelLayout = computed(() => {
  const items = projected.value.map(({ row, x }) => ({ uid: row.marker_uid, name: row.event_name_snapshot, x: drag.value?.uid === row.marker_uid ? markerXAt(props.display, props.sampleRate, row.sample_index) ?? x : x }))
  const measureBadge = (name: string) => Math.max(badgeMinWidth.value, measureName(name) + badgePadding.value)
  const normal = layoutEventLabels(items, props.display.viewport.width, measureBadge, props.selectedUid, labelShift.value, labelGap.value)
  if (!normal.overflow.length) return normal
  // The count uses the channel-label margin, within the same fixed header row.
  const padding = props.display.layout?.padding || 0
  const countWidth = Math.min(bounds.value.left - padding * 2, measureName(`更多${items.length}个标记`))
  return layoutEventLabels(items, props.display.viewport.width, measureBadge, props.selectedUid, labelShift.value, labelGap.value, padding + countWidth + labelGap.value)
})
const labelPlacements = computed(() => new Map(labelLayout.value.labels.map(item => [item.uid, item])))
watch(() => labelLayout.value.rows, rows => emit('label-rows', rows), { immediate: true })
const overflowMenu = ref<DropdownInstance>()
const overflowOpen = ref(false)
const overflowMaxHeight = ref(window.innerHeight)
const menuMargin = ref(16)
function closeOverflow() { overflowMenu.value?.handleClose(); overflowOpen.value = false }
function selectOverflow(uid: string) {
  if (!props.displayOnly) { emit('interact'); emit('select', uid) }
  closeOverflow()
}
function overflowVisibility(open: boolean) {
  overflowOpen.value = open
  if (!open) return
  const anchor = layer.value?.querySelector('.playback-event-overflow')?.getBoundingClientRect()
  if (anchor) {
    // Leave room for the popper's padding and arrow on whichever side has space.
    overflowMaxHeight.value = Math.max(rowHeight.value, Math.floor(Math.max(anchor.top, window.innerHeight - anchor.bottom) - menuMargin.value - rowHeight.value))
  }
  closeMenu(); emit('interact')
}
function isOverflow(event: MouseEvent) { return event.target instanceof Element && Boolean(event.target.closest('.playback-event-overflow')) }
function position(event: MouseEvent) { const rect = layer.value!.getBoundingClientRect(); return { x: event.clientX - rect.left, y: event.clientY - rect.top } }
function hits(event: MouseEvent) {
  const target = event.target instanceof Element ? event.target.closest<HTMLElement>('.playback-event-name')?.closest<HTMLElement>('[data-marker]') : null
  if (target && layer.value?.contains(target)) {
    const row = props.markers.find(item => item.marker_uid === target.dataset.marker)
    return row ? [row] : []
  }
  const p = position(event); return p.y >= bounds.value.top - (props.display.layout?.headerHeight || 0) && p.y < bounds.value.bottom ? hitMarkers(props.markers, props.display, props.sampleRate, p.x) : [] }
function cancelDrag() {
  const old = drag.value; drag.value = null; emit('dragging', null)
  if (old && layer.value?.hasPointerCapture(old.pointer)) layer.value.releasePointerCapture(old.pointer)
}
function closeMenu() { menu.value?.handleClose(); menuOpen.value = false }
function showMenu(event: MouseEvent, rows: WaveformEventMarker[], forDrag = false) {
  cancelDrag(); candidates.value = rows; selectOnly.value = forDrag
  menuPoint.value = { x: event.clientX, y: event.clientY }; menu.value?.handleOpen(); menuOpen.value = true
}
function command(uid: string) {
  const row = candidates.value.find(x => x.marker_uid === uid)
  if (!row || props.pendingUIDs.has(uid)) return
  emit('select', uid)
  if (candidates.value.length > 1 || selectOnly.value) {
    if (selectOnly.value) closeMenu()
    else candidates.value = [row]
    return
  }
  closeMenu(); emit('delete', uid, row.version)
}
async function down(event: PointerEvent) {
  if (!props.enabled || props.displayOnly || event.button !== 0 || !event.isPrimary || isOverflow(event)) return
  closeOverflow()
  closeMenu()
  const rows = hits(event)
  if (!rows.length) { emit('select', null); return }
  event.preventDefault(); emit('interact')
  // Pause may flush one final playback frame; establish the press after that flush.
  await nextTick()
  if (!layer.value) return
  const row = rows.length === 1 ? rows[0] : rows.find(item => item.marker_uid === props.selectedUid)
  emit('select', row?.marker_uid || null)
  if (row && props.pendingUIDs.has(row.marker_uid)) return
  drag.value = { uid: row?.marker_uid || null, uids: rows.map(item => item.marker_uid), original: row?.sample_index || 0, sample: row?.sample_index || 0, version: row?.version || 1, startX: event.clientX, startY: event.clientY, moved: false, pointer: event.pointerId }
  if (row) emit('dragging', row.marker_uid)
  layer.value!.setPointerCapture(event.pointerId); event.preventDefault()
}
function move(event: PointerEvent) {
  if (!props.enabled || props.displayOnly || isOverflow(event)) return
  const rows = hits(event); hovered.value = new Set(rows.map(row => row.marker_uid))
  const current = drag.value
  if (!current || event.pointerId !== current.pointer) return
  if (Math.hypot(event.clientX - current.startX, event.clientY - current.startY) > 3) current.moved = true
  const sample = markerSampleAt(props.display, props.sampleRate, props.sampleCount, position(event).x)
  if (current.uid && sample !== null) current.sample = sample
}
function up(event: PointerEvent) {
  const old = drag.value
  if (!old || old.pointer !== event.pointerId) return
  cancelDrag()
  const rows = props.markers.filter(row => old.uids.includes(row.marker_uid))
  if (old.uid && old.moved && old.sample !== old.original) emit('move', old.uid, old.sample, old.version)
  else if (!old.moved && rows.length) showMenu(event, rows)
  else if (!old.uid && rows.length > 1) showMenu(event, rows, true)
}
function dismissInteraction() {
  if (!menuOpen.value && !overflowOpen.value && !drag.value) return false
  closeMenu(); closeOverflow(); cancelDrag(); return true
}
defineExpose({ dismissInteraction })
function escape(event: KeyboardEvent) {
  if (event.key !== 'Escape') return
  if (dismissInteraction()) { event.preventDefault(); event.stopImmediatePropagation() }
}
function outside(event: PointerEvent) { if (!layer.value?.contains(event.target as Node) && !(event.target as Element)?.closest('.el-dropdown__popper')) { closeMenu(); closeOverflow() } }
watch(() => [props.enabled, props.display.position, props.display.seconds, props.display.viewport.width, props.display.viewport.height, props.display.viewport.top, props.display.layout?.headerHeight, props.display.visibleChannels.join(','), props.display.sensitivity, props.display.verticalPixelsPerMm], () => { cancelDrag(); hovered.value = new Set(); closeMenu(); closeOverflow() })
onMounted(() => {
  const styles = getComputedStyle(layer.value!)
  labelFont.value = `${styles.fontWeight} ${styles.getPropertyValue('--eeg-font-caption-size')} ${styles.fontFamily}`
  rowHeight.value = parseFloat(styles.getPropertyValue('--eeg-space-24'))
  badgePadding.value = rowHeight.value
  badgeMinWidth.value = parseFloat(styles.getPropertyValue('--eeg-space-52'))
  labelShift.value = parseFloat(styles.getPropertyValue('--eeg-space-40'))
  labelGap.value = parseFloat(styles.getPropertyValue('--eeg-space-4'))
  menuMargin.value = parseFloat(styles.getPropertyValue('--eeg-space-16'))
  window.addEventListener('keydown', escape, true); window.addEventListener('pointerdown', outside, true) })
onUnmounted(() => { cancelDrag(); window.removeEventListener('keydown', escape, true); window.removeEventListener('pointerdown', outside, true) })
</script>
<template>
  <div ref="layer" class="playback-event-layer" :class="{ editable: enabled && !displayOnly }" aria-label="事件标记图层" @pointerdown="down" @pointermove="move" @pointerup="up" @pointercancel="cancelDrag" @lostpointercapture="drag && cancelDrag()" @pointerleave="hovered = new Set()">
    <div v-for="item in projected" :key="item.row.marker_uid" class="playback-event-line" :class="{ selected: item.row.marker_uid === selectedUid, hovered: hovered.has(item.row.marker_uid), pending: pendingUIDs.has(item.row.marker_uid) }" :data-marker="item.row.marker_uid" :style="{ left: `${item.x}px`, top: `${bounds.top}px`, height: `${bounds.bottom - bounds.top}px`, color: item.row.event_color_snapshot, '--event-color': item.row.event_color_snapshot }">
      <template v-if="labelPlacements.has(item.row.marker_uid)">
        <span class="playback-event-pointer" aria-hidden="true" />
        <span class="playback-event-name" :class="{ 'light-event': colorContrast(item.row.event_color_snapshot) < 4.5 }"
          :title="`${item.row.event_name_snapshot} · ${(item.row.sample_index / sampleRate).toFixed(3)} 秒`"
          :style="{ width: `${labelPlacements.get(item.row.marker_uid)!.width}px`, left: `calc(var(--playback-marker-stroke) / -2 + ${labelPlacements.get(item.row.marker_uid)!.offsetX}px)` }">{{ item.row.event_name_snapshot }}</span>
      </template>
    </div>
    <ElDropdown v-if="labelLayout.overflow.length" ref="overflowMenu" class="playback-event-overflow" :style="{ left: `${display.layout?.padding || 0}px`, top: `${bounds.top - rowHeight}px` }" trigger="click" popper-class="playback-event-menu playback-event-overflow-menu" :max-height="overflowMaxHeight" @command="selectOverflow" @visible-change="overflowVisibility">
      <ElButton link type="primary">更多{{ labelLayout.overflow.length }}个标记</ElButton>
      <template #dropdown><ElDropdownMenu>
        <ElDropdownItem v-for="item in labelLayout.overflow" :key="item.uid" :command="item.uid">{{ item.name }} · {{ ((markers.find(row => row.marker_uid === item.uid)?.sample_index || 0) / sampleRate).toFixed(3) }} 秒</ElDropdownItem>
      </ElDropdownMenu></template>
    </ElDropdown>
    <ElDropdown v-if="!displayOnly" ref="menu" trigger="click" :hide-on-click="false" popper-class="playback-event-menu" virtual-triggering :virtual-ref="menuAnchor" @command="command" @visible-change="menuOpen = $event">
      <template #dropdown><ElDropdownMenu>
        <ElDropdownItem v-for="row in candidates" :key="row.marker_uid" :command="row.marker_uid" :disabled="pendingUIDs.has(row.marker_uid)" :aria-current="row.marker_uid === selectedUid ? 'true' : undefined">{{ candidates.length === 1 && !selectOnly ? '删除标记' : `${row.event_name_snapshot} · ${(row.sample_index / sampleRate).toFixed(3)} 秒` }}</ElDropdownItem>
      </ElDropdownMenu></template>
    </ElDropdown>
  </div>
</template>
<style scoped>
.playback-event-layer { position: absolute; inset: 0; pointer-events: none; user-select: none; }
.playback-event-line { position: absolute; width: 0; --playback-marker-stroke: 1px; border-left: var(--playback-marker-stroke) dashed currentColor; transform: translateX(-50%); pointer-events: none; }
.playback-event-line::after { content: ''; position: absolute; top: 0; left: calc(var(--playback-marker-stroke) / -2); width: var(--eeg-space-12); height: var(--eeg-space-12); border: var(--eeg-space-4) solid currentColor; border-radius: 50%; box-sizing: border-box; background: var(--eeg-color-surface); transform: translate(-50%, -50%); }
.playback-event-line.selected { z-index: 1; }
.playback-event-line.hovered { --playback-marker-stroke: 3px; }
.editable .playback-event-line::before { content: ''; position: absolute; left: calc(-4px - var(--playback-marker-stroke) / 2); top: 0; width: 8px; height: 100%; pointer-events: auto; cursor: grab; touch-action: none; }
.playback-event-overflow { position: absolute; pointer-events: auto; height: var(--eeg-space-24); font-size: var(--eeg-font-body-size); }
.playback-event-line.pending { opacity: 0.5; }
.playback-event-name { position: absolute; bottom: calc(100% + var(--eeg-space-12)); box-sizing: border-box; transform: translateX(-50%); padding: 0 var(--eeg-space-8); border-radius: var(--eeg-radius-icon); background: var(--event-color); color: var(--eeg-color-inverse); text-align: center; font-size: var(--eeg-font-caption-size); line-height: var(--eeg-font-section-line); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.playback-event-name.light-event { color: var(--eeg-color-text-strong); }
.playback-event-pointer { position: absolute; bottom: calc(100% + var(--eeg-space-4)); left: calc(var(--playback-marker-stroke) / -2); border: var(--eeg-space-4) solid transparent; border-top-color: currentColor; transform: translateX(-50%); }
.editable .playback-event-name { pointer-events: auto; cursor: pointer; touch-action: none; }
</style>

<style>
.playback-event-overflow-menu, .playback-event-overflow-menu .el-dropdown-menu { max-width: calc(100vw - var(--eeg-space-16) * 2); }
.playback-event-overflow-menu .el-dropdown-menu__item { white-space: normal; overflow-wrap: anywhere; }
.playback-event-menu .el-dropdown-menu__item { font-size: var(--eeg-font-body-size); line-height: var(--eeg-font-body-line); }
</style>
