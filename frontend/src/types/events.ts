export interface EventAudit {
  version: number; created_by: number | null; created_at: number
  updated_by: number | null; updated_at: number | null; deleted_by: number | null; deleted_at: number | null
}
export interface EventDefinition extends EventAudit {
  event_uid: string; name: string; code: string; color: string; type: 'preset' | 'custom'
}
export type EventDefinitionCreate = Pick<EventDefinition, 'event_uid' | 'name' | 'code' | 'color'>
export interface EventDefinitionBatch {
  created: EventDefinitionCreate[]
  updated: (EventDefinitionCreate & { version: number })[]
  deleted: { event_uid: string; version: number }[]
}
export interface PlaybackEventMarker extends EventAudit {
  marker_uid: string; examination_uid: string; event_uid: string; sample_index: number
  event_name_snapshot: string; event_code_snapshot: string; event_color_snapshot: string; created_by: number
}
export type WaveformEventMarker = Pick<PlaybackEventMarker,
  'marker_uid' | 'sample_index' | 'event_name_snapshot' | 'event_color_snapshot' | 'version'>
export interface MarkerPage { items: PlaybackEventMarker[]; next_cursor: string | null }
export interface MarkerCreate { marker_uid: string; event_uid: string; event_version: number; sample_index: number }
export interface MarkerMove { version: number; sample_index: number }
export interface MarkerDelete { version: number }
export interface MarkerQuery { start_sample: number; end_sample: number; limit?: number; cursor?: string }
