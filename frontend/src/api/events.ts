import { request } from './client'
import type { EventDefinition, EventDefinitionBatch, PlaybackEventMarker, MarkerPage, MarkerCreate, MarkerMove, MarkerDelete, MarkerQuery } from '../types/events'
const base = (patient: string, record: number) => `/patients/${encodeURIComponent(patient)}/records/${record}/markers`
const body = (method: string, value: unknown) => ({ method, body: JSON.stringify(value) })
export const EVENT_DEFINITIONS_CHANGED = 'eeg:event-definitions-changed'
export const eventsApi = {
  listDefinitions: (signal?: AbortSignal) => request<EventDefinition[]>('/settings/events', { signal }),
  async saveDefinitions(batch: EventDefinitionBatch) {
    const rows = await request<EventDefinition[]>('/settings/events/batch', body('POST', batch))
    window.dispatchEvent(new Event(EVENT_DEFINITIONS_CHANGED))
    return rows
  },
  listMarkers: (patient: string, record: number, query: MarkerQuery, signal?: AbortSignal) => request<MarkerPage>(`${base(patient, record)}?${new URLSearchParams(Object.entries(query).filter(([, v]) => v !== undefined).map(([k, v]) => [k, String(v)]))}`, { signal }),
  createMarker: (patient: string, record: number, values: MarkerCreate) => request<PlaybackEventMarker>(base(patient, record), body('POST', values)),
  moveMarker: (patient: string, record: number, uid: string, values: MarkerMove) => request<PlaybackEventMarker>(`${base(patient, record)}/${uid}`, body('PATCH', values)),
  deleteMarker: (patient: string, record: number, uid: string, values: MarkerDelete) => request<void>(`${base(patient, record)}/${uid}`, body('DELETE', values)),
}
