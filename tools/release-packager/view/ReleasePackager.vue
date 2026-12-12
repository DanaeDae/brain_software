<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { ElAlert, ElOption, ElProgress } from 'element-plus'
import 'element-plus/es/components/alert/style/css'
import 'element-plus/es/components/progress/style/css'
import AppButton from '../../../frontend/src/components/common/AppButton.vue'
import AppInput from '../../../frontend/src/components/common/AppInput.vue'
import AppSelect from '../../../frontend/src/components/common/AppSelect.vue'
import { defaultArtifactStem, validateArtifactStem } from '../../../scripts/install-artifact.mjs'

type Target = 'win32' | 'darwin'
type Project = {
  directory: string; version: string; history: { version: string; changes: string[] }[]
  productSpec: string; productSpecs: string[]; supportsProductSpecs: boolean
}
type Branch = { ref: string; label: string }
type ProjectChoice = Project & { branch?: Branch; branches: Branch[]; head?: string }
type BuildOptions = { productSpec: string; artifactName?: string }
const stages = {
  source: { label: '准备分支和构建依赖', percentage: 0 },
  prepare: { label: '检查发布配置', percentage: 0 },
  build: { label: '构建工作站', percentage: 20 },
  frontend: { label: '构建前端', percentage: 20 },
  backend: { label: '打包后端', percentage: 40 },
  installer: { label: '生成安装包', percentage: 60 },
  verify: { label: '检查输出文件', percentage: 80 },
  done: { label: '打包完成', percentage: 100 },
}
type BuildStage = keyof typeof stages
type Update = { log?: string; stage?: Exclude<BuildStage, 'done'>; finished?: boolean; success?: boolean; message?: string }
type Bridge = {
  state(): Promise<{ projects: ProjectChoice[]; platform: string; outputDirectory: string }>
  chooseProject(): Promise<ProjectChoice | null>
  chooseBranch(directory: string, ref: string): Promise<Project>
  chooseOutput(): Promise<string | null>
  start(directory: string, ref: string, target: Target, options: BuildOptions): Promise<{ started?: true; message?: string }>
  openOutput(): Promise<void>
  onUpdate(callback: (update: Update) => void): () => void
}
const api = (window as Window & { packager: Bridge }).packager
const project = ref<Project>()
const branches = ref<Branch[]>([])
const head = ref('')
const workingTree = 'working-tree'
const branchRef = ref(workingTree)
const selectingSource = ref(true)
const output = ref('')
const platform = ref('')
const target = ref<Target>('win32')
const busy = ref(false)
const buildStage = ref<BuildStage>()
const progress = computed(() => buildStage.value ? stages[buildStage.value] : null)
const progressPanel = ref<HTMLElement>()
const message = ref('')
const tone = ref<'info' | 'error' | 'success' | 'warning'>('info')
const log = ref('')
const logPanel = ref<HTMLPreElement>()
const productSpec = ref('full')
const artifactOverride = ref<string>()
const artifactName = computed(() => project.value
  ? artifactOverride.value ?? defaultArtifactStem(productSpec.value, project.value.version)
  : '')
const notes = computed(() => project.value?.history.find(entry => entry.version === project.value?.version)?.changes ?? [])
watch(project, item => {
  productSpec.value = item?.productSpec ?? 'full'
  artifactOverride.value = undefined
})
const platforms: Record<Target, string> = { win32: 'Windows', darwin: 'macOS' }
const localLabel = computed(() => platforms[platform.value as Target] ?? platform.value)
const wrongPlatform = computed(() => !!platform.value && platform.value !== target.value)
const platformHint = computed(() => wrongPlatform.value ? `此安装包需在 ${platforms[target.value]} 上构建。` : '')
let unsubscribe: (() => void) | undefined

function show(text: string, type: typeof tone.value) {
  tone.value = type
  message.value = text
}

function showError(error: unknown) {
  const detail = error instanceof Error ? error.message.replace(/^Error invoking remote method '[^']+': Error: /, '') : String(error)
  show(detail, 'error')
}

function selectProject(item?: ProjectChoice) {
  project.value = item
  branches.value = item?.branches ?? []
  head.value = item?.head ?? ''
  branchRef.value = item?.branch?.ref ?? workingTree
}

