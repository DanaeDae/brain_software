import type { Credentials, User } from '../types/auth'
import { request } from './client'

export const authApi = {
  setDebugMode: (enabled: boolean) => request<User>('/auth/debug-mode', {
    method: 'PUT', body: JSON.stringify({ enabled }),
  }),
  login: (credentials: Credentials) => request<User>('/auth/login', {
    method: 'POST', body: JSON.stringify(credentials),
  }),
  me: () => request<User>('/auth/me'),
  changePassword: (current_password: string, new_password: string) => request<void>('/auth/change-password', {
    method: 'POST', body: JSON.stringify({ current_password, new_password }),
  }),
  logout: (reason: 'manual' | 'idle' = 'manual') => request<void>('/auth/logout', {
    method: 'POST', headers: { 'X-EEG-Logout-Reason': reason },
  }),
}
