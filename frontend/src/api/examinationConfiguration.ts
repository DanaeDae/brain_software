import { request } from './client'
import type { DeviceInfo, DeviceInput, RecordConfiguration } from '../types/examinationConfiguration'
export const configurationApi = {
  devices: (options?: { signal?: AbortSignal; notifySessionExpiry?: boolean }) =>
    request<DeviceInfo[]>('/devices?include_disabled=true', options),
  saveDevice: (values: DeviceInput, id?: number) => request<DeviceInfo>(id === undefined ? '/devices' : `/devices/${id}`, { method: id === undefined ? 'POST' : 'PUT', body: JSON.stringify(values) }),
  recordConfiguration: (patientId: string, recordId: number) => request<RecordConfiguration>(`/patients/${encodeURIComponent(patientId)}/records/${recordId}/configuration`),
}
