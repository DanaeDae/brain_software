import { request } from './client'
import type { SystemControlsState, SystemDisplay, SystemVolume } from '../types/settings'
export const systemControlsApi = {
  read: () => request<SystemControlsState>('/system/controls'),
  volume: (value: number, device_id: string) => request<SystemVolume>('/system/controls/volume', { method: 'PUT', body: JSON.stringify({ value, device_id }) }),
  brightness: (value: number, display_id: string) => request<SystemDisplay>('/system/controls/brightness', { method: 'PUT', body: JSON.stringify({ value, display_id }) }),
}
