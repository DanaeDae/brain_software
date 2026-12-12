import { request } from './client'
import type { InstitutionInfo, InstitutionInput, ReleaseInfo, ScreenCalibrationInfo, ScreenCalibrationInput, AcquisitionBoxInfo, AcquisitionBoxInput, MontageInput, MontageScheme } from '../types/settings'
import type { AcquisitionBoxCandidate, AcquisitionBoxStatus } from '../types/settings'
import type { DeviceInfo } from '../types/examinationConfiguration'

export const getInstitution = () => request<InstitutionInfo>('/settings/institution')
export const saveInstitution = (values: InstitutionInput) => request<InstitutionInfo>('/settings/institution', {
  method: 'PUT', body: JSON.stringify(values),
})
export const getSystemInfo = () => request<ReleaseInfo>('/system/info')

export const getScreenCalibrations = () => request<ScreenCalibrationInfo[]>('/settings/screen-calibrations')
export const putScreenCalibration = (values: ScreenCalibrationInput) => request<ScreenCalibrationInfo>('/settings/screen-calibrations', {
  method: 'PUT', body: JSON.stringify(values),
})
export const importScreenCalibrations = (items: ScreenCalibrationInput[]) => request<ScreenCalibrationInfo[]>('/settings/screen-calibrations/import', {
  method: 'POST', body: JSON.stringify({ items }),
})
type AcquisitionRequestOptions = { signal?: AbortSignal; notifySessionExpiry?: boolean }
export const getAcquisitionBox = (options?: AcquisitionRequestOptions) =>
  request<AcquisitionBoxInfo>('/settings/acquisition-box', options)
export const saveAcquisitionBox = (values: AcquisitionBoxInput) => request<AcquisitionBoxInfo>('/settings/acquisition-box', {
  method: 'PUT', body: JSON.stringify(values),
})
export const unpairAcquisitionBox = (expectedId: number) => request<AcquisitionBoxInfo>(
  `/settings/acquisition-box/pairing?expected_paired_device_id=${expectedId}`, { method: 'DELETE' },
)
export const ACQUISITION_BOX_HTTP_PORT = 80

export const searchAcquisitionBoxes = (ip: string | null, signal?: AbortSignal) =>
  request<AcquisitionBoxCandidate[]>('/settings/acquisition-box/search', {
    method: 'POST', signal, body: JSON.stringify({ ip_address: ip, connection_port: ACQUISITION_BOX_HTTP_PORT }),
  })
export const pairAcquisitionBox = (candidate: AcquisitionBoxCandidate, expectedId: number | null) =>
  request<{ settings: AcquisitionBoxInfo; device: DeviceInfo; battery_pct: number | null }>('/settings/acquisition-box/pairing', {
    method: 'POST', body: JSON.stringify({
      ip_address: candidate.ip_address, connection_port: ACQUISITION_BOX_HTTP_PORT,
      serial_number: candidate.serial_number, udn: candidate.udn, expected_paired_device_id: expectedId,
    }),
  })
export const getAcquisitionBoxStatus = (
  input: { include_battery: boolean } | { confirm_only: true; probe_id: string },
  signal?: AbortSignal, notifySessionExpiry = true,
) =>
  request<AcquisitionBoxStatus>('/settings/acquisition-box/status', {
    method: 'POST', signal, notifySessionExpiry, body: JSON.stringify(input),
  })

export type ImpedanceState = 'OK' | 'WARN' | 'BAD' | 'OPEN' | 'SAT' | 'RAIL' | 'REF!' |
  'OFF' | 'SHORT' | 'TEST' | 'MUX' | 'NONE'
export interface ImpedanceResult {
  window_seq: number
  kohm: (number | null)[]
  state: ImpedanceState[]
}
const impedancePath = '/settings/acquisition-box/impedance'
export const startAcquisitionBoxImpedance = (deviceId: number, sessionId: string) =>
  request<void>(impedancePath, {
    method: 'POST', body: JSON.stringify({ device_id: deviceId, session_id: sessionId }),
  })
export const readAcquisitionBoxImpedance = (sessionId: string, signal: AbortSignal) =>
  request<{ reading: ImpedanceResult | null }>(`${impedancePath}/${sessionId}`, { signal })
export const stopAcquisitionBoxImpedance = (sessionId: string) =>
  request<void>(`${impedancePath}/${sessionId}`, { method: 'DELETE', keepalive: true, timeoutMs: 22_000 })

export type AcquisitionBoxDiagnostic = 'firmware' | 'description' | 'overview' | 'wifi' | 'board' |
  'battery' | 'device_log' | 'tcp_status' | 'version' | 'registers'

export const readAcquisitionBoxDiagnostic = (operation: AcquisitionBoxDiagnostic, signal: AbortSignal) =>
  request<{ operation: AcquisitionBoxDiagnostic; elapsed_ms: number; data: Record<string, unknown> }>(
    `/settings/acquisition-box/diagnostics/${operation}`, { method: 'POST', signal },
  )

export type AcquisitionBoxConnectionState = 'connected' | 'connect_failed' | 'manual_disconnect' |
  'probe_failed' | 'probe_recovered' | 'probe_lost' | 'pairing_changed'

export function recordAcquisitionBoxConnection(deviceId: number, state: AcquisitionBoxConnectionState, probeId?: string) {
  void request<void>('/settings/acquisition-box/connection-event', {
    method: 'POST', notifySessionExpiry: false,
    body: JSON.stringify({ device_id: deviceId, state, probe_id: probeId }),
  }).catch(() => {})
}

export const getMontageSchemes = () => request<MontageScheme[]>('/settings/montages')
export const saveMontageScheme = (id: string, values: MontageInput) => request<MontageScheme>(`/settings/montages/${id}`, {
  method: 'PUT', body: JSON.stringify(values),
})
export const deleteMontageScheme = (id: string, version: number) =>
  request<void>(`/settings/montages/${id}?version=${version}`, { method: 'DELETE' })
