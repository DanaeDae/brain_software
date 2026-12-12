<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElProgress, ElUpload, type UploadInstance, type UploadProps } from 'element-plus'
import 'element-plus/es/components/upload/style/css'
import { ApiError, request } from '../api/client'
import { showRequestFailure } from '../app/requestFeedback'
import { useStatusMessage } from '../components/common/AppMessage'
import AdminNavigation from '../components/busi/admin/AdminNavigation.vue'
import AcquisitionDiagnosticsPanel from '../components/busi/acquisition/AcquisitionDiagnosticsPanel.vue'
import WorkstationHeader from '../components/busi/workstation/WorkstationHeader.vue'
import AppIcon from '../components/common/AppIcon.vue'
import AppDialog from '../components/common/AppDialog.vue'
import AppSelect from '../components/common/AppSelect.vue'
import '../assets/workstation.css'

type Mode = 'wifi' | 'usb'
type Version = { version: string; build_time: string }
type Target = { id: string; version: Version | null; message: string }
type WifiTarget = Pick<Target, 'id'>
type Phase = 'checking' | 'writing' | 'verifying' | 'rebooting' | 'success' | 'failed' | 'uncertain'
type Job = {
  id: string
  mode: Mode
  target: string
  operation: 'version' | 'upgrade'
  phase: Phase
  progress: number
  version: Version | null
  message: string
}

const api = '/admin/acquisition-box-firmware'
const modes = { wifi: 'Wi-Fi OTA', usb: 'Type-C 有线' }
const buildMonths = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const phases: Record<Phase, string> = {
  checking: '正在检查采集盒',
  writing: '正在传输固件',
  verifying: '正在校验写入结果',
  rebooting: '正在等待设备重启并确认新固件',
  success: '升级完成',
  failed: '升级失败',
  uncertain: '升级结果待确认',
}
const router = useRouter()
const tab = ref('firmware')
const mode = ref<Mode>('wifi')
const target = ref<Target | null>(null)
const wifiTargets = ref<WifiTarget[]>([])
const wifiTargetId = ref('')
const file = ref<File | null>(null)
const upload = ref<UploadInstance>()
const job = ref<Job | null>(null)
const confirming = ref(false)
const loading = ref(true)
const submitting = ref(false)
const targetFailed = ref(false)
let pollFailed = false
const fileError = ref('')
const refreshedJob = ref<string>()
let timer: ReturnType<typeof setTimeout> | undefined
let alive = true

const terminal = (state: Job) => ['success', 'failed', 'uncertain'].includes(state.phase)
const running = computed(() => !!job.value && !terminal(job.value))
const busy = computed(() => submitting.value || running.value)
const shownJob = computed(() => {
  const state = job.value
  if (!state || state.mode !== mode.value) return null
  if (mode.value === 'wifi') {
    return wifiTargetId.value === state.target || (!wifiTargetId.value && running.value) ? state : null
  }
  return !target.value || target.value.id === state.target ? state : null
})
const needsVersionCheck = computed(() => {
  const state = shownJob.value
  return !!state && ((state.phase === 'uncertain' && state.id !== refreshedJob.value)
    || (state.operation === 'version' && state.phase === 'failed'))
})
useStatusMessage(() => tab.value === 'firmware' ? (target.value?.message ?? '') : '', 'warning')
const version = computed(() => needsVersionCheck.value ? null : (
  target.value?.version ?? (target.value && !target.value.message ? shownJob.value?.version : null)
))
const canUpgrade = computed(() => {
  return !busy.value && !loading.value && !needsVersionCheck.value && file.value
    && target.value && !target.value.message
})
const statusText = computed(() => {
  const state = shownJob.value
  if (!state) return ''
  if (state.operation === 'version') {
    if (state.phase === 'success') return '已读取固件版本'
    if (state.phase === 'failed' || state.phase === 'uncertain') return '未能读取固件版本'
    return '正在读取版本，设备将短暂重启'
  }
  return phases[state.phase]
})
useStatusMessage(() => {
  const state = shownJob.value
  return tab.value === 'firmware' && state && ['failed', 'uncertain'].includes(state.phase)
    ? state.message || statusText.value : ''
}, 'error')
const failure = (cause: unknown, fallback: string) => cause instanceof ApiError ? cause.message : fallback

