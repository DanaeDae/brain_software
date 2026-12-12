import { ApiError, getSessionGeneration, isSessionGenerationCurrent, request, withRequestTimeout } from './client'

export interface SpectralSelection {
  start_seconds: number
  analysis_seconds: number
  channels: string[]
  window_seconds: number
  overlap_percent: number
}

export interface ReportFields {
  institution: string
  comment: string
  doctor: string
}

export interface SpectralReport {
  number: string
  institution: string
  patient_name: string
  examination_number: string
  generated_at: number
  recorded_at: number
  sex_age: string
  source_label: string | null
  parameters: [string, string][]
  summary: { label: string; range: string; absolute: number | null; relative: number | null }[]
  regions: { label: string; powers: (number | null)[]; theta_beta: number | null; alpha_beta: number | null }[]
  charts: { psd: string; relative: string; topography: string }
}

type SpectralJob = { id: string; progress?: number } & (
  { state: 'pending' } | { state: 'ready'; report: SpectralReport } | { state: 'failed'; message?: string }
)

function recordPath(patientId: string, recordId: number) {
  return `/patients/${encodeURIComponent(patientId)}/records/${recordId}`
}

function jobPath(id: string) {
  return `/spectral-reports/${encodeURIComponent(id)}`
}

const maxPdfBytes = 16 * 1024 * 1024

export const spectralReportsApi = {
  options(patientId: string, recordId: number, signal: AbortSignal) {
    return request<SpectralSelection>(`${recordPath(patientId, recordId)}/spectral-report-options`, { signal })
  },
  create(patientId: string, recordId: number, selection: SpectralSelection, id: string) {
    return request<SpectralJob>(`${recordPath(patientId, recordId)}/spectral-reports`, {
      method: 'POST', body: JSON.stringify({ ...selection, request_id: id }),
    })
  },
  status(id: string, signal: AbortSignal) {
    return request<SpectralJob>(jobPath(id), { signal })
  },
  discard(id: string) {
    return request<void>(jobPath(id), {
      method: 'DELETE', notifySessionExpiry: false, notifyServiceUnavailable: false,
      // Discard runs on dialog close, including after an already reported request failure.
      timeoutMs: null, signal: AbortSignal.timeout(10_000),
    })
  },
  async pdf(id: string, fields: ReportFields, signal: AbortSignal) {
    const { url } = await request<{ url: string }>(`${jobPath(id)}/pdf`, {
      method: 'POST', body: JSON.stringify(fields), signal,
    })
    if (!url.startsWith(`/api${jobPath(id)}/pdf/`) || !/^\/api\/spectral-reports\/[\w-]+\/pdf\/[\w-]+\/download$/.test(url)) {
      throw new Error('报告下载地址无效，请重试。')
    }
    return url
  },
  readPdf(url: string, signal: AbortSignal) {
    const session = getSessionGeneration()
    return withRequestTimeout(async requestSignal => {
      const response = await fetch(url, {
        credentials: 'same-origin', cache: 'no-store', redirect: 'error', signal: requestSignal,
      })
      if (response.status === 401 && isSessionGenerationCurrent(session))
        window.dispatchEvent(new Event('eeg:session-expired'))
      const length = Number(response.headers.get('content-length'))
      if (!response.ok || response.headers.get('content-type')?.split(';')[0]?.trim() !== 'application/pdf'
        || !Number.isSafeInteger(length) || length < 6 || length > maxPdfBytes) {
        await response.body?.cancel()
        throw new ApiError(response.status, '无法读取报告 PDF，请重试。')
      }
      const bytes = new Uint8Array(await response.arrayBuffer())
      if (bytes.byteLength !== length) throw new Error('报告 PDF 内容不完整，请重试。')
      return bytes
    }, { signal })
  },
}
