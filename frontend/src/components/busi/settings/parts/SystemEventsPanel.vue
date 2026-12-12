<script setup lang="ts">
import AppInput from '../../../common/AppInput.vue'
import { showRequestFailure } from '../../../../app/requestFeedback'
import { AppMessage } from '../../../common/AppMessage'
import { randomUUID } from '../../../../platform/uuid.js'
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { colorContrast, nextEventColor } from '../../../../events/colors'
import { ApiError } from '../../../../api/client'
import { eventsApi } from '../../../../api/events'
import { useSettingsAutoSave } from '../useSettingsAutoSave'
import type { EventDefinition, EventDefinitionBatch } from '../../../../types/events'
import { ElCard, ElColorPicker } from 'element-plus'
import 'element-plus/es/components/card/style/css'
import 'element-plus/es/components/color-picker/style/css'
import AppDialog from '../../../common/AppDialog.vue'
import AppIcon from '../../../common/AppIcon.vue'

const props = defineProps<{ blocked: boolean }>()
type EventRow = EventDefinition & { id: string }
const emit = defineEmits<{ dirty: [boolean]; busy: [boolean] }>()
const rows = ref<EventRow[]>([])
const baseline = ref<EventRow[]>([])
const loading = ref(false)
const saving = ref(false)
const loaded = ref(false)
const needsRefresh = ref(false)
type Conflict = { id: string; kind: 'edit' | 'deleted' | 'delete'; server: EventRow | null; label: string }
const conflicts = ref<Conflict[]>([])
const fields = ['name', 'code', 'color'] as const
const categories = [
  { key: 'EYE', label: '眼部事件' },
  { key: 'FAC', label: '头面部事件' },
  { key: 'RES', label: '喉部与呼吸事件' },
  { key: 'LIM', label: '躯干与肢体事件' },
  { key: 'STA', label: '状态事件' },
  { key: 'TEC', label: '技术事件' },
  { key: 'CTL', label: '实验控制事件' },
] as const
type Category = typeof categories[number]['key']
const active = ref<Category>('EYE')
function categoryFor(code: string): Category {
  const prefix = code.split('-')[0]
  return categories.find(({ key }) => key === prefix)?.key ?? 'CTL'
}
const groups = computed(() => categories.map(group => ({
  ...group,
  rows: rows.value.filter(row => categoryFor(row.code) === group.key),
})))
const collectionError = computed(() => {
  for (const field of ['name', 'code'] as const) {
    if (new Set(rows.value.map(row => row[field])).size !== rows.value.length) return field === 'name' ? '事件名称重复，请修改后保存' : '事件编码重复，请修改后保存'
  }
  if (new Set(rows.value.map(row => row.color.toUpperCase())).size !== rows.value.length) return '事件颜色重复，请修改后保存'
  return ''
})
const dirty = computed(() => JSON.stringify(rows.value) !== JSON.stringify(baseline.value) || editing.value !== null)
const canSave = computed(() => loaded.value && dirty.value && !loading.value && !saving.value && !error.value && !needsRefresh.value && !conflicts.value.length && !collectionError.value)
let disposed = false
onUnmounted(() => { disposed = true })
function accept(data: EventDefinition[]) {
  rows.value = data.map(row => ({ ...row, id: row.event_uid }))
  baseline.value = structuredClone(rows.value.map(row => ({ ...row })))
  loaded.value = true; needsRefresh.value = false; conflicts.value = []; colorError.value = null
}
async function load() {
  loading.value = true
  try { const data = await eventsApi.listDefinitions(); if (!disposed) accept(data) }
  catch (e) { if (!disposed) showRequestFailure(e, e instanceof Error ? e.message : '事件加载失败，请重试') }
  finally { if (!disposed) loading.value = false }
}
async function save() {
  if (!canSave.value || editing.value || deleting.value) return
  saving.value = true
  const fields = (row: EventRow) => ({ event_uid: row.event_uid, name: row.name, code: row.code, color: row.color })
  const batch: EventDefinitionBatch = {
    created: rows.value.filter(row => !baseline.value.some(old => old.id === row.id)).map(fields),
    updated: rows.value.filter(row => baseline.value.some(old => old.id === row.id && JSON.stringify(fields(old)) !== JSON.stringify(fields(row)))).map(row => ({ ...fields(row), version: row.version })),
    deleted: baseline.value.filter(old => !rows.value.some(row => row.id === old.id)).map(row => ({ event_uid: row.event_uid, version: row.version })),
  }
  try { const data = await eventsApi.saveDefinitions(batch); if (!disposed) accept(data) }
  catch (e) {
    if (!disposed) {
      needsRefresh.value = e instanceof ApiError && e.status === 409
      showRequestFailure(e, e instanceof Error ? e.message : '保存失败，请重试')
    }
  }
  finally { if (!disposed) saving.value = false }
}
function changed(row: EventRow, original: EventRow) { return fields.some(field => row[field] !== original[field]) }
async function refreshWithDraft() {
  if (loading.value || saving.value || !commit()) return
  loading.value = true
  try {
    const fresh = (await eventsApi.listDefinitions()).map(row => ({ ...row, id: row.event_uid }))
    if (disposed) return
    const original = new Map(baseline.value.map(row => [row.id, row]))
    const mine = new Map(rows.value.map(row => [row.id, row]))
    const latest = new Map(fresh.map(row => [row.id, row]))
    const merged: EventRow[] = []; const found: Conflict[] = []
    for (const server of fresh) {
      const old = original.get(server.id); const local = mine.get(server.id)
      if (!old) {
        if (local && changed(local, server)) {
          merged.push({ ...server, name: local.name, code: local.code, color: local.color })
          found.push({ id: server.id, kind: 'edit', server, label: `“${local.name}”与已保存内容不同，最新名称为“${server.name}”，编码为 ${server.code}，颜色为 ${server.color}。` })
        } else merged.push(server)
        continue
      }
      if (!local) {
        if (server.version !== old.version) found.push({ id: server.id, kind: 'delete', server, label: `准备删除的“${old.name}”已被修改为“${server.name}”，请确认是否仍要删除。` })
        continue
      }
      const next = { ...server }
      const conflicting = fields.some(field => local[field] !== old[field] && server[field] !== old[field] && local[field] !== server[field])
      for (const field of fields) if (local[field] !== old[field]) next[field] = local[field]
      merged.push(next)
      if (conflicting) found.push({ id: server.id, kind: 'edit', server, label: `“${old.name}”已被其他账号修改，最新名称为“${server.name}”，编码为 ${server.code}，颜色为 ${server.color}。请选择保留哪份内容。` })
    }
    for (const local of rows.value) {
      if (latest.has(local.id)) continue
      const old = original.get(local.id)
      if (!old) merged.push({ ...local })
      else if (changed(local, old)) {
        merged.push({ ...local })
        found.push({ id: local.id, kind: 'deleted', server: null, label: `“${old.name}”已被删除。可将当前草稿另存为新事件，或采用最新删除结果。` })
      }
    }
    baseline.value = fresh; rows.value = merged; conflicts.value = found
    needsRefresh.value = false; colorError.value = null
  } catch (e) { if (!disposed) showRequestFailure(e, e instanceof Error ? e.message : '刷新失败，草稿仍保留，请重试') }
  finally { if (!disposed) loading.value = false }
}
function resolveConflict(id: string, keepMine: boolean) {
  const conflict = conflicts.value.find(item => item.id === id)
  if (!conflict) return
  if (!keepMine) {
    const index = rows.value.findIndex(row => row.id === id)
    rows.value = rows.value.filter(row => row.id !== id)
    if (conflict.server) rows.value.splice(index < 0 ? rows.value.length : index, 0, { ...conflict.server })
  } else if (conflict.kind === 'deleted') {
    const row = rows.value.find(item => item.id === id)
    if (row) { const uid = randomUUID(); row.id = uid; row.event_uid = uid; row.version = 1; row.type = 'custom' }
  }
  conflicts.value = conflicts.value.filter(item => item.id !== id)
}
const autoSave = useSettingsAutoSave(save)
async function flush() {
  if (editing.value && commit()) await save()
  else await autoSave.flush()
}
defineExpose({ flush })
onMounted(() => { void load() })
const editing = ref<string | null>(null)
const editValue = ref('')
const error = ref('')
const deleting = ref<EventRow | null>(null)
const colorError = ref<{ id: string; message: string } | null>(null)
const disabled = computed(() => props.blocked || loading.value || saving.value || Boolean(deleting.value))
watch(dirty, value => emit('dirty', value))
watch([rows, editing, deleting, conflicts], () => {
  if (canSave.value && !editing.value && !deleting.value) autoSave.schedule()
}, { deep: true })
watch(() => loading.value || saving.value, value => emit('busy', value), { flush: 'sync' })

