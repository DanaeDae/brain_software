export interface DeviceInput {
  name: string
  device_type: string
  serial_number: string | null
  ip_address: string | null
  channel_count: number
  default_sample_rate: number
  connection_port?: number | null
  disabled: boolean
}
export interface DeviceInfo extends Omit<DeviceInput, 'disabled'> {
  id: number
  ab32_udn?: string | null
  created_at: number
  updated_at: number
  disabled_at: number | null
  connection_port: number | null
  connection_status: 'not_connected'
  connection_supported: false
}
export interface DeviceSnapshot extends Omit<DeviceInput, 'disabled' | 'connection_port'> {
  schema_version: 1; actual_channel_count: number; actual_sample_rate: number
}
export interface RecordConfiguration {
  device_id: number | null
  device_snapshot: DeviceSnapshot | null
  legacy_device_name: string
  channel_count: number
  sample_rate: number
}
