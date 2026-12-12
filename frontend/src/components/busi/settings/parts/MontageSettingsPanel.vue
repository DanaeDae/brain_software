<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { Edit } from '@element-plus/icons-vue'
import { ElCard } from 'element-plus'
import 'element-plus/es/components/card/style/css'
import { ApiError } from '../../../../api/client'
import { deleteMontageScheme, getMontageSchemes, saveMontageScheme } from '../../../../api/settings'
import type { EegChannelCount } from '../../../../data/eegElectrodes'
import { productProfile } from '../../../../data/productProfile'
import { randomUUID } from '../../../../platform/uuid.js'
import { activeMontageFor, restoreActiveMontages, setActiveMontage } from '../../../../stores/montage'
import type { MontageInput, MontageScheme } from '../../../../types/settings'
import { createDefaultMontage, DEFAULT_MONTAGE_ID, DEFAULT_MONTAGE_NAME } from '../../../../waveform/montage'
import AppButton from '../../../common/AppButton.vue'
import AppDialog from '../../../common/AppDialog.vue'
import AppIcon from '../../../common/AppIcon.vue'
import { showRequestFailure } from '../../../../app/requestFeedback'
import { AppMessage } from '../../../common/AppMessage'
import MontageSchemeEditor from './MontageSchemeEditor.vue'

const props = defineProps<{ blocked: boolean }>()
const emit = defineEmits<{ busy: [boolean] }>()

const DUPLICATE_NAME_ERROR = '方案名称重复，请更换'
const showChannelTabs = productProfile.specification === 'full'
const count = ref(productProfile.channel_counts[0])
const schemes = ref<MontageScheme[]>([])
const loaded = ref(false)
const loading = ref(false)
const saving = ref(false)
const editor = ref<{ id: string; count: EegChannelCount; existing?: MontageScheme; copyId?: string }>()
const pendingDelete = ref<MontageScheme>()
let disposed = false

const builtin = computed(() => createDefaultMontage(count.value))
const group = computed(() => [builtin.value, ...schemes.value.filter(scheme => scheme.channel_count === count.value)])
const history = computed(() => [{ ...builtin.value, name: schemeTitle(builtin.value) }, ...group.value.slice(1)])
const selection = computed(() => {
  const active = activeMontageFor(count.value)
  return group.value.find(scheme => scheme.id === active?.id) ?? builtin.value
})
const overlayOpen = computed(() => !!editor.value || !!pendingDelete.value)
const disabled = computed(() => props.blocked || overlayOpen.value || loading.value)

watch(overlayOpen, value => emit('busy', value), { flush: 'sync' })
onMounted(() => { void load() })
onUnmounted(() => {
  disposed = true
  if (overlayOpen.value) emit('busy', false)
})

async function load() {
  if (loading.value) return
  loading.value = true
  try {
    const results = await getMontageSchemes()
    if (disposed) return
    schemes.value = results
    restoreActiveMontages(results)
    loaded.value = true
  } catch (error) {
    if (disposed) return
    const message = error instanceof ApiError && error.status === 404
      ? '导联设置暂不可用，请重启或更新工作站后重试。'
      : error instanceof Error ? error.message : '导联方案读取失败，请重试。'
    showRequestFailure(error, message)
  } finally {
    loading.value = false
  }
}

function selectScheme(id: string | number | boolean | undefined) {
  if (disabled.value) return
  const scheme = group.value.find(item => item.id === id)
  if (scheme) setActiveMontage(scheme)
}

function schemeTitle(scheme: MontageScheme) {
  return scheme.id === DEFAULT_MONTAGE_ID ? `${scheme.channel_count} 通道默认方案` : scheme.name
}

function referenceLabel(scheme: MontageScheme) {
  if (scheme.reference_mode === 'custom') return scheme.custom_reference
  return scheme.reference_mode === 'average' ? '平均参考' : '同侧耳电极参考导联'
}

