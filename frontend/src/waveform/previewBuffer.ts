import type { PlaybackSamples } from '../api/playback'
import type { SampleBatch } from '../types/acquisition'

const FILTERED_WINDOW_SECONDS = 20
export const LIVE_PREVIEW_HISTORY_SECONDS = FILTERED_WINDOW_SECONDS + 1

export function readPreviewWindow(data: ArrayBuffer, channelCount: number, sampleRate: number): PlaybackSamples | undefined {
  const header = 16
  if (data.byteLength < header) return
  const view = new DataView(data)
  const first_sample_index = Number(view.getBigUint64(0, true))
  const sample_count = view.getUint32(8, true)
  if (view.getUint32(12, true) !== channelCount || !sample_count || sample_count > FILTERED_WINDOW_SECONDS * sampleRate ||
      !Number.isSafeInteger(first_sample_index + sample_count) ||
      data.byteLength !== header + channelCount * sample_count * Float32Array.BYTES_PER_ELEMENT) return
  // The Electron and browser targets use little-endian float32 on supported platforms.
  const eeg = Array.from({ length: channelCount }, (_, channel) => new Float32Array(
    data, header + channel * sample_count * Float32Array.BYTES_PER_ELEMENT, sample_count,
  ))
  return { first_sample_index, sample_count, eeg }
}

// Keep history preceding the incoming window, including when a new segment starts short.
export function retainPreviewPrefix(chunks: PlaybackSamples[], first: number, count: number): PlaybackSamples[] {
  const prefix: PlaybackSamples[] = []
  for (const chunk of chunks) {
    const start = Math.max(first - count, chunk.first_sample_index)
    const chunkEnd = chunk.first_sample_index + chunk.sample_count
    const end = Math.min(first, chunkEnd)
    if (end <= start) continue
    if (start === chunk.first_sample_index && end === chunkEnd) {
      prefix.push(chunk)
      continue
    }
    prefix.push({ first_sample_index: start, sample_count: end - start,
      eeg: chunk.eeg.map(channel => channel.slice(start - chunk.first_sample_index, end - chunk.first_sample_index)) })
  }
  return prefix
}

export class PreviewBuffer {
  private batches: SampleBatch[] = []
  constructor(private readonly seconds = 10) {}
  append(batch: SampleBatch, sampleRate: number) {
    const last = this.batches.at(-1)
    if (last?.session_id !== batch.session_id) this.clear()
    if (last && last.session_id === batch.session_id && last.batch_sequence >= batch.batch_sequence) return
    this.batches.push(batch)
    const lower = batch.first_sample_index + batch.sample_count - sampleRate * this.seconds
    while (this.batches.length && this.batches[0]!.first_sample_index + this.batches[0]!.sample_count <= lower) this.batches.shift()
  }
  visible() { return this.batches }
  clear() { this.batches = [] }
}
