export type ExportFormat = 'edf' | 'bdf'
export type ExportStage = 'validating' | 'scanning' | 'writing' | 'verifying' | 'packing'
export interface ExportJobView {
  job_id: string
  record_id: number
  record_count?: number
  completed_count?: number
  current_record_id?: number | null
  format: ExportFormat
  state: ExportStage | 'ready' | 'failed' | 'cancelled'
  stage: ExportStage | null
  progress: number
  filename?: string | null
  estimated_bytes?: number | null
  size_bytes?: number | null
  warnings: string[]
  error?: { code: string; message: string } | null
}
