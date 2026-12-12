import type { RecordingSource } from './acquisition'

export type Sex = 'male' | 'female' | 'unknown'

export interface PatientInput {
  name: string
  birth_date: string
  sex: Sex
  disease_type: string
  onset_date: string | null
  clinical_notes: string
}

export interface PatientSummary {
  patient_code?: string
  patient_uid?: string
  id: string
  name: string
  display_name?: string
  birth_date: string
  sex: Sex
  disease_type: string
  created_at: number
  last_assessment_at: number | null
}

export interface PatientDetail extends PatientSummary {
  onset_date: string | null
  clinical_notes: string
}

export interface PatientFilters {
  keyword?: string
  patient_id: string
  name: string
  created_from: string
  created_to: string
  assessment_from: string
  assessment_to: string
}

export interface PatientPage {
  items: PatientSummary[]
  total: number
  page: number
  page_size: number
}

export interface Examination {
  patient_code?: string
  patient_uid?: string
  examination_uid?: string
  source_type?: 'legacy' | 'device' | RecordingSource
  id: number
  device_name: string
  eeg_number: string
  recorded_at: number
  ended_at: number
  duration_seconds: number
  channel_count: number
  sample_rate: number
  filename: string
  size_bytes: number
  available: boolean
  patient_id?: string
  patient_name?: string
}

export interface RecordDetail extends Examination { file_path: string | null }

export interface RecordFilters {
  keyword?: string
  patient_id: string
  patient_name: string
  eeg_number: string
  device_name: string
  recorded_from: string
  recorded_to: string
}

export interface RecordPage { items: Examination[]; total: number; page: number; page_size: number }
