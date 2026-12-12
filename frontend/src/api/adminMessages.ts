import { request } from './client'

export interface AdminMessage {
  id: string
  kind: 'disk_low' | 'disk_full' | 'disk_write_failed' | 'service' | 'audit' | 'audit_gap'
  resource: string
  active: boolean
  read: boolean
  first_at: string
  last_at: string
  resolved_at: string | null
  count: number
  details: { available_bytes?: number; affected_from?: string; missing_count?: number; state?: string; event?: string }
}

interface MessagePage { items: AdminMessage[]; total: number; unread: number }
export interface AdminMessageFilters {
  active?: boolean
  read?: boolean
  kind?: AdminMessage['kind']
}

export const adminMessagesApi = {
  list(page: number, pageSize: number, filters: AdminMessageFilters = {}, signal?: AbortSignal) {
    const query = new URLSearchParams({ page: String(page), page_size: String(pageSize) })
    if (typeof filters.active === 'boolean') query.set('active', String(filters.active))
    if (typeof filters.read === 'boolean') query.set('read', String(filters.read))
    if (filters.kind) query.set('kind', filters.kind)
    return request<MessagePage>(`/admin/messages?${query}`, { signal })
  },
  markRead: (id: string) => request<void>(`/admin/messages/${encodeURIComponent(id)}/read`, { method: 'PUT' }),
}
