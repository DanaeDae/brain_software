<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { ApiError, getSessionGeneration, isSessionGenerationCurrent } from '../../../api/client'
import { showRequestFailure } from '../../../app/requestFeedback'
import { spectralReportsApi, type ReportFields, type SpectralReport } from '../../../api/spectralReports'
import { chooseRecordSave, type RecordSaveTarget } from '../../../platform/recordSave'
import { AppMessage } from '../../common/AppMessage'
import AppButton from '../../common/AppButton.vue'
import AppDialog from '../../common/AppDialog.vue'
import AppIcon from '../../common/AppIcon.vue'
import '../../../assets/task-progress.css'
import SpectralPdfPreview from './SpectralPdfPreview.vue'
import SpectralReportPreview from './SpectralReportPreview.vue'

const props = defineProps<{ patientId: string; recordId: number }>()
const emit = defineEmits<{ close: [] }>()
const minimumProgressMs = 1000
const session = getSessionGeneration()
const report = shallowRef<SpectralReport>()
const fields = ref<ReportFields>({ institution: '', comment: '', doctor: '' })
const pdfAvailable = computed(() => Boolean(fields.value.comment.trim() && fields.value.doctor.trim()))
const generating = ref(false)
const progress = ref(0)
const cancelButton = ref<InstanceType<typeof AppButton>>()
const exporting = ref(false)
const preparingPdf = ref(false)
const pdfPreview = shallowRef<{ url: string; bytes: Uint8Array }>()
const controller = new AbortController()
let disposed = false
let jobId: string | undefined
let progressFrame: number | undefined
let progressStartedAt = 0
let serverProgress = 0
let completion: { confirmedAt: number; from: number } | undefined
const active = () => !disposed && isSessionGenerationCurrent(session)
const entryFocus = document.activeElement

async function focusCancel() {
  await nextTick()
  cancelButton.value?.focus()
}

async function cancelAnalysis() {
  emit('close')
  await nextTick()
  if (entryFocus instanceof HTMLElement && entryFocus.isConnected)
    entryFocus.focus({ preventScroll: true })
}

function stopProgress() {
  if (progressFrame !== undefined) cancelAnimationFrame(progressFrame)
  progressFrame = undefined
}

function startProgress() {
  stopProgress()
  progressStartedAt = performance.now()
  progress.value = 0
  serverProgress = 0
  completion = undefined
  let displayed = 0
  let previous = progressStartedAt
  const tick = (now: number) => {
    if (!active()) {
      progressFrame = undefined
      return
    }
    if (completion) {
      const duration = Math.max(1, progressStartedAt + minimumProgressMs - completion.confirmedAt)
      const fraction = Math.min(1, Math.max(0, now - completion.confirmedAt) / duration)
      displayed = completion.from + (100 - completion.from) * fraction
    } else {
      // Keep the bar moving between server milestones without finishing early.
      const elapsed = Math.max(0, now - progressStartedAt)
      const estimate = 98 * (1 - Math.exp(-elapsed / 1500))
      const target = Math.max(serverProgress, estimate)
      displayed += (target - displayed) * (1 - Math.exp(-Math.max(0, now - previous) / 125))
    }
    progress.value = Math.max(progress.value, Math.min(99, Math.floor(displayed)))
    previous = now
    progressFrame = requestAnimationFrame(tick)
  }
  progressFrame = requestAnimationFrame(tick)
}

function discard(id: string | undefined) {
  if (id && isSessionGenerationCurrent(session)) void spectralReportsApi.discard(id).catch(() => {})
}