const panel = ref<HTMLElement>()
let editor: InstanceType<typeof AppInput> | null = null
function setEditor(instance: unknown) { editor = instance as InstanceType<typeof AppInput> | null }
function commit(revertOnDuplicate = false) {
  const id = editing.value
  if (!id) return true
  const name = editValue.value.trim()
  error.value = ''
  if (!name) error.value = '请输入事件名称'
  else if ([...name].length > 64) error.value = '事件名称不能超过 64 个字符'
  else if (rows.value.some(row => row.id !== id && row.name === name)) {
    const message = '事件名称已存在'
    if (revertOnDuplicate) {
      editing.value = null
      AppMessage('warning', message)
      return true
    }
    error.value = message
  }
  if (error.value) return false
  const row = rows.value.find(item => item.id === id)
  if (row) row.name = name
  editing.value = null
  return true
}
async function focusName(id: string) {
  await nextTick()
  panel.value?.querySelector<HTMLButtonElement>(`[data-event-name="${id}"]`)?.focus()
}
function finish() {
  const id = editing.value
  if (id && commit()) void focusName(id)
}
function cancel() {
  const id = editing.value
  editing.value = null
  error.value = ''
  if (id) void focusName(id)
}
async function edit(row: EventRow) {
  if (disabled.value || !commit()) return
  editing.value = row.id
  editValue.value = row.name
  await nextTick()
  editor?.focus()
  editor?.select()
}
function add(category: Category) {
  if (disabled.value || !loaded.value || !commit()) return
  const usedCodes = new Set([...rows.value, ...baseline.value].map(row => row.code))
  let code: string | undefined
  for (let number = 1; number <= 999; number++) {
    const candidate = `${category}-${String(number).padStart(2, '0')}`
    if (!usedCodes.has(candidate)) { code = candidate; break }
  }
  if (!code) { AppMessage('warning', '该分类已没有可用的事件编号'); return }
  let name = '新事件'
  let suffix = 2
  while (rows.value.some(row => row.name === name)) name = `新事件${suffix++}`
  const uid = randomUUID()
  const row: EventRow = { id: uid, event_uid: uid, name, code, color: nextEventColor(rows.value.map(row => row.color)), type: 'custom', version: 1, created_by: null, created_at: 0, updated_by: null, updated_at: null, deleted_by: null, deleted_at: null }
  rows.value.push(row)
  void edit(row)
}
function updateColor(row: EventRow, value: string | null) {
  if (disabled.value || !value) return
  const color = value.toUpperCase()
  const duplicate = rows.value.find(item => item.id !== row.id && item.color.toUpperCase() === color)
  colorError.value = duplicate ? { id: row.id, message: `该颜色已用于「${duplicate.name}」，请选择其他颜色` } : null
  if (!duplicate) row.color = color
}
function leaveCategory() {
  if (!commit()) return false
  colorError.value = null
  return true
}
function requestDelete(row: EventRow) {
  if (disabled.value) return
  // Allow deleting the card while its name editor is still open.
  if (editing.value === row.id || commit()) deleting.value = row
}
function remove() {
  const id = deleting.value?.id
  if (editing.value === id) {
    editing.value = null
    error.value = ''
  }
  rows.value = rows.value.filter(row => row.id !== id)
  if (colorError.value?.id === id) colorError.value = null
  deleting.value = null
  void nextTick(() => panel.value?.querySelector<HTMLButtonElement>('[aria-hidden="false"] .events-add')?.focus())
}
</script>

