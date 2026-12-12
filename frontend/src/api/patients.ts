import type { Examination, PatientDetail, PatientFilters, PatientInput, PatientPage, RecordDetail, RecordFilters, RecordPage } from '../types/patients'
import { request } from './client'

export function emptyFilters(): PatientFilters {
  return { keyword: '', patient_id: '', name: '', created_from: '', created_to: '', assessment_from: '', assessment_to: '' }
}

export function downloadUrl(patientId: string, recordId: number): string {
  return `/api/patients/${encodeURIComponent(patientId)}/records/${recordId}/download`
}

export const patientsApi = {
  list(filters: PatientFilters, page: number, pageSize = 20) {
    const query = new URLSearchParams({ page: String(page), page_size: String(pageSize) })
    for (const [key, value] of Object.entries(filters)) if (value) query.set(key, value)
    return request<PatientPage>(`/patients?${query}`)
  },
  update: (id: string, values: PatientInput) => request<PatientDetail>(`/patients/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(values) }),
  detail: (id: string) => request<PatientDetail>(`/patients/${encodeURIComponent(id)}`),
  nextId: (signal?: AbortSignal) => request<{ id: string }>('/patients/next-id', { signal }),
  create: (values: PatientInput, options: { requestKey?: string; confirmDuplicate?: boolean } = {}) => request<PatientDetail>(`/patients${options.confirmDuplicate ? '?confirm_duplicate=true' : ''}`, { method: 'POST', body: JSON.stringify(values), headers: options.requestKey ? { 'X-Idempotency-Key': options.requestKey } : {} }),
  remove: (ids: string[]) => request<void>('/patients/delete', { method: 'POST', body: JSON.stringify({ ids }) }),
  records: (id: string) => request<Examination[]>(`/patients/${encodeURIComponent(id)}/records`),
  allRecords(filters: RecordFilters, page: number, pageSize = 20) {
    const query = new URLSearchParams({ page: String(page), page_size: String(pageSize) })
    for (const [key, value] of Object.entries(filters)) if (value) query.set(key, value)
    return request<RecordPage>(`/patients/records?${query}`)
  },
  recordDetail: (id: string, recordId: number, signal?: AbortSignal) => request<RecordDetail>(`/patients/${encodeURIComponent(id)}/records/${recordId}`, { signal }),
  removeRecord: (id: string, recordId: number) => request<void>(`/patients/${encodeURIComponent(id)}/records/${recordId}`, { method: 'DELETE' }),
  checkDownload: (id: string, recordId: number) => request<void>(downloadUrl(id, recordId).slice(4), { method: 'HEAD' }),
}