function openEditor(existing?: MontageScheme) {
  if (disabled.value) return
  editor.value = { id: existing?.id ?? randomUUID(), count: count.value, existing }
}

async function save(input: MontageInput, asCopy: boolean) {
  const current = editor.value
  if (!current || saving.value) return
  if (input.name === DEFAULT_MONTAGE_NAME ||
    schemes.value.some(scheme => (asCopy || scheme.id !== current.id) && scheme.name === input.name)) {
    AppMessage('error', DUPLICATE_NAME_ERROR)
    return
  }
  saving.value = true
  try {
    const id = asCopy ? (current.copyId ??= randomUUID()) : current.id
    const saved = await saveMontageScheme(id, input)
    if (disposed) return
    const index = schemes.value.findIndex(scheme => scheme.id === saved.id)
    if (index < 0) schemes.value.push(saved)
    else schemes.value[index] = saved
    if (activeMontageFor(saved.channel_count)?.id === saved.id) setActiveMontage(saved)
    editor.value = undefined
    AppMessage('success', '导联方案已保存')
  } catch (error) {
    if (!disposed) showRequestFailure(error, error instanceof Error ? error.message : '导联方案未能保存，请重试。')
  } finally {
    saving.value = false
  }
}

function confirmDelete(scheme: MontageScheme) {
  if (disabled.value) return
  pendingDelete.value = scheme
}