async function generate() {
  if (generating.value || !active()) return
  generating.value = true
  startProgress()
  try {
    const { signal } = controller
    const defaults = await spectralReportsApi.options(props.patientId, props.recordId, signal)
    if (!active()) return
    const windowSeconds = defaults.window_seconds
    if (defaults.analysis_seconds < windowSeconds) throw new Error('采集时长不足 4 秒，无法生成报告。')
    const selection = {
      start_seconds: defaults.start_seconds,
      analysis_seconds: defaults.analysis_seconds,
      channels: defaults.channels,
      window_seconds: windowSeconds,
      overlap_percent: defaults.overlap_percent,
    }
    const id = crypto.randomUUID()
    jobId = id
    // Let creation settle so a close that overtakes the POST can still discard its result.
    let job = await spectralReportsApi.create(props.patientId, props.recordId, selection, id)
    if (!active()) {
      discard(job.id)
      return
    }
    jobId = job.id
    while (active() && job.state === 'pending') {
      // Older local services only acknowledge that the job has started.
      serverProgress = Math.max(serverProgress, Math.min(99, job.progress ?? 10))
      await new Promise(resolve => window.setTimeout(resolve, 500))
      if (!active()) return
      job = await spectralReportsApi.status(job.id, signal)
    }
    if (!active()) return
    if (job.state === 'failed') throw new Error(job.message || '报告生成失败，请重试。')
    if (job.state === 'ready') {
      const confirmedAt = performance.now()
      const remaining = progressStartedAt + minimumProgressMs - confirmedAt
      if (remaining > 0) {
        completion = { confirmedAt, from: progress.value }
        await new Promise(resolve => window.setTimeout(resolve, remaining))
      }
      if (!active()) return
      stopProgress()
      progress.value = 100
      // Give the completed bar a paint before replacing it with the report.
      await new Promise(resolve => window.setTimeout(resolve, 48))
      if (!active()) return
      report.value = job.report
      fields.value.institution = job.report.institution
    }
  } catch (cause) {
    if (!active()) {
      discard(jobId)
      return
    }
    showRequestFailure(cause, cause instanceof Error ? cause.message : '报告生成失败，请重试。')
    await cancelAnalysis()
  } finally {
    stopProgress()
    if (active()) generating.value = false
  }
}

async function previewPdf() {
  if (!report.value || !jobId || !pdfAvailable.value || preparingPdf.value || exporting.value || !active()) return
  preparingPdf.value = true
  try {
    const { signal } = controller
    const url = await spectralReportsApi.pdf(jobId, fields.value, signal)
    const bytes = await spectralReportsApi.readPdf(url, signal)
    if (active()) pdfPreview.value = { url, bytes }
  } catch (cause) {
    if (active()) {
      showRequestFailure(cause, cause instanceof ApiError ? cause.message : '无法预览 PDF，请重试。')
    }
  } finally {
    if (active()) preparingPdf.value = false
  }
}

async function exportPdf() {
  if (!report.value || !jobId || !pdfAvailable.value || exporting.value || preparingPdf.value || !active()) return
  const id = jobId
  const filename = `${report.value.number}.pdf`
  let target: RecordSaveTarget | null = null
  exporting.value = true
  try {
    target = await chooseRecordSave(filename)
    if (!target || !active()) return
    const { signal } = controller
    const url = pdfPreview.value?.url ?? await spectralReportsApi.pdf(id, fields.value, signal)
    if (!active()) return
    const saved = await target.save(url, signal)
    if (!active()) return
    if (saved.status === 'saved') AppMessage('success', '报告已保存')
    else if (saved.status === 'failed') AppMessage('error', '报告保存失败，请检查文件权限或可用空间后重试。')
  } catch (cause) {
    if (active()) showRequestFailure(cause, cause instanceof Error ? cause.message : '报告保存失败，请重试。')
  } finally {
    await target?.release?.().catch(() => {})
    if (active()) exporting.value = false
  }
}

onMounted(generate)
onBeforeUnmount(() => {
  disposed = true
  stopProgress()
  controller.abort()
  discard(jobId)
})
</script>

