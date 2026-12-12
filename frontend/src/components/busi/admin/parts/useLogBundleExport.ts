import { onUnmounted, ref } from 'vue'
import { ApiError, getSessionGeneration, isSessionGenerationCurrent } from '../../../../api/client'
import { diagnosticsApi, type DiagnosticRange, type DiagnosticSaveResult,
  type LogBundleKind, type LogLevel, type LogSource } from '../../../../api/diagnostics'
import { hasGlobalRequestFeedback } from '../../../../app/requestFeedback'
import { AppMessage } from '../../../common/AppMessage'
import { LOG_TIME_RANGE_ERROR } from './useLogTimeRange'

export const logSources: Record<LogSource, string> = { client: '客户端', backend: '本地服务' }
export const logLevels: Record<LogLevel, string> = { info: '信息', warning: '警告', error: '错误' }

type Failure = Extract<DiagnosticSaveResult, { status: 'failed' }>['code']
const errors: Record<Failure, string> = {
  session: '登录已失效，请重新登录。',
  forbidden: '需要管理员权限。',
  range: LOG_TIME_RANGE_ERROR,
  busy: '正在生成日志包，请稍后重试。',
  generate: '无法生成日志包，请重试。',
  save: '日志包无法保存，请检查目标目录权限和磁盘空间后重试。',
}
const responseErrors: Partial<Record<number, Failure>> = {
  401: 'session', 403: 'forbidden', 422: 'range', 429: 'busy',
}

export function useLogBundleExport(kind: LogBundleKind) {
  const exporting = ref(false)
  const saveOnDesktop = window.eegSystem?.saveDiagnosticsBundle
  let controller: AbortController | undefined
  let feedback: ReturnType<typeof AppMessage> | undefined
  let alive = true

  function finish(message: string, missing: LogSource[], auditIncomplete = false) {
    const warnings = []
    if (missing.length) warnings.push(`部分日志无法读取：${missing.map(key => logSources[key]).join('、')}`)
    if (auditIncomplete) warnings.push('部分行为日志可能缺失')
    feedback = warnings.length
      ? AppMessage('warning', `${message}。${warnings.join('。')}。`)
      : AppMessage('success', message)
  }

  function fail(code: Failure) {
    if (code === 'session') window.dispatchEvent(new Event('eeg:session-expired'))
    else {
      const message = kind === 'all' && code === 'range' ? '请选择有效或更短的时间范围后重试。' : errors[code]
      feedback = AppMessage('error', kind === 'system' ? message.replace('日志包', '诊断包') : message)
    }
  }

  async function exportBundle(resolve: () => DiagnosticRange | undefined) {
    if (exporting.value) return
    feedback?.close()
    const selected = resolve()
    if (!selected) return
    exporting.value = true
    const generation = getSessionGeneration()
    const current = () => alive && isSessionGenerationCurrent(generation)
    try {
      if (saveOnDesktop) {
        const response = await saveOnDesktop(selected, kind)
        if (!current()) return
        if (response.status === 'failed') fail(response.code)
        if (response.status === 'saved') finish(`已保存 ${response.filename}`, response.missingSources, response.auditIncomplete)
        return
      }
      controller = new AbortController()
      const { blob, missingSources, auditIncomplete } = await diagnosticsApi.bundle(selected, controller.signal, kind)
      if (!current()) return
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = kind === 'all' ? 'eeg-all-logs.zip' : 'eeg-diagnostics.zip'
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
      finish(kind === 'all' ? '已开始下载全部日志' : '已开始下载诊断包', missingSources, auditIncomplete)
    } catch (error) {
      if (current() && !hasGlobalRequestFeedback(error)) {
        fail((error instanceof ApiError && responseErrors[error.status]) || 'generate')
      }
    } finally {
      controller = undefined
      exporting.value = false
    }
  }

  onUnmounted(() => {
    alive = false
    controller?.abort()
    feedback?.close()
  })
  return { exporting, exportBundle }
}
