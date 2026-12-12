import { getSessionGeneration, isSessionGenerationCurrent, request } from './client'

export type PlaybackOperation = 'playback_window' | 'playback_first_frame' | 'playback_seek_frame'
type PerformanceSummary =
  | { operation: PlaybackOperation; elapsed_ms: number }
  | { operation: 'live_preview'; window_ms: number; frames: number; max_frame_gap_ms: number; buffer_wait_ms: number }
  | { operation: 'export_admission'; elapsed_ms: number; retry_count: number; outcome: 'accepted' | 'cancelled' | 'failed' }
  | { operation: 'export_save'; elapsed_ms: number; outcome: 'saved' | 'cancelled' | 'failed'; export_diagnostic_id: string }

export function recordPerformance(summary: PerformanceSummary, generation = getSessionGeneration()) {
  if (!isSessionGenerationCurrent(generation)) return
  // The explicit signal times out quietly. Business requests keep their normal timeout feedback.
  void request('/diagnostics/performance', {
    method: 'POST', body: JSON.stringify(summary), signal: AbortSignal.timeout(1500), timeoutMs: null,
    notifySessionExpiry: false, notifyServiceUnavailable: false,
  }).catch(() => {})
}

export async function exportDiagnosticId(jobId: string) {
  if (!/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(jobId)) return
  const bytes = new TextEncoder().encode('eeg-export-diagnostics:v1:' + jobId)
  const digest = await crypto.subtle.digest('SHA-256', bytes)
  return Array.from(new Uint8Array(digest, 0, 16), byte => byte.toString(16).padStart(2, '0')).join('')
}