async function remove() {
  const scheme = pendingDelete.value
  if (!scheme || saving.value) return
  saving.value = true
  try {
    await deleteMontageScheme(scheme.id, scheme.version)
    if (disposed) return
    schemes.value = schemes.value.filter(item => item.id !== scheme.id)
    if (activeMontageFor(scheme.channel_count)?.id === scheme.id) {
      setActiveMontage(createDefaultMontage(scheme.channel_count))
    }
    pendingDelete.value = undefined
    AppMessage('success', '导联方案已删除')
  } catch (error) {
    if (!disposed) showRequestFailure(error, error instanceof Error ? error.message : '导联方案未能删除，请重试。')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <section class="montage-settings" aria-label="导联方案配置" :aria-busy="loading || saving">
    <p v-if="loading" role="status" class="settings-hint">正在读取导联方案…</p>
    <ElTabs v-if="loaded" v-model="count" class="settings-detail-tabs montage-tabs"
      :class="{ 'montage-tabs--fixed': !showChannelTabs }" aria-label="导联通道">
      <ElTabPane v-for="size in productProfile.channel_counts" :key="size" :name="size" :label="`${size} 通道`" :disabled="disabled">
        <ElRadioGroup v-if="size === count" :model-value="selection.id" class="montage-card-grid" aria-label="导联方案"
          :disabled="disabled" @update:model-value="selectScheme">
          <ElCard v-for="scheme in group" :key="scheme.id" class="montage-card" shadow="never"
            :class="{ 'is-selected': scheme.id === selection.id }">
            <ElRadio :value="scheme.id" class="montage-card-choice">
              <span class="montage-card-icon" aria-hidden="true">
                <AppIcon name="settings-nav-montage" />
                <span class="montage-card-count">{{ scheme.channel_count }}</span>
              </span>
              <span class="montage-card-description">
                <span class="montage-card-name" :title="schemeTitle(scheme)">{{ schemeTitle(scheme) }}</span>
                <span class="montage-card-reference" :title="referenceLabel(scheme) ?? undefined">{{ referenceLabel(scheme) }}</span>
              </span>
            </ElRadio>
            <div class="montage-card-footer">
              <span v-if="scheme.id === DEFAULT_MONTAGE_ID" class="montage-card-badge">内置方案</span>
              <template v-else>
                <AppButton native-type="button" text :disabled="disabled" :aria-label="`编辑 ${scheme.name}`" @click="openEditor(scheme)">
                  <Edit class="app-icon" aria-hidden="true" />
                </AppButton>
                <AppButton native-type="button" text :disabled="disabled" :aria-label="`删除 ${scheme.name}`" @click="confirmDelete(scheme)">
                  <AppIcon name="settings-event-delete" />
                </AppButton>
              </template>
            </div>
          </ElCard>
          <AppButton class="montage-add" native-type="button" :disabled="disabled" @click="openEditor()">
            <AppIcon name="settings-event-add" /><span>新增方案</span>
          </AppButton>
        </ElRadioGroup>
      </ElTabPane>
    </ElTabs>

    <MontageSchemeEditor v-if="editor" :count="editor.count" :existing="editor.existing" :history="history"
      :saving="saving" @close="editor = undefined" @save="save" />
    <AppDialog v-if="pendingDelete" title="删除导联方案" :message="`确定删除「${pendingDelete.name}」吗？`"
      :busy="saving" @close="pendingDelete = undefined">
      <template #footer>
        <AppButton appearance="outline" native-type="button" :disabled="saving" @click="pendingDelete = undefined">取消</AppButton>
        <AppButton native-type="button" type="danger" class="danger" :loading="saving" @click="remove">删除</AppButton>
      </template>
    </AppDialog>
  </section>
</template>

<style scoped>
.montage-settings { container-type: inline-size; }
.montage-tabs { --settings-detail-tab-height: calc(var(--eeg-control-large) + 2px); }
.montage-tabs--fixed > :deep(.el-tabs__header) { display: none; }
.montage-tabs :deep(.el-tabs__nav-wrap) { margin-block-end: 0; }
.montage-tabs :deep(.el-tabs__nav) { gap: var(--eeg-space-8); }
.montage-tabs :deep(.el-tabs__item) { padding-block-end: var(--eeg-space-12); }
.montage-tabs :deep(.el-tabs__active-bar) { display: none; }
.montage-tabs :deep(.el-tabs__item.is-active) { box-shadow: inset 0 -2px currentColor; }
.montage-tabs :deep(.el-tabs__content) { overflow: visible; }
.montage-card-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--eeg-space-12);
}
.montage-card.el-card, .montage-add.el-button {
  min-width: 0;
  min-height: calc(var(--eeg-space-112) + 2px);
  border: 1px solid var(--eeg-color-brand-100);
}
.montage-card.el-card {
  position: relative;
  border-radius: var(--eeg-radius-control);
  background: var(--eeg-color-surface);
}
.montage-card.el-card.is-selected {
  border-color: var(--eeg-color-brand-500);
  border-radius: var(--eeg-radius-dialog);
  background: var(--eeg-color-brand-50);
  box-shadow: 0 1px 2px rgb(16 24 40 / 6%), 0 1px 3px rgb(16 24 40 / 10%);
}
.montage-card-choice.el-radio {
  position: absolute;
  inset: 0;
  margin: 0;
  height: auto;
  padding: var(--eeg-space-16);
  flex-direction: row-reverse;
  align-items: flex-start;
  gap: var(--eeg-space-8);
}
.montage-card-choice :deep(.el-radio__label) {
  display: flex;
  flex: 1;
  min-width: 0;
  gap: var(--eeg-space-12);
  padding: 0;
}
.montage-card-choice :deep(.el-radio__inner) {
  width: var(--eeg-font-size-18);
  height: var(--eeg-font-size-18);
  border-color: var(--eeg-color-text-placeholder);
  border-radius: var(--eeg-radius-small);
  background: var(--eeg-color-disabled-bg);
}
.montage-card-choice :deep(.el-radio__input.is-checked .el-radio__inner) {
  width: var(--eeg-icon-default);
  height: var(--eeg-icon-default);
  border-color: var(--eeg-color-brand-500);
  background: var(--eeg-color-brand-500);
}
.montage-card-choice :deep(.el-radio__input.is-checked .el-radio__inner::after) {
  width: 8px;
  height: 4px;
  border: solid var(--eeg-color-inverse);
  border-width: 0 0 2px 2px;
  border-radius: 0;
  background: transparent;
  transform: translate(-50%, -65%) rotate(-45deg);
}
.montage-card-choice :deep(.el-radio__original:focus-visible + .el-radio__inner) {
  outline: 2px solid var(--eeg-color-brand-500);
  outline-offset: 2px;
}
.montage-card-icon {
  position: relative;
  display: grid;
  place-items: center;
  flex: none;
  width: var(--eeg-space-32);
  height: var(--eeg-space-32);
  border-radius: var(--eeg-radius-control);
  background: linear-gradient(148deg, var(--eeg-color-brand-700), #62A9FF);
}
.montage-card-icon .app-icon {
  width: var(--eeg-icon-default);
  height: var(--eeg-icon-default);
  filter: brightness(0) invert(1);
}
.montage-card-count {
  position: absolute;
  inset-inline-end: -4px;
  inset-block-end: -2px;
  display: grid;
  place-items: center;
  width: var(--eeg-icon-small);
  height: var(--eeg-icon-small);
  border: 1px solid var(--eeg-color-inverse);
  border-radius: 50%;
  background: #7DAAF8;
  color: var(--eeg-color-inverse);
  box-shadow: 0 1px 4px rgb(51 112 255 / 30%);
  font-size: var(--eeg-font-caption-size);
  line-height: 1;
  font-variant-numeric: tabular-nums;
}
.montage-card-description {
  display: grid;
  gap: calc(var(--eeg-space-12) / 2);
  min-width: 0;
}
.montage-card-name, .montage-card-reference {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.montage-card-name {
  color: var(--eeg-color-text-strong);
  font-size: var(--eeg-font-section-size);
  font-weight: 700;
  line-height: var(--eeg-font-section-line);
}
.montage-card-reference {
  color: var(--eeg-color-text-muted);
  font-size: var(--eeg-font-body-size);
  line-height: var(--eeg-font-caption-line);
}
.montage-card-footer {
  position: absolute;
  inset-inline-end: calc(var(--eeg-space-16) - 1px);
  inset-block-end: var(--eeg-space-8);
  display: flex;
  align-items: center;
  gap: var(--eeg-space-4);
}
.montage-card-badge {
  padding: calc(var(--eeg-space-4) / 2) calc(var(--eeg-space-12) / 2);
  border-radius: var(--eeg-radius-icon);
  background: color-mix(in srgb, var(--eeg-color-brand-500) 9%, transparent);
  color: var(--eeg-settings-detail-text);
  font-size: var(--eeg-font-caption-size);
  line-height: var(--eeg-font-size-18);
  pointer-events: none;
}
.montage-card-footer .el-button {
  --el-button-text-color: var(--eeg-color-text-muted);
  width: var(--eeg-space-24);
  height: var(--eeg-space-24);
  margin: 0;
  padding: 0;
}
.montage-card-footer .app-icon {
  width: var(--eeg-icon-small);
  height: var(--eeg-icon-small);
}
.montage-add.el-button {
  height: auto;
  margin: 0;
  padding: var(--eeg-space-16);
  border-radius: var(--eeg-settings-event-card-radius);
  background: var(--eeg-color-dialog-message);
  color: var(--eeg-settings-detail-text);
  box-shadow: var(--eeg-settings-event-card-shadow);
  font-size: var(--eeg-font-body-size);
  font-weight: 400;
  line-height: var(--eeg-font-caption-line);
}
.montage-add.el-button:hover:not(:disabled) {
  border-color: var(--eeg-color-brand-500);
  background: var(--eeg-color-brand-50);
}
.montage-add.el-button:disabled { opacity: .6; }
.montage-add > :deep(span) {
  display: grid;
  justify-items: center;
  gap: var(--eeg-space-4);
  padding-block-start: var(--eeg-space-8);
}
.montage-add .app-icon { width: var(--eeg-space-32); height: var(--eeg-space-32); }
@container (max-width: 40rem) {
  .montage-card-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@container (max-width: 28rem) {
  .montage-card-grid { grid-template-columns: minmax(0, 1fr); }
}
</style>
