import { computed, ref } from 'vue'
import { ApiError, getSessionGeneration, isSessionGenerationCurrent } from '../api/client'
import { showRequestFailure } from '../app/requestFeedback'
import { AppMessage } from '../components/common/AppMessage'
import { exportApi } from '../api/exports'
import { exportDiagnosticId, recordPerformance } from '../api/performance'
import type { Examination } from '../types/patients'
import type { ExportFormat, ExportJobView } from '../types/exports'
import { chooseRecordSave, recordingFilename, type RecordSaveTarget } from '../platform/recordSave'

const isCancelled = (error: unknown) => error instanceof DOMException && error.name === 'AbortError'
function archiveFilename() {
  const now = new Date()
  const pad = (value: number) => String(value).padStart(2, '0')
  return `EEG-export-${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}.zip`
}

export function useRecordExport() {
  const phase = ref<'format' | 'progress'>('format')
  const choosing = ref(false)
  const running = ref(false)
  const saving = ref(false)
  const error = ref('')
  const view = ref<ExportJobView | null>(null)
  const progress = computed(() => Math.floor(Math.max(0, Math.min(1, view.value?.progress || 0)) * 100))
  let disposed = false
  let controller: AbortController | undefined
  let destination: RecordSaveTarget | null = null
  let jobId: string | null = null
  const discard = (id: string) => exportApi.cancel(id).catch(() => {})
  function pause(signal: AbortSignal, duration = 500) {
    return new Promise<void>((resolve, reject) => {
      const stop = () => { clearTimeout(timer); reject(new DOMException('Cancelled', 'AbortError')) }
      const timer = setTimeout(() => { signal.removeEventListener('abort', stop); resolve() }, duration)
      if (signal.aborted) stop()
      else signal.addEventListener('abort', stop, { once: true })
    })
  }
  async function start(records: Examination[], format: ExportFormat): Promise<'saved' | 'cancelled' | 'failed'> {
    if (choosing.value || running.value || disposed) return 'cancelled'
    if (!records.length || records.some(record => !record.patient_id || !record.available || !['synthetic', 'ab32_test'].includes(record.source_type || ''))) {
      error.value = '请选择有数据且支持 EDF/BDF 导出的检查。'
      AppMessage('error', error.value)
      return 'failed'
    }
    choosing.value = true; error.value = ''; view.value = null
    const operation = new AbortController()
    controller = operation
    const requestSession = getSessionGeneration()
    const check = () => {
      if (operation.signal.aborted || disposed) throw new DOMException('Cancelled', 'AbortError')
      if (!isSessionGenerationCurrent(requestSession)) throw new Error('登录状态已变化，请重新登录后导出。')
    }
    let target: RecordSaveTarget | null = null
    let admissionStarted: number | undefined
    let retries = 0
    function recordAdmission(outcome: 'accepted' | 'cancelled' | 'failed') {
      if (admissionStarted === undefined) return
      recordPerformance({
        operation: 'export_admission', outcome, retry_count: retries,
        elapsed_ms: Math.round(performance.now() - admissionStarted),
      }, requestSession)
      admissionStarted = undefined
    }
    const accept = (result: ExportJobView) => {
      check()
      view.value = result
    }
    try {
      const first = records[0]!
      target = await chooseRecordSave(records.length === 1 ? recordingFilename(first.eeg_number, format) : archiveFilename())
      check()
      if (!target) return 'cancelled'
      destination = target
      choosing.value = false; phase.value = 'progress'; running.value = true
      const body = { format, request_key: crypto.randomUUID() }
      let result: ExportJobView
      admissionStarted = performance.now()
      while (true) {
        try {
          result = records.length === 1 ? await exportApi.create(first.patient_id!, first.id, body)
            : await exportApi.createBatch({ ...body, records: records.map(record => ({ patient_id: record.patient_id!, record_id: record.id })) })
          break
        } catch (reason) {
          check()
          const busy = reason instanceof ApiError && (reason.status === 429 || reason.status === 409 && reason.message === '已有文件正在导出，请稍后重试')
          if (!busy || retries >= 9) throw reason
          retries++
          await pause(operation.signal)
        }
      }
      recordAdmission('accepted')
      jobId = result.job_id
      try {
        accept(result)
        while (!['ready', 'failed', 'cancelled'].includes(result.state)) {
          await pause(operation.signal)
          check()
          result = await exportApi.get(result.job_id)
          accept(result)
        }
        if (result.state !== 'ready') throw new Error(result.error?.message || '导出未完成，请重新导出。')
        check()
        saving.value = true
        const saveStarted = performance.now()
        let outcome: 'saved' | 'cancelled' | 'failed' = 'failed'
        try {
          const saved = await target.save(exportApi.downloadUrl(result.job_id), operation.signal)
          check()
          outcome = saved.status
          if (saved.status === 'cancelled') throw new DOMException('Cancelled', 'AbortError')
          if (saved.status !== 'saved') throw new Error('保存失败，请检查登录状态、磁盘空间或文件权限后重试。')
          return 'saved'
        } catch (reason) {
          if (isCancelled(reason)) outcome = 'cancelled'
          throw reason
        } finally {
          const elapsed = Math.round(performance.now() - saveStarted)
          void exportDiagnosticId(result.job_id).then(identity => {
            if (identity) recordPerformance({
              operation: 'export_save', elapsed_ms: elapsed, outcome, export_diagnostic_id: identity,
            }, requestSession)
          }).catch(() => {})
        }
      } finally {
        saving.value = false
        const previous = jobId; jobId = null
        if (previous) await discard(previous)
      }
    } catch (reason) {
      recordAdmission(disposed || isCancelled(reason) ? 'cancelled' : 'failed')
      if (disposed || isCancelled(reason)) return 'cancelled'
      error.value = showRequestFailure(reason, reason instanceof Error ? reason.message : '导出失败，请重试。')
      return 'failed'
    } finally {
      await target?.release?.()
      if (destination === target) destination = null
      if (controller === operation) { controller = undefined; choosing.value = false; running.value = false; saving.value = false }
    }
  }
  async function cancel() {
    controller?.abort()
    const previous = jobId; jobId = null
    if (previous) await discard(previous)
  }
  function dispose() { disposed = true; void cancel(); void destination?.release?.() }
  return { phase, choosing, running, saving, error, progress, start, cancel, dispose }
}
