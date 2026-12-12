import { ApiError, request } from './client'
import type { AuditEvent } from './audit'

export type LogSource = 'client' | 'backend'
export type LogLevel = 'info' | 'warning' | 'error'
export type SaveOutcome = 'saved' | 'partial' | 'failed' | 'unknown'
export interface DiagnosticRange { from: string; to: string }
export type LogBundleKind = 'system' | 'all'
export interface DiagnosticEvent {
  occurred_at: string
  source: LogSource
  level: LogLevel
  summary: string
  save_result: SaveOutcome | null
}
export interface DiagnosticPage {
  items: DiagnosticEvent[]
  total: number
  missing_sources: LogSource[]
  coverage_from: string | null
  coverage_to: string | null
}
export type DiagnosticSaveResult =
  | { status: 'saved'; filename: string; missingSources: LogSource[]; auditIncomplete?: boolean }
  | { status: 'cancelled' }
  | { status: 'failed'; code: 'session' | 'forbidden' | 'range' | 'busy' | 'generate' | 'save' }

interface Query extends DiagnosticRange {
  source: LogSource | ''
  level: LogLevel | ''
  page: number
  pageSize: number
}

export type MergedLog =
  | { kind: 'behavior'; event: Pick<AuditEvent, 'occurred_at' | 'actor_type' | 'actor' | 'source' | 'action' | 'result'> }
  | { kind: 'system'; event: DiagnosticEvent }

export interface MergedLogPage {
  items: MergedLog[]
  total: number
  missing_sources: LogSource[]
  audit_incomplete: boolean
}

export const diagnosticsApi = {
  events(query: Query, signal: AbortSignal) {
    const params = new URLSearchParams({
      from: query.from, to: query.to, page: String(query.page), page_size: String(query.pageSize),
    })
    if (query.source) params.set('source', query.source)
    if (query.level) params.set('level', query.level)
    return request<DiagnosticPage>(`/admin/diagnostics/events?${params}`, { signal })
  },
  allEvents(range: DiagnosticRange, page: number, pageSize: number, signal: AbortSignal) {
    const params = new URLSearchParams({ ...range, page: String(page), page_size: String(pageSize) })
    return request<MergedLogPage>(`/admin/logs/events?${params}`, { signal })
  },
  async bundle({ from, to }: DiagnosticRange, signal: AbortSignal, kind: LogBundleKind = 'system') {
    const params = new URLSearchParams({ from, to })
    const endpoint = kind === 'all' ? 'logs' : 'diagnostics'
    const response = await fetch(`/api/admin/${endpoint}/bundle?${params}`, {
      credentials: 'same-origin',
      cache: 'no-store',
      signal: AbortSignal.any([signal, AbortSignal.timeout(30_000)]),
    })
    if (!response.ok) throw new ApiError(response.status, '无法生成诊断包，请重试。')
    const missingSources = (response.headers.get('X-EEG-Diagnostics-Missing-Sources') ?? '')
      .split(',').filter((source): source is LogSource => source === 'client' || source === 'backend')
    const auditIncomplete = response.headers.get('X-EEG-Audit-Incomplete') === '1'
    return { blob: await response.blob(), missingSources, auditIncomplete }
  },
}
