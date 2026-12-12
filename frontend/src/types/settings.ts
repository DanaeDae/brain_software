
export interface InstitutionInput {
  institution_name: string
  department_name: string
}

export interface InstitutionInfo extends InstitutionInput {
  updated_at: number | null
  updated_by: number | null
}

export interface ReleaseInfo {
  product_version: string
  released_at: string | null
  update_history?: Array<{ version: string; released_at: string | null; changes: string[] }>
  components: {
    frontend: { version: string }
    backend: { version: string }
    desktop: { version: string | null }
  }
}

export interface SystemVolume {
  supported: boolean
  value: number | null
  muted: boolean | null
  device_id: string | null
  device_name: string | null
  reason: string
}
export interface SystemDisplay {
  id: string
  name: string
  supported: boolean
  value: number | null
  reason: string
}
export interface SystemControlsState {
  platform: string
  volume: SystemVolume
  displays: SystemDisplay[]
  brightness_reason: string
}

export interface ScreenCalibrationInput {
  context_key: string
  horizontal_px_per_mm: number | null
  vertical_px_per_mm: number | null
}
export interface ScreenCalibrationInfo extends ScreenCalibrationInput {
  updated_at: number
  updated_by: number | null
}
export interface AcquisitionBoxInput {
  search_ip: string | null
  search_port: number | null
}
export interface AcquisitionBoxInfo extends AcquisitionBoxInput {
  paired_device_id: number | null
  paired_at: number | null
  updated_at: number | null
  updated_by: number | null
}
export interface AcquisitionBoxCandidate {
  name: string
  device_type: 'AB-32'
  ip_address: string
  connection_port: 80
  serial_number: string
  udn: string
}
export interface AcquisitionBoxStatus {
  device_id: number | null
  online: boolean | null
  board_connected: boolean | null
  tcp_connected: boolean | null
  battery_pct: number | null
}

export type MontageReferenceMode = 'ears' | 'average' | 'custom'

export interface MontageInput {
  name: string
  channel_count: import('../data/eegElectrodes').EegChannelCount
  reference_mode: MontageReferenceMode
  custom_reference: string | null
  electrodes: import('../data/eegElectrodes').EegElectrodeName[]
  version: number
}

export interface MontageScheme extends MontageInput {
  id: string
}