onMounted(async () => {
  try {
    unsubscribe = api.onUpdate(async update => {
      if (update.stage) buildStage.value = update.stage
      if (update.stage === 'source' || update.stage === 'prepare') {
        void nextTick(() => progressPanel.value?.scrollIntoView({ block: 'nearest' }))
      }
      if (update.log) {
        log.value = (log.value + update.log).slice(-100_000)
        await nextTick()
        if (logPanel.value) logPanel.value.scrollTop = logPanel.value.scrollHeight
      }
      if (update.finished) {
        busy.value = false
        if (update.success) {
          buildStage.value = 'done'
          show('打包完成，安装包已保存到输出目录。', 'success')
        }
        else show(update.message || '打包失败，请查看构建日志。', 'error')
      }
    })
    const initial = await api.state()
    selectProject(initial.projects[0])
    platform.value = initial.platform
    target.value = initial.platform === 'darwin' ? 'darwin' : 'win32'
    output.value = initial.outputDirectory
  } catch (error) { showError(error) }
  finally { selectingSource.value = false }
})
onUnmounted(() => unsubscribe?.())

async function chooseProject() {
  selectingSource.value = true
  try {
    const item = await api.chooseProject()
    if (!item) return
    selectProject(item)
    message.value = ''
  } catch (error) { showError(error) }
  finally { selectingSource.value = false }
}

async function chooseBranch(value: string) {
  if (!project.value) return
  const previous = branchRef.value
  branchRef.value = value
  selectingSource.value = true
  try {
    project.value = await api.chooseBranch(project.value.directory, value === workingTree ? '' : value)
    message.value = ''
    buildStage.value = undefined
    log.value = ''
  } catch (error) {
    branchRef.value = previous
    showError(error)
  } finally {
    selectingSource.value = false
  }
}

async function chooseOutput() {
  try {
    const directory = await api.chooseOutput()
    if (directory) output.value = directory
  } catch (error) { showError(error) }
}

async function start() {
  if (busy.value || selectingSource.value || !project.value) return
  message.value = ''
  buildStage.value = undefined
  log.value = ''
  busy.value = true
  try {
    const installer = project.value.supportsProductSpecs && !wrongPlatform.value
      ? validateArtifactStem(artifactName.value) : undefined
    const result = await api.start(project.value.directory, branchRef.value === workingTree ? '' : branchRef.value, target.value, {
      productSpec: productSpec.value, artifactName: installer,
    })
    if (result.message) {
      show(result.message, 'warning')
      busy.value = false
    }
  } catch (error) {
    busy.value = false
    showError(error)
  }
}

async function openOutput() {
  try { await api.openOutput() } catch (error) { showError(error) }
}
</script>