<template>
  <section ref="panel" class="system-events" aria-label="事件标记设置">
    <ElButton v-if="needsRefresh" class="client-button" :disabled="blocked || loading" @click="refreshWithDraft">刷新并保留草稿</ElButton>
    <div v-for="conflict in conflicts" :key="conflict.id" class="events-conflict" role="alert">
      <span>{{ conflict.label }}</span>
      <ElButton class="client-button" :disabled="blocked" @click="resolveConflict(conflict.id, true)">{{ conflict.kind === 'deleted' ? '另存为新事件' : conflict.kind === 'delete' ? '仍然删除' : '保留我的更改' }}</ElButton>
      <ElButton class="client-button" :disabled="blocked" @click="resolveConflict(conflict.id, false)">使用最新内容</ElButton>
    </div>
    <p v-if="collectionError" class="events-error" role="alert">{{ collectionError }}</p>
    <p v-if="loading && !loaded" class="settings-hint" role="status">正在读取事件标记…</p>
    <ElTabs v-if="loaded" v-model="active" class="settings-detail-tabs event-category-tabs" aria-label="事件分类" :before-leave="leaveCategory">
      <ElTabPane v-for="group in groups" :key="group.key" :name="group.key" :label="group.label" lazy :disabled="disabled">
        <div class="event-card-grid">
          <ElCard v-for="row in group.rows" :key="row.id" role="article" class="event-card" shadow="never"
            :style="{ '--event-color': row.color }" :class="{ 'event-card-light': colorContrast(row.color) < 4.5 }">
            <div class="event-card-actions">
              <div class="event-palette">
                <ElColorPicker class="event-palette-picker" :model-value="row.color" :aria-label="`更改颜色：${row.name}`" :disabled="disabled"
                  :clearable="false" :persistent="false" color-format="hex" popper-class="events-color-picker" @update:model-value="updateColor(row, $event)" />
                <AppIcon name="settings-event-palette" />
              </div>
              <ElButton text class="event-card-delete" :aria-label="`删除事件：${row.name}`" :disabled="disabled" @click="requestDelete(row)">
                <AppIcon name="settings-event-delete" />
              </ElButton>
            </div>
            <div class="event-card-content">
              <AppInput v-if="editing === row.id" :ref="setEditor" v-model="editValue" aria-label="事件名称" :disabled="disabled" :aria-invalid="Boolean(error)"
                :aria-describedby="error ? 'event-name-error' : undefined" @blur="commit(true)" @keydown.enter.prevent.stop="finish" @keydown.esc.prevent.stop="cancel" />
              <button v-else class="event-name" type="button" :data-event-name="row.id" :aria-label="`编辑事件名称：${row.name}`" :disabled="disabled"
                @dblclick="edit(row)" @click="$event.detail === 0 && edit(row)" @keydown.f2.prevent.stop="edit(row)">{{ row.name }}</button>
              <div class="event-code">{{ row.code }}</div>
            </div>
            <p v-if="editing === row.id && error" id="event-name-error" class="event-card-error" role="alert">{{ error }}</p>
            <p v-if="colorError?.id === row.id" class="event-card-error" role="alert">{{ colorError.message }}</p>
          </ElCard>
          <ElButton class="events-add" native-type="button" :disabled="disabled" @click="add(group.key)"><AppIcon name="settings-event-add" /><span>新增事件</span></ElButton>
        </div>
      </ElTabPane>
    </ElTabs>
    <p v-if="loaded" class="events-edit-hint">双击事件名称编辑</p>
    <AppDialog v-if="deleting" title="删除事件" :message="`确定删除「${deleting.name}」吗？`" @close="deleting = null">
      <template #footer>
        <ElButton native-type="button" class="client-button" @click="deleting = null">取消</ElButton>
        <ElButton native-type="button" type="danger" class="client-button danger" @click="remove">删除</ElButton>
      </template>
    </AppDialog>
  </section>