function formatBuildTime(value?: string): string {
  if (!value) return '—'
  const parts = /^([A-Z][a-z]{2}) +(\d{1,2}) (\d{4}) (\d{2}:\d{2}:\d{2})$/.exec(value)
  if (!parts) return value

  const [, month, day, year, time] = parts
  const monthNumber = buildMonths.indexOf(month) + 1
  return monthNumber ? `${year}年${monthNumber}月${Number(day)}日 ${time}` : value
}

const selectFile: UploadProps['onChange'] = selected => {
  const chosen = selected.raw
  upload.value?.clearFiles()
  if (!chosen) return
  fileError.value = ''
  file.value = null
  if (!chosen.name.toLowerCase().endsWith('.bin') || !chosen.size || chosen.size > 0x330000) {
    fileError.value = '请选择有效的 AB-32 C5V2 固件 .bin 文件。'
    return
  }
  file.value = chosen
}

async function loadTarget(refreshChoices = true) {
  const requestedMode = mode.value
  loading.value = true
  target.value = null
  targetFailed.value = false
  try {
    if (requestedMode === 'wifi' && refreshChoices) {
      wifiTargets.value = await request<WifiTarget[]>(`${api}/targets/wifi`)
      const preferred = running.value && job.value?.mode === 'wifi' ? job.value.target : wifiTargetId.value
      wifiTargetId.value = wifiTargets.value.some(device => device.id === preferred)
        ? preferred : preferred ? '' : wifiTargets.value[0]?.id ?? ''
    }
    const selectedId = wifiTargetId.value
    if (requestedMode === 'wifi' && !selectedId) return
    const query = requestedMode === 'wifi' ? `?target=${encodeURIComponent(selectedId)}` : ''
    const result = await request<Target | null>(`${api}/target/${requestedMode}${query}`)
    if (mode.value === requestedMode && (requestedMode === 'usb' || wifiTargetId.value === selectedId)) {
      target.value = result
    }
  } catch (cause) {
    if (alive && mode.value === requestedMode) {
      targetFailed.value = true
      showRequestFailure(cause, failure(cause, '无法读取采集盒，请重试。'))
    }
  } finally {
    loading.value = false
  }
}

async function poll() {
  if (!alive) return
  let retry = false
  try {
    const received = await request<Job | null>(`${api}/job`)
    if (!alive) return
    if (received && !terminal(received)) {
      mode.value = received.mode
      if (received.mode === 'wifi' && wifiTargetId.value !== received.target) {
        wifiTargetId.value = received.target
        target.value = null
      }
    }
    if (received?.mode !== job.value?.mode && received?.mode === mode.value) target.value = null
    if (received?.phase === 'success' && received.operation === 'upgrade' && received.id === job.value?.id) {
      file.value = null
    }
    if (received?.version && received.id === job.value?.id && target.value?.id === received.target) {
      target.value = { ...target.value, version: received.version, message: '' }
    }
    job.value = received
    pollFailed = false
  } catch (cause) {
    if (alive && !pollFailed) showRequestFailure(cause, '暂时无法读取操作状态，系统会继续更新。')
    pollFailed = true
    retry = true
  }
  if (alive && (running.value || retry)) timer = setTimeout(poll, 1000)
}

async function submit(operation: 'version' | 'upgrade') {
  const selected = target.value
  const chosen = file.value
  if (busy.value || loading.value || !selected || (operation === 'upgrade' && !canUpgrade.value)) return
  confirming.value = false
  submitting.value = true
  const path = operation === 'version' ? '/version/usb' : `/jobs/${mode.value}`
  try {
    job.value = await request<Job>(`${api}${path}?target=${encodeURIComponent(selected.id)}`, {
      method: 'POST',
      ...(operation === 'upgrade' ? { body: chosen, headers: { 'Content-Type': 'application/octet-stream' } } : {}),
    })
    if (alive) timer = setTimeout(poll, 500)
  } catch (cause) {
    if (cause instanceof ApiError && (cause.status === 0 || cause.status === 409)) {
      await poll()
    }
    if (alive && !running.value) showRequestFailure(cause, failure(cause, '无法开始操作，请重试。'))
  } finally {
    submitting.value = false
  }
}