<template>
  <AppDialog v-if="generating" title="报告生成" class="task-progress-dialog" width="var(--eeg-dialog-confirmation)" transition="none"
    @open-auto-focus="focusCancel" @close="cancelAnalysis">
    <template #content>
      <div class="task-progress task-progress--report">
        <div class="task-progress-icon task-progress-icon--report" :class="{ 'is-active': progress < 100 }" aria-hidden="true">
          <AppIcon class="task-progress-base" name="report-progress-document" />
          <AppIcon class="task-progress-overlay" name="report-progress-search" />
        </div>
        <ElProgress :percentage="progress" :stroke-width="12" aria-label="报告生成进度">
          <template #default="{ percentage }"><span class="task-progress-percent">{{ percentage }}%</span></template>
        </ElProgress>
      </div>
    </template>
    <template #footer>
      <AppButton ref="cancelButton" native-type="button" @click="cancelAnalysis">取消分析</AppButton>
    </template>
  </AppDialog>
  <AppDialog v-else-if="report"
    :title="pdfPreview ? 'PDF 预览' : '脑电定量频谱分析报告'"
    class="spectral-result-dialog" :class="{ 'spectral-pdf-dialog': pdfPreview }"
    width="var(--eeg-dialog-settings)" height="100dvh"
    :busy="exporting || preparingPdf" @close="emit('close')">
    <template v-if="!pdfPreview" #title-extra>
      <span class="spectral-result-meta">报告编号：<span>{{ report.number }}</span></span>
    </template>
    <template #content>
      <div class="spectral-report-content" :aria-busy="exporting || preparingPdf">
        <SpectralPdfPreview v-if="pdfPreview" :bytes="pdfPreview.bytes" />
        <SpectralReportPreview v-else v-model="fields" :report="report" :disabled="exporting || preparingPdf" />
      </div>
    </template>

    <template #footer>
      <AppButton v-if="pdfPreview" native-type="button" :disabled="exporting" @click="pdfPreview = undefined">返回报告</AppButton>
      <template v-else>
        <AppButton native-type="button" aria-label="关闭报告" :disabled="exporting || preparingPdf" @click="emit('close')">关闭</AppButton>
        <AppButton class="accent" type="primary" native-type="button" aria-label="预览 PDF" :disabled="exporting || !pdfAvailable"
          :loading="preparingPdf" @click="previewPdf">预览PDF</AppButton>
      </template>
      <AppButton class="accent" type="primary" native-type="button" aria-label="导出 PDF" :loading="exporting"
        :disabled="preparingPdf || !pdfAvailable" @click="exportPdf">导出PDF</AppButton>
    </template>
  </AppDialog>
</template>

<style>
.client-dialog.spectral-result-dialog {
  --spectral-report-accent: var(--eeg-settings-detail-text);
  --spectral-report-rule: #ECEEF0;
  --spectral-report-field-border: #D6DCE4;
  padding-block-start: var(--eeg-space-12);
  background:
    url('../../../../../backend/src/eeg_backend/assets/spectral-report-header-pattern.png') right top / 281px 156px no-repeat,
    linear-gradient(180deg, #DCE8FF 0%, var(--eeg-color-surface) 140px);
}
.client-dialog.spectral-result-dialog.spectral-pdf-dialog { background: var(--eeg-color-surface); }
.client-dialog.spectral-result-dialog .client-dialog-header {
  position: relative;
  padding: var(--eeg-space-36) 0 var(--eeg-space-24);
  margin: 0;
  background: transparent;
  border-bottom: 1px solid var(--spectral-report-accent);
}
.spectral-result-dialog .client-dialog-title {
  width: 100%;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: var(--eeg-space-8) var(--eeg-space-24);
}
.client-dialog.spectral-result-dialog .client-dialog-header h2 {
  font-size: var(--eeg-font-hero-size);
  line-height: var(--eeg-font-page-line);
}
.client-dialog.spectral-result-dialog .client-dialog-header .icon-button.el-button {
  position: absolute;
  inset: 0 0 auto auto;
  color: var(--eeg-color-dialog-title);
}
.client-dialog.spectral-result-dialog .app-dialog-content {
  padding-block: var(--eeg-space-24) var(--eeg-space-4);
  padding-inline: var(--eeg-space-4);
  margin-inline: calc(-1 * var(--eeg-space-4));
}
.client-dialog.spectral-result-dialog > .dialog-actions .el-button {
  padding-inline: var(--eeg-space-24);
}
@media (max-width: 639px) {
  .client-dialog.spectral-result-dialog { padding-inline: var(--eeg-space-16); }
  .client-dialog.spectral-result-dialog .client-dialog-header { padding-bottom: var(--eeg-space-12); }
  .client-dialog.spectral-result-dialog > .dialog-actions {
    padding-top: var(--eeg-space-12);
    gap: var(--eeg-space-8);
  }
  .client-dialog.spectral-result-dialog > .dialog-actions .el-button { padding-inline: var(--eeg-space-12); }
}
</style>

<style scoped>
.spectral-result-meta {
  min-width: 0;
  overflow-wrap: anywhere;
  color: var(--eeg-color-dialog-close);
  font-size: var(--eeg-font-caption-size);
  line-height: 18px;
}
.spectral-report-content {
  display: grid;
  gap: var(--eeg-space-section);
  max-width: var(--eeg-dialog-settings);
  min-width: 0;
  margin-inline: auto;
  font-size: var(--eeg-font-body-size);
  line-height: var(--eeg-font-body-line);
}
.spectral-report-content p { margin: 0; }
</style>
