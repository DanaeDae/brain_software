import type { EventDefinition } from './events'

export type AcquisitionSource = 'ab32_test'
export type RecordingSource = AcquisitionSource | 'synthetic'
export type ChannelInputType = 'normal' | 'test'

export interface ChannelInputState {
  input_types: ChannelInputType[]
  confirmed: boolean
}

export interface Ab32TestSettings {
  device_id: number
  sample_rate_hz: number
  gain: number
  reference: 'ears' | 'cpz' | 'average' | 'custom'
  custom_reference?: string
}

export interface LiveMarkerInput {
  marker_uid: string
  event_uid: string
  event_version: number
}

export interface LiveMarker {
  sample_index: number
  event: LiveMarkerInput & Pick<EventDefinition, 'name' | 'code' | 'color'>
}

export interface DeviceDescriptor {
  channels: { id: string; name: string; unit: string }[]
  sample_rate_hz: number
  capabilities: Record<string, boolean>
}
export interface SampleBatch {
  session_id: string
  batch_sequence: number
  first_sample_index: number
  sample_count: number
  timestamps: number[]
  eeg: number[][]
  gaps: { sample_index: number }[]
  preview_skipped_batches: number
}

export const previewNotchLabels = {
  off: '关闭陷波',
  power50: '工频 50 Hz',
  narrow50: '窄带工频陷波 48–52 Hz',
} as const

export const bandpassOrders = [1, 2, 3, 4] as const
export type BandpassOrder = typeof bandpassOrders[number]
export const defaultBandpassOrder: BandpassOrder = 4

export interface PreviewFilterSettings {
  notch: keyof typeof previewNotchLabels
  low_hz?: number
  high_hz?: number
  bandpass_order?: BandpassOrder
}

export interface AcquisitionSession {
  id: string
  examination_code?: string | null
  patient_id: string
  source_type: AcquisitionSource
  state: 'preparing' | 'ready' | 'recording' | 'pausing' | 'paused' | 'resuming' | 'stopping'
    | 'completed' | 'cancelled' | 'failed' | 'interrupted'
  descriptor: DeviceDescriptor | null
  snapshot: { duration_minutes?: number | null; preview_filters?: PreviewFilterSettings | null; gain?: number | null; device_id?: number } | null
  started_at: number | null
  ended_at: number | null
  paused_at?: number | null
  paused_seconds?: number
  pause_revision?: number
  error?: { code: string; message: string; cleanup_warning?: string } | null
}