async function refreshVersion() {
  await loadTarget()
  if (mode.value === 'usb') await submit('version')
  else if (target.value?.version) refreshedJob.value = shownJob.value?.id
}

function refreshAfterSettings() {
  if (mode.value === 'wifi' && !busy.value && !loading.value) void loadTarget()
}

onMounted(async () => {
  await poll()
  if (alive) await loadTarget()
})
onUnmounted(() => {
  alive = false
  clearTimeout(timer)
})
</script>

<template>
  <div class="client-workstation">
    <WorkstationHeader @settings-closed="refreshAfterSettings">
      <template #leading>
        <ElTooltip content="返回工作站" :trigger="['hover', 'focus']" :trigger-keys="[]"
          placement="bottom" popper-class="button-tooltip" :show-after="0">
          <ElButton class="window-control" native-type="button" aria-label="返回工作站"
            @click="router.push('/workstation')"><AppIcon name="admin-back" /></ElButton>
        </ElTooltip>
      </template>
    </WorkstationHeader>
    <div class="firmware-layout">
      <AdminNavigation />
      <main class="firmware-main admin-action-surface">
        <h1 id="acquisition-box-management-title">采集盒管理</h1>
        <section class="client-pane" aria-labelledby="acquisition-box-management-title">
          <ElTabs v-model="tab" class="acquisition-box-management-tabs">
            <ElTabPane label="固件升级" name="firmware">
              <div class="firmware-content">
                <ElForm class="firmware-form" label-position="top">
                  <ElFormItem label="传输方式">
                    <ElRadioGroup v-model="mode" aria-label="传输方式" :disabled="busy || loading"
                      @change="loadTarget()">
                      <ElRadio value="wifi">Wi-Fi OTA</ElRadio>
                      <ElRadio value="usb">Type-C 有线</ElRadio>
                    </ElRadioGroup>
                  </ElFormItem>
                  <ElDescriptions :column="1" class="firmware-device">
                    <ElDescriptionsItem label="采集盒">
                      <AppSelect v-if="mode === 'wifi'" v-model="wifiTargetId" class="firmware-target-select"
                        aria-label="选择采集盒" placeholder="请选择采集盒" no-data-text="暂无已配对的采集盒"
                        :disabled="busy || loading" @change="loadTarget(false)">
                        <ElOption v-for="device in wifiTargets" :key="device.id" :label="device.id" :value="device.id" />
                      </AppSelect>
                      <span v-else>{{ target?.id ?? shownJob?.target ?? '—' }}</span>
                    </ElDescriptionsItem>
                    <ElDescriptionsItem label="当前固件版本">{{ version?.version ?? '—' }}</ElDescriptionsItem>
                    <ElDescriptionsItem label="构建时间">{{ formatBuildTime(version?.build_time) }}</ElDescriptionsItem>
                  </ElDescriptions>
                  <div class="firmware-actions">
                    <ElButton class="client-button" native-type="button" :loading="loading" :disabled="busy"
                      @click="refreshVersion">刷新版本</ElButton>
                    <span v-if="mode === 'usb'" class="firmware-note">通过 Type-C 刷新版本时，设备会短暂重启。</span>
                  </div>
                  <ElAlert v-if="!target && !loading && !running && !targetFailed" type="info" show-icon :closable="false"
                    :title="mode === 'usb' ? '请用 Type-C 数据线连接一台采集盒。'
                      : wifiTargets.length ? '请选择要升级的采集盒。' : '请先在采集盒设置中配对设备。'" />
                  <ElFormItem label="固件文件" :error="fileError" class="firmware-file">
                    <div class="firmware-actions">
                      <ElUpload ref="upload" action="#" accept=".bin" :auto-upload="false" :show-file-list="false"
                        :disabled="busy" :on-change="selectFile">
                        <ElButton class="client-button" native-type="button" :disabled="busy">上传固件</ElButton>
                      </ElUpload>
                      <span v-if="file" class="firmware-filename">{{ file.name }}</span>
                    </div>
                  </ElFormItem>
                  <div v-if="shownJob" class="firmware-status" role="status" aria-live="polite">
                    <strong>{{ statusText }}</strong>
                    <ElProgress v-if="!terminal(shownJob) || shownJob.phase === 'success'"
                      :percentage="shownJob.progress" :status="shownJob.phase === 'success' ? 'success' : undefined"
                      :indeterminate="shownJob.phase === 'checking' || (shownJob.mode === 'usb' && shownJob.phase === 'writing')" />
                    <span v-if="shownJob.message && !['failed', 'uncertain'].includes(shownJob.phase)">{{ shownJob.message }}</span>
                    <span v-if="needsVersionCheck">请先刷新版本，再重新升级。</span>
                  </div>
                  <ElButton native-type="button" class="client-button accent" :loading="submitting"
                    :disabled="!canUpgrade" @click="confirming = true">开始升级</ElButton>
                </ElForm>
              </div>
            </ElTabPane>
            <ElTabPane label="调试" name="diagnostics" lazy>
              <div class="acquisition-diagnostics-content">
                <AcquisitionDiagnosticsPanel v-if="tab === 'diagnostics'" :disabled="busy" />
              </div>
            </ElTabPane>
          </ElTabs>
        </section>
      </main>
    </div>

    <AppDialog v-if="confirming" class="admin-action-surface" title="确认升级采集盒" @close="confirming = false">
      <template #content>
        <ElDescriptions :column="1">
          <ElDescriptionsItem label="采集盒">{{ target?.id }}</ElDescriptionsItem>
          <ElDescriptionsItem label="传输方式">{{ modes[mode] }}</ElDescriptionsItem>
          <ElDescriptionsItem label="固件文件"><span class="firmware-filename">{{ file?.name }}</span></ElDescriptionsItem>
        </ElDescriptions>
        <p class="firmware-note">升级期间请保持设备供电与连接。升级后设备会重启。</p>
      </template>
      <template #footer>
        <ElButton class="client-button" native-type="button" @click="confirming = false">取消</ElButton>
        <ElButton native-type="button" class="client-button accent" @click="submit('upgrade')">确认升级</ElButton>
      </template>
    </AppDialog>
  </div>
