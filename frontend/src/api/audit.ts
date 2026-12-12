import { request } from './client'

export interface AuditEvent {
  seq: number
  occurred_at: string
  actor_type: 'account' | 'application' | 'anonymous' | 'system'
  actor: string
  source: string
  action: string
  object_type: string
  object_id: string
  result: string
  reason: string
}

export interface AuditPage {
  items: AuditEvent[]
  total: number
  coverage_from: string | null
  status: { state: string; affected_from: string | null; missing_count: number }
}

export type AuditFilters = Partial<Record<'from' | 'to' | 'actor' | 'source' | 'action' | 'object_id' | 'result', string>>

function params(filters: AuditFilters) {
  return new URLSearchParams(Object.entries(filters).filter((entry): entry is [string, string] => Boolean(entry[1])))
}

export const auditApi = {
  events(filters: AuditFilters, page: number, pageSize: number, signal: AbortSignal) {
    const query = params(filters)
    query.set('page', String(page))
    query.set('page_size', String(pageSize))
    return request<AuditPage>(`/admin/audit/events?${query}`, { signal })
  },
  verify: () => request<{ healthy: boolean }>('/admin/audit/verify', { method: 'POST' }),
  async export(filters: AuditFilters, signal: AbortSignal) {
    const response = await fetch(`/api/admin/audit/export?${params(filters)}`, {
      credentials: 'same-origin', cache: 'no-store', signal,
    })
    if (!response.ok) {
      const error = await response.json().catch(() => null)
      throw new Error(typeof error?.detail === 'string' ? error.detail : '审计记录暂时无法导出')
    }
    return response.blob()
  },
}