</template>

<style scoped>
.system-events { display: flex; flex: 1 0 auto; flex-direction: column; min-width: 0; }
.events-conflict { display: flex; align-items: center; flex-wrap: wrap; gap: var(--eeg-space-8); margin-bottom: var(--eeg-space-12); color: var(--eeg-color-text); }
.events-error { color: var(--eeg-color-error); font-size: var(--eeg-font-body-size); }
.event-category-tabs { --settings-detail-tab-height: calc(var(--eeg-control-large) + 2px); }
.event-category-tabs :deep(.el-tabs__nav-wrap) { margin-block-end: 0; }
.event-category-tabs :deep(.el-tabs__nav) { gap: var(--eeg-space-8); }
.event-category-tabs :deep(.el-tabs__active-bar) { display: none; }
.event-category-tabs :deep(.el-tabs__item.is-active) { box-shadow: inset 0 -2px currentColor; }
.event-category-tabs :deep(.el-tabs__content) { overflow: visible; }
.event-card-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, var(--eeg-settings-event-card-min-width)), 1fr)); gap: var(--eeg-space-12); }
.event-card.el-card, .events-add.el-button {
  --event-card-border-width: 1px;
  min-width: 0;
  min-height: calc(var(--eeg-space-112) + var(--eeg-space-8));
  border: var(--event-card-border-width) solid var(--eeg-color-brand-100);
  border-radius: var(--eeg-settings-event-card-radius);
  box-shadow: var(--eeg-settings-event-card-shadow);
}
.event-card.el-card {
  --event-ink: var(--eeg-color-surface);
  display: flex; flex-direction: column; color: var(--event-ink); background: var(--event-color);
}
.event-card-light.el-card { --event-ink: var(--eeg-color-text); }
.event-card :deep(.el-card__body) { flex: 1; min-width: 0; padding: calc(var(--eeg-space-12) - var(--event-card-border-width)); display: flex; flex-direction: column; gap: var(--eeg-space-16); }
.event-card-actions { display: flex; justify-content: flex-end; gap: var(--eeg-space-8); }
.event-palette { display: grid; position: relative; }
.event-palette :deep(.el-color-picker) { width: var(--eeg-space-28); height: var(--eeg-space-28); }
.event-palette > .app-icon { position: absolute; inset: 0; margin: auto; pointer-events: none; }
.event-palette :deep(.el-color-picker__color) { visibility: hidden; }
.event-palette :deep(.el-color-picker__trigger), .event-card-delete.el-button {
  width: var(--eeg-space-28); height: var(--eeg-space-28); padding: 0; margin: 0; border: 0; color: var(--eeg-color-surface);
  background: rgb(0 0 0 / 20%);
}
.event-palette :deep(.el-color-picker__trigger) { border-radius: var(--eeg-radius-panel); }
.event-card-delete.el-button { border-radius: var(--eeg-radius-icon); }
.event-card-light :deep(.el-color-picker__trigger), .event-card-light .event-card-delete.el-button { background: rgb(0 0 0 / 56%); }
.event-palette :deep(.el-color-picker:not(.is-disabled) .el-color-picker__trigger:hover), .event-card-delete.el-button:hover:not(:disabled) { background: rgb(0 0 0 / 65%); }
.event-palette > .app-icon { color: var(--eeg-color-surface); }
.event-card-actions .app-icon { width: var(--eeg-icon-default); height: var(--eeg-icon-default); }
.event-card-content { margin-top: auto; min-width: 0; }
.event-name {
  display: block; max-width: 100%; padding: 0; border: 0; border-radius: var(--eeg-radius-small);
  background: transparent; color: inherit; font: inherit; font-size: var(--eeg-font-body-size);
  line-height: var(--eeg-font-section-line); font-weight: 700; cursor: text; text-align: start;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.event-name:hover:not(:disabled) { text-decoration: underline; }
.event-name:focus-visible, .event-palette :deep(.el-color-picker:focus-visible), .event-card-delete:focus-visible { outline: 2px solid var(--event-ink); outline-offset: 1px; }
.event-code { margin-top: var(--eeg-space-4); color: rgb(255 255 255 / 80%); font-size: var(--eeg-font-body-size); line-height: var(--eeg-font-section-line); overflow-wrap: anywhere; }
.event-card-light .event-code { color: inherit; }
.event-card-error { margin: 0; padding: var(--eeg-space-4); border-radius: var(--eeg-radius-small); color: var(--eeg-color-error); background: var(--eeg-color-surface); font-size: var(--eeg-font-body-size); }
.events-add.el-button {
  margin: 0; height: auto; color: var(--eeg-settings-detail-text); background: var(--eeg-color-dialog-message);
  font-size: var(--eeg-font-body-size); font-weight: 400; line-height: var(--eeg-font-caption-line);
}
.events-add.el-button:hover:not(:disabled) { color: var(--eeg-color-primary-text); background: var(--eeg-color-selected); }
.events-add.el-button:disabled { opacity: .6; }
.events-add > :deep(span) { display: grid; gap: var(--eeg-space-4); justify-items: center; }
.events-add .app-icon { width: var(--eeg-space-32); height: var(--eeg-space-32); }
.events-edit-hint { margin: auto 0 0; padding-block-start: var(--eeg-space-16); color: var(--eeg-settings-detail-text); font-size: var(--eeg-font-body-size); line-height: var(--eeg-font-caption-line); }
</style>

<style>
/* The picker teleports its built-in small button; use the standard button tokens. */
.events-color-picker .el-button {
  height: var(--eeg-control-large);
  padding: 0 var(--eeg-space-panel);
  border-radius: var(--eeg-radius-small);
  font-size: var(--eeg-font-body-size);
  line-height: var(--eeg-font-body-line);
  color: var(--eeg-color-text);
  background: var(--eeg-color-surface);
  border-color: var(--eeg-color-border);
}
.events-color-picker .el-button:hover:not(:disabled) {
  background: var(--eeg-color-selected);
  border-color: var(--eeg-color-divider);
}
</style>