</template>

<style scoped>
.firmware-layout { display: flex; flex: 1; min-height: 0; background: #434958; }
.firmware-main { min-width: 0; flex: 1; overflow: auto; padding: var(--eeg-space-24); background: var(--eeg-color-surface); border-top-left-radius: var(--eeg-radius-dialog); }
.firmware-main h1 { margin: 0 0 var(--eeg-space-16); font-size: var(--eeg-font-page-size); line-height: var(--eeg-font-page-line); }
.acquisition-box-management-tabs :deep(.el-tabs__header) { margin: 0 var(--eeg-space-panel); }
.acquisition-diagnostics-content { padding: var(--eeg-space-panel); }
.firmware-content { padding: var(--eeg-space-panel); max-width: 48rem; }
.firmware-form { margin: 0; }
.firmware-content :deep(.el-alert) { margin: var(--eeg-space-12) 0; }
.firmware-device { margin-bottom: var(--eeg-space-12); }
.firmware-target-select { width: min(100%, var(--eeg-layout-filter)); }
.firmware-file { margin-top: var(--eeg-space-section); }
.firmware-actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--eeg-space-12); min-width: 0; }
.firmware-status { display: grid; gap: var(--eeg-space-8); margin: var(--eeg-space-16) 0; }
.firmware-note { color: var(--eeg-color-patient-table-text); }
.firmware-filename { overflow-wrap: anywhere; }
</style>
