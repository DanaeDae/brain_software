<script setup lang="ts">
import AppInput from '../components/common/AppInput.vue'
import AppButton from '../components/common/AppButton.vue'
import AppDialog from '../components/common/AppDialog.vue'
import EegWaveform from '../components/busi/acquisition/EegWaveform.vue'
import { computed, defineComponent, h, onErrorCaptured, ref, shallowRef, watch } from 'vue'
import type { Component } from 'vue'
import { componentGroups, isCatalogComponent } from './catalog'
import type { PlaybackDisplay } from '../waveform/playback'
import {
  electrode3DComponent, electrode3DPresets, exampleParams, previewDescriptor,
  spectralPdfPreviewComponent, spectrogramCanvasComponent, waveformMeasurementOverlayComponent,
} from './examples'

const modules = import.meta.glob(['../components/{common,busi}/**/*.vue', '!../components/**/parts/**/*.vue'])
const names = Object.keys(modules).map(path => path.replace('../components/', '')).filter(isCatalogComponent).sort()
const search = ref('')
const groups = computed(() => {
  const query = search.value.trim().toLowerCase()
  return componentGroups.map(group => ({
    ...group,
    names: names.filter(name => name.startsWith(`${group.directory}/`) && name.toLowerCase().includes(query)),
  })).filter(group => group.names.length > 0)
})
const selected = ref('common/AppDateInput.vue')
const componentName = (path: string) => path.split('/').at(-1)?.slice(0, -4)
const source = ref('')
const original = ref('')
const version = ref('')
const message = ref('')
const params = ref('{}')
const component = shallowRef<Component | null>(null)
const previewError = ref('')
const previewKey = ref(0)
const previewOpen = ref(true)
function previewProps() {
  try {
    const value: unknown = JSON.parse(params.value)
    if (!value || typeof value !== 'object' || Array.isArray(value)) return null
    const props = value as Record<string, unknown>
    if (selected.value === spectralPdfPreviewComponent) {
      if (typeof props.bytes !== 'string') return null
      props.bytes = Uint8Array.from(atob(props.bytes), character => character.charCodeAt(0))
    }
    return props
  } catch { return null }
}
// The PDF worker can transfer its byte buffer. A remount gets a fresh copy.
const preview = computed(() => ({ key: previewKey.value, props: previewProps() }))
const measurement = computed(() => {
  const props = preview.value.props
  if (selected.value !== waveformMeasurementOverlayComponent || !props?.display) return null
  return {
    display: props.display as PlaybackDisplay,
    descriptor: {
      ...previewDescriptor,
      sample_rate_hz: typeof props.sampleRate === 'number' ? props.sampleRate : previewDescriptor.sample_rate_hz,
    },
  }
})
const pendingSelection = ref('')
const saving = ref(false)
const loading = ref(false)
let selectionGeneration = 0
const dirty = computed(() => source.value !== original.value)
const Boundary = defineComponent({ setup(_, { slots }) { onErrorCaptured(error => { previewError.value = error.message; return false }); return () => previewError.value ? h('p', { class: 'notice', role: 'alert' }, '预览无法显示，请检查组件参数和依赖。') : slots.default?.() } })
function select(name: string) {
  if (pendingSelection.value) return
  if (dirty.value) {
    pendingSelection.value = name
    return
  }
  void loadComponent(name)
}
function discardAndSelect() {
  const name = pendingSelection.value
  pendingSelection.value = ''
  void loadComponent(name)
}
async function loadComponent(name: string) {
  const generation = ++selectionGeneration
  loading.value = true
  selected.value = name
  source.value = ''; original.value = ''; version.value = ''; component.value = null; previewError.value = ''; message.value = ''; params.value = exampleParams(name); previewOpen.value = true
  const url = `/__component-lab/source?path=${encodeURIComponent(name)}`
  try {
    const response = await fetch(url)
    const data = await response.json() as { source?: string; version?: string; error?: string }
    if (!response.ok) throw new Error(data.error)
    if (selectionGeneration !== generation) return
    source.value = data.source || ''; original.value = source.value; version.value = data.version || ''
    try {
      const module = await modules[`../components/${name}`]!()
      if (selectionGeneration !== generation) return
      component.value = (module as { default: Component }).default
      resetPreview()
    } catch { if (selectionGeneration === generation) message.value = '源码已加载，但预览无法编译；请修复源码后保存。' }
  } catch { if (selectionGeneration === generation) message.value = '组件加载失败，请检查源码后重试。' }
  finally { if (selectionGeneration === generation) loading.value = false }
}
async function save() {
  if (saving.value) return
  saving.value = true
  const generation = selectionGeneration
  const name = selected.value
  const submitted = source.value
  try {
    const response = await fetch(`/__component-lab/source?path=${encodeURIComponent(name)}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ source: submitted, version: version.value }) })
    const result = await response.json() as { version?: string; error?: string }
    if (!response.ok) throw new Error(result.error)
    if (selectionGeneration !== generation) return
    original.value = submitted; version.value = result.version || ''; message.value = '已保存，预览将随源码更新。'
  } catch (error) { if (selectionGeneration === generation) message.value = error instanceof Error ? error.message : '保存失败，请重试。' }
  finally { saving.value = false }
}
function resetPreview() { previewError.value = ''; previewOpen.value = true; previewKey.value++ }
function closePreview() { previewOpen.value = false }
watch(params, resetPreview)
window.addEventListener('beforeunload', event => { if (dirty.value) event.preventDefault() })
void select(selected.value)
</script>

<template>
  <div class="lab">
    <header class="lab-header"><div><h1>组件工作台</h1><p>集中查看、修改和调试公共组件</p></div><span>本地开发</span></header>
    <div class="lab-layout">
      <aside class="sidebar">
        <div class="sidebar-head">
          <h2>组件目录 <small>{{ names.length }}</small></h2>
          <AppInput v-model="search" placeholder="搜索组件" aria-label="搜索组件" />
        </div>
        <nav aria-label="组件目录">
          <section v-for="group in groups" :key="group.directory" class="component-group" :aria-labelledby="`lab-group-${group.directory}`">
            <h3 :id="`lab-group-${group.directory}`">{{ group.label }}</h3>
            <ElTooltip v-for="name in group.names" :key="name" :content="name" :trigger="['hover', 'focus']"
              :trigger-keys="[]" placement="bottom" popper-class="button-tooltip" :show-after="0">
              <ElButton native-type="button" :class="{ selected: selected === name }"
                :aria-current="selected === name ? 'true' : undefined" @click="select(name)">
                <strong>{{ componentName(name) }}</strong>
                <small>{{ name }}</small>
              </ElButton>
            </ElTooltip>
          </section>
          <p v-if="!groups.length" class="empty">没有找到匹配的组件</p>
        </nav>
      </aside>
      <main class="workspace"><div class="workspace-heading"><div><h2>{{ componentName(selected) }}</h2><p>frontend/src/components/{{ selected }}</p></div><ElButton native-type="button" class="primary" :disabled="!dirty || saving || loading" :loading="saving" @click="save">保存源码</ElButton></div><p v-if="message" class="message" role="status">{{ message }}</p>
        <section class="preview-section">
          <div class="section-heading">
            <div><h3>实时预览</h3><p>已填入示例参数，可直接调整并预览。保存源码后自动更新。</p></div>
            <ElButton native-type="button" @click="resetPreview">重置预览</ElButton>
          </div>
          <div v-if="selected === electrode3DComponent" class="preview-presets" role="group" aria-label="电极帽预览示例">
            <ElButton v-for="preset in electrode3DPresets" :key="preset.label" native-type="button" @click="params = JSON.stringify(preset.props, null, 2)">{{ preset.label }}</ElButton>
          </div>
          <div class="stage">
            <Boundary :key="preview.key">
              <div v-if="component && preview.props && previewOpen"
                :class="{ 'measurement-preview': measurement, 'eeg-analysis-graphic': selected === spectrogramCanvasComponent }">
                <EegWaveform v-if="measurement" :playback="measurement.display" :descriptor="measurement.descriptor"
                  :channel-names="preview.props.channelNames as string[]" point-measurement-disabled />
                <component :is="component" v-bind="preview.props" @close="closePreview">
                  <template v-if="selected === 'common/AppButton.vue'" #default>示例按钮</template>
                  <template v-else-if="selected === 'common/AppTable.vue'" #default>
                    <ElTableColumn prop="id" label="编号" /><ElTableColumn prop="name" label="姓名" /><ElTableColumn prop="birth_date" label="出生日期" />
                  </template>
                  <template v-if="selected === 'common/AppDialog.vue'" #content>这里是弹窗内容。</template>
                  <template v-if="selected === 'busi/workstation/WorkstationHeader.vue'" #leading><span>工作站 / 检查</span></template>
                </component>
              </div>
              <div v-if="!previewOpen"><p>预览已关闭。</p><ElButton native-type="button" @click="resetPreview">重新打开预览</ElButton></div>
            </Boundary>
            <p v-if="!preview.props" class="notice">请检查 JSON 对象和预览参数。</p>
          </div>
          <label for="lab-props">预览参数
            <span v-if="selected === spectralPdfPreviewComponent">bytes 使用 Base64 字符串</span>
            <span v-else>{{ params === '{}' ? '此组件无需传入参数' : 'JSON 对象' }}</span>
          </label>
          <AppInput type="textarea" id="lab-props" v-model="params" spellcheck="false" :rows="3" />
        </section>
        <section class="editor-section"><div class="section-heading"><div><h3>组件源码</h3><p>修改后保存到组件文件，业务中引用该组件的页面也会使用更新后的代码。</p></div><span v-if="dirty">未保存</span></div><AppInput type="textarea" v-model="source" :disabled="loading" aria-label="组件源码" spellcheck="false" class="editor" /></section>
      </main>
    </div>
  </div>
  <AppDialog v-if="pendingSelection" title="放弃未保存的源码" width="var(--eeg-dialog-confirmation)"
    message="当前源码尚未保存，切换组件将丢弃修改。继续吗？" @close="pendingSelection = ''">
    <template #footer>
      <AppButton native-type="button" @click="pendingSelection = ''">继续编辑</AppButton>
      <AppButton native-type="button" type="danger" @click="discardAndSelect">放弃修改并切换</AppButton>
    </template>
  </AppDialog>
</template>
<style scoped>
.preview-presets { display: flex; flex-wrap: wrap; gap: var(--eeg-space-8); margin-top: var(--eeg-space-12); }
.measurement-preview { position: relative; width: max-content; }
.lab { min-height: 100vh; background: var(--eeg-color-workspace); color: var(--eeg-color-text); }
.lab-header { display:flex; justify-content:space-between; align-items:center; gap:var(--eeg-space-16); padding:var(--eeg-space-16) var(--eeg-space-24); background:var(--eeg-color-surface); border-bottom:1px solid var(--eeg-color-divider); }
h1,h2,h3,p { margin:0; } h1 { font-size:var(--eeg-font-size-20); } h2 { font-size:var(--eeg-font-size-16); } h3 { font-size:var(--eeg-font-size-16); } p, small, .lab-header span { color:var(--eeg-color-secondary); } .lab-header p { margin-top:var(--eeg-space-4); }
.lab-layout { display:grid; grid-template-columns:260px minmax(0,1fr); min-height:calc(100vh - 81px); }.sidebar { background:var(--eeg-color-surface); border-right:1px solid var(--eeg-color-divider); }.sidebar-head { padding:var(--eeg-space-20) var(--eeg-space-16); }.sidebar-head h2 { margin-bottom:var(--eeg-space-12); }.sidebar-head small { font-weight:400; }.sidebar :deep(.el-input__wrapper) { width:100%; padding:var(--eeg-space-8) var(--eeg-space-12); border:1px solid var(--eeg-color-border); border-radius:var(--eeg-radius-panel); } nav { max-height:calc(100vh - 200px); overflow:auto; padding:0 var(--eeg-space-8) var(--eeg-space-16); }
.component-group + .component-group { margin-top: var(--eeg-space-16); }
.component-group h3 {
  padding: 0 var(--eeg-space-8) var(--eeg-space-4);
  color: var(--eeg-color-secondary);
  font-size: var(--eeg-font-body-size);
}
.component-group .el-button {
  display: block;
  width: 100%;
  height: auto;
  margin: 0;
  padding: var(--eeg-space-8);
  border: 0;
  border-radius: var(--eeg-radius-panel);
  background: transparent;
  color: var(--eeg-color-text);
  text-align: left;
  line-height: var(--eeg-font-body-line);
}
.component-group .el-button:hover, .component-group .el-button.selected { background: var(--eeg-color-selected); }
.component-group :deep(.el-button > span) { display: block; }
.component-group strong, .component-group small { display: block; overflow: hidden; text-overflow: ellipsis; }
.component-group small { font-size: var(--eeg-font-body-size); }
.empty { padding:var(--eeg-space-12); }
.workspace { min-width:0; padding:var(--eeg-space-24); }.workspace-heading,.section-heading { display:flex; justify-content:space-between; align-items:center; gap:var(--eeg-space-16); }.workspace-heading p,.section-heading p { margin-top:var(--eeg-space-4); overflow-wrap:anywhere; }.workspace-heading { margin-bottom:var(--eeg-space-20); } .el-button { border:1px solid var(--eeg-color-border); border-radius:var(--eeg-radius-panel); background:var(--eeg-color-surface); color:var(--eeg-color-text); padding:var(--eeg-space-8) var(--eeg-space-12); } .el-button.primary { background:var(--eeg-color-primary); border-color:var(--eeg-color-primary); color:white; white-space:nowrap; } .el-button:disabled { opacity:.5; }.message { margin-bottom:var(--eeg-space-12); }.preview-section,.editor-section { background:var(--eeg-color-surface); border:1px solid var(--eeg-color-divider); border-radius:var(--eeg-radius-panel); padding:var(--eeg-space-20); margin-bottom:var(--eeg-space-16); }.stage :deep(.app-table) { height: 240px; } .stage { min-height:160px; margin:var(--eeg-space-16) 0; padding:var(--eeg-space-24); border:1px dashed var(--eeg-color-divider); overflow:auto; }.notice { color:var(--eeg-color-secondary); } label { display:block; font-weight:600; margin-bottom:var(--eeg-space-8); } label span { font-weight:400; color:var(--eeg-color-secondary); } :deep(.el-textarea__inner) { display:block; width:100%; resize:vertical; border:1px solid var(--eeg-color-border); border-radius:var(--eeg-radius-panel); padding:var(--eeg-space-12); font:14px/1.5 Consolas,monospace; color:var(--eeg-color-text); } .editor :deep(.el-textarea__inner) { min-height:420px; margin-top:var(--eeg-space-16); } :deep(.el-textarea__inner:focus-visible) { outline:2px solid var(--eeg-color-primary); outline-offset:2px; }
@media(max-width:700px) { .lab-layout { display:block; }.sidebar { border-right:0; border-bottom:1px solid var(--eeg-color-divider); } nav { max-height:200px; }.workspace { padding:var(--eeg-space-16); }.section-heading { align-items:flex-start; flex-wrap:wrap; } }
</style>