<template>
  <main>
    <header>
      <h1>工作站打包</h1>
      <span v-if="platform">当前系统 {{ localLabel }}</span>
    </header>

    <section aria-label="打包设置" class="settings">
      <div class="field">
        <label for="release-project">项目目录</label>
        <div class="field-row">
          <AppInput id="release-project" :model-value="project?.directory ?? ''" readonly
            placeholder="先选择项目目录" />
          <AppButton appearance="outline" :disabled="busy || selectingSource" @click="chooseProject">选择项目目录</AppButton>
        </div>
      </div>

      <div v-if="project" class="field">
        <label for="release-branch">Git 分支</label>
        <AppSelect id="release-branch" :model-value="branchRef" aria-label="Git 分支" filterable
          :disabled="busy || selectingSource || !branches.length" @change="chooseBranch">
          <ElOption :value="workingTree" :label="head ? `当前工作区 · ${head}` : '当前工作区'" />
          <ElOption v-for="branch in branches" :key="branch.ref" :value="branch.ref" :label="branch.label" />
        </AppSelect>
      </div>

      <div class="field">
        <label for="release-version">软件版本</label>
        <AppInput id="release-version" :model-value="project ? `V${project.version}` : ''" readonly
          placeholder="先选择项目目录" />
      </div>

      <div class="field">
        <label for="release-product-spec">产品规格</label>
        <AppSelect id="release-product-spec" v-model="productSpec" aria-label="产品规格"
          :disabled="busy || selectingSource || !project?.supportsProductSpecs">
          <ElOption v-for="spec in project?.productSpecs" :key="spec" :value="spec" :label="spec === 'full' ? '全量' : spec" />
        </AppSelect>
      </div>

      <div v-if="project" class="field">
        <span id="release-notes-label" class="label">版本说明</span>
        <ol v-if="notes.length" class="note-list" aria-labelledby="release-notes-label">
          <li v-for="(note, index) in notes" :key="index">{{ note }}</li>
        </ol>
        <p v-else>暂无版本说明</p>
      </div>

      <div class="field">
        <label for="target-platform">目标平台</label>
        <AppSelect id="target-platform" v-model="target" :disabled="busy" aria-label="目标平台"
          @change="message = ''">
          <ElOption label="Windows · .exe" value="win32" />
          <ElOption label="macOS · .dmg" value="darwin" />
        </AppSelect>
      </div>

      <div class="field">
        <label for="release-artifact-name">安装包文件名</label>
        <AppInput id="release-artifact-name" :model-value="artifactName"
          :disabled="busy || selectingSource || !project?.supportsProductSpecs"
          @update:model-value="artifactOverride = $event">
          <template #suffix>{{ target === 'win32' ? '.exe' : '.dmg' }}</template>
        </AppInput>
      </div>

      <div class="field">
        <span id="output-label" class="label">输出目录</span>
        <div class="field-row">
          <p class="path output-path" aria-labelledby="output-label">{{ output || '请选择输出目录' }}</p>
          <AppButton appearance="outline" :disabled="busy" @click="chooseOutput">选择输出目录</AppButton>
        </div>
      </div>

      <div class="actions">
        <AppButton appearance="primary" :loading="busy" :disabled="selectingSource || !project || !output" @click="start">开始打包</AppButton>
        <AppButton appearance="outline" :disabled="!output" @click="openOutput">打开输出目录</AppButton>
      </div>

      <div v-if="progress" ref="progressPanel" class="build-progress">
        <p v-if="buildStage !== 'done'" role="status">{{ progress.label }}</p>
        <ElProgress aria-label="打包进度" :aria-valuetext="`${progress.label}，${progress.percentage}%`"
          :percentage="progress.percentage" :striped="busy" :striped-flow="busy"
          :status="tone === 'error' && !busy ? 'exception' : buildStage === 'done' ? 'success' : undefined" />
      </div>

      <ElAlert v-if="message || platformHint" :title="message || platformHint"
        :type="message ? tone : 'warning'" :closable="false" show-icon />
    </section>

    <section v-if="busy || log" class="log" aria-labelledby="build-log">
      <h2 id="build-log">构建日志</h2>
      <pre ref="logPanel" tabindex="0">{{ log || '正在启动打包…' }}</pre>
    </section>
  </main>
</template>

<style>
* { box-sizing: border-box; }
body { margin: 0; color: var(--eeg-color-text); background: var(--eeg-color-page); font-family: var(--eeg-font-family); font-size: var(--eeg-font-body-size); line-height: var(--eeg-font-body-line); }
main { max-width: 780px; margin: auto; padding: var(--eeg-space-24); }
header { display: flex; align-items: center; justify-content: space-between; gap: var(--eeg-space-8); margin-bottom: var(--eeg-space-20); }
h1, h2, p { margin: 0; }
h1 { font-size: var(--eeg-font-page-size); line-height: var(--eeg-font-page-line); font-weight: 700; color: var(--eeg-color-text-strong); }
h2 { font-size: var(--eeg-font-section-size); }
header span, .field p { color: var(--eeg-color-secondary); }
.settings { display: grid; gap: var(--eeg-space-20); padding: var(--eeg-space-24); background: var(--eeg-color-surface); border: 1px solid var(--eeg-color-border-light); border-radius: var(--eeg-radius-control); }
.field { display: grid; gap: var(--eeg-space-8); min-width: 0; }
.field label, .field .label { font-weight: 600; }
.field-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: var(--eeg-space-12); align-items: center; }
.note-list { display: grid; gap: var(--eeg-space-8); margin: 0; padding-inline-start: var(--eeg-space-24); overflow-wrap: anywhere; }
.path { overflow-wrap: anywhere; }
.output-path { border: 1px solid var(--eeg-color-border-light); border-radius: var(--eeg-radius-control); padding: var(--eeg-space-8) var(--eeg-space-12); }
.actions { display: flex; flex-wrap: wrap; gap: var(--eeg-space-12); }
.build-progress { display: grid; gap: var(--eeg-space-8); }
@media (prefers-reduced-motion: reduce) {
  .build-progress .el-progress-bar__inner { animation: none; transition: none; }
}
.settings .el-alert--warning.is-light { color: var(--eeg-color-warning); background: var(--eeg-color-warning-bg); }
.log { margin-top: var(--eeg-space-20); }
pre { padding: var(--eeg-space-12); max-height: 15em; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; background: var(--eeg-color-surface); border: 1px solid var(--eeg-color-border-light); border-radius: var(--eeg-radius-control); }
</style>
