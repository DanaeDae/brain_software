import { request } from './client'
import type {
  Ab32TestSettings, AcquisitionSession, ChannelInputState, ChannelInputType, LiveMarker,
  LiveMarkerInput, PreviewFilterSettings,
} from '../types/acquisition'
import type { EegChannelCount } from '../data/eegElectrodes'

const sessions = '/acquisition/sessions'
export const acquisitionApi = {
  exitStatus: () => request<{ active: boolean }>(`${sessions}/exit-status`),
  active: () => request<AcquisitionSession | null>(`${sessions}/active`),
  prepare: (
    patientId: string, requestKey: string, minutes: number | null, channelCount: EegChannelCount,
    ab32: Ab32TestSettings, previewFilters?: PreviewFilterSettings,
  ) =>
    request<AcquisitionSession>(sessions, {
      method: 'POST',
      body: JSON.stringify({
        patient_id: patientId, request_key: requestKey, duration_minutes: minutes, channel_count: channelCount,
        preview_filters: previewFilters,
        source_type: 'ab32_test', ...ab32,
      }),
    }),
  get: (id: string) => request<AcquisitionSession>(`${sessions}/${encodeURIComponent(id)}`, { notifyServiceUnavailable: false }),
  start: (id: string) => request<AcquisitionSession>(`${sessions}/${encodeURIComponent(id)}/start`, { method: 'POST' }),
  pause: (id: string) => request<AcquisitionSession>(`${sessions}/${encodeURIComponent(id)}/pause`, { method: 'POST', timeoutMs: 16_000 }),
  resume: (id: string) => request<AcquisitionSession>(`${sessions}/${encodeURIComponent(id)}/resume`, { method: 'POST' }),
  readChannelInputs: (id: string, signal: AbortSignal) =>
    request<ChannelInputState>(`${sessions}/${encodeURIComponent(id)}/channel-inputs`, { signal }),
  sendChannelInputs: (id: string, inputTypes: ChannelInputType[], signal: AbortSignal) =>
    request<ChannelInputState>(`${sessions}/${encodeURIComponent(id)}/channel-inputs`, {
      method: 'PUT', body: JSON.stringify({ input_types: inputTypes }), signal, timeoutMs: 14_000,
    }),
  stop: (id: string) => request<AcquisitionSession>(`${sessions}/${encodeURIComponent(id)}/stop`, { method: 'POST' }),
  mark: (id: string, marker: LiveMarkerInput) => request<LiveMarker>(`${sessions}/${encodeURIComponent(id)}/markers`, {
    method: 'POST', body: JSON.stringify(marker),
  }),
  stream(id: string) {
    const url = new URL(`/api${sessions}/${encodeURIComponent(id)}/stream`, location.href)
    url.protocol = location.protocol === 'https:' ? 'wss:' : 'ws:'
    return new WebSocket(url)
  },
}
