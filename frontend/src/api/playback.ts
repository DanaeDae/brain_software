import { request } from './client'
import type { DeviceDescriptor, RecordingSource } from '../types/acquisition'
import type { SpectrumFrame, SpectrumSource } from '../waveform/spectrum'
export interface PlaybackMetadata {
  patient_name: string
  eeg_number: string
  gain: number | null
  preview_filters_active?: boolean
  descriptor: DeviceDescriptor & { source_type: RecordingSource }
  sample_count: number
  first_timestamp?: number
  duration_seconds: number
  missing_sample_count?: number
}
export interface PlaybackSamples {
  first_sample_index: number
  sample_count: number
  eeg: (number[] | Float32Array | Float64Array)[]
  break_samples?: number[]
  pauses?: { sample_index: number; duration_seconds: number }[]
  paused_seconds_before?: number
}

async function decodePlaybackSamples(response: Response): Promise<PlaybackSamples> {
  if (!response.headers.get('content-type')?.startsWith('application/octet-stream')) return response.json()
  const buffer = await response.arrayBuffer()
  const invalid = () => new Error('回放数据格式无效，请重新打开回放。')
  if (buffer.byteLength < 4) throw invalid()
  const metadataLength = new DataView(buffer).getUint32(0, true)
  const end = 4 + metadataLength
  const offset = Math.ceil(end / 8) * 8
  if (offset > buffer.byteLength) throw invalid()
  let header: Omit<PlaybackSamples, 'eeg'> & { channel_count: number }
  try {
    header = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, metadataLength)))
  } catch {
    throw invalid()
  }
  if (!header || typeof header !== 'object') throw invalid()
  const { channel_count, ...metadata } = header
  const { sample_count, first_sample_index } = metadata
  const bytesPerChannel = sample_count * Float64Array.BYTES_PER_ELEMENT
  if (!Number.isInteger(channel_count) || channel_count < 1 || channel_count > 64 ||
      !Number.isInteger(sample_count) || sample_count < 1 || sample_count > 20_000 ||
      !Number.isSafeInteger(first_sample_index) || first_sample_index < 0 ||
      !Number.isSafeInteger(first_sample_index + sample_count) ||
      offset + channel_count * bytesPerChannel !== buffer.byteLength) throw invalid()
  // Read the same little-endian wire format as the live preview on supported hosts.
  const eeg = Array.from({ length: channel_count }, (_, i) =>
    new Float64Array(buffer, offset + i * bytesPerChannel, sample_count))
  return { ...metadata, eeg }
}

export const playbackApi = {
  metadata: (patient: string, record: number, signal: AbortSignal) => request<PlaybackMetadata>(`/patients/${encodeURIComponent(patient)}/records/${record}/playback`, { signal }),
  samples: (patient: string, record: number, start: number, count: number, signal: AbortSignal) =>
    request<PlaybackSamples>(`/patients/${encodeURIComponent(patient)}/records/${record}/playback/samples?start_sample=${start}&count=${count}&format=binary`, { signal, decode: decodePlaybackSamples }),
  spectrum: (patient: string, record: number, end: number, source: SpectrumSource, signal: AbortSignal) =>
    request<SpectrumFrame>(`/patients/${encodeURIComponent(patient)}/records/${record}/playback/fft?end_sample=${end}&source=${source}`, { signal }),
}
