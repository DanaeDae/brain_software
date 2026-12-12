import { request } from './client'
import type { ExportFormat, ExportJobView } from '../types/exports'

export const exportApi = {
  create: (patientId: string, recordId: number, body: { format: ExportFormat; request_key: string }) =>
    request<ExportJobView>(`/patients/${encodeURIComponent(patientId)}/records/${recordId}/exports`, {
      method: 'POST', body: JSON.stringify(body),
    }),
  createBatch: (body: { records: { patient_id: string; record_id: number }[]; format: ExportFormat; request_key: string }) =>
    request<ExportJobView>('/exports/batch', { method: 'POST', body: JSON.stringify(body) }),
  get: (jobId: string) => request<ExportJobView>(`/exports/${encodeURIComponent(jobId)}`),
  cancel: (jobId: string) => request<ExportJobView>(`/exports/${encodeURIComponent(jobId)}`, { method: 'DELETE' }),
  downloadUrl: (jobId: string) => `/api/exports/${encodeURIComponent(jobId)}/download`,
}
