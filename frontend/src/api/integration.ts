import { request } from './client'
export type IntegrationConfig = { enabled: boolean; status: 'stopped' | 'running' | 'error'; addresses: string[]; error: string | null }
export type IntegrationClient = { id: number; name: string; token_hint: string; active: boolean; created_at: number; last_used_at: number | null; expires_at: number | null }
export type IntegrationClientInput = { name: string; expires_at: number | null }
const path = '/admin/integration'
export const integrationApi = {
  documentation: () => request<IntegrationDocumentation>(`${path}/documentation`),
  config: () => request<IntegrationConfig>(`${path}/config`),
  setEnabled: (enabled: boolean) => request<IntegrationConfig>(`${path}/config`, { method: 'PUT', body: JSON.stringify({ enabled }) }),
  clients: () => request<IntegrationClient[]>(`${path}/clients`),
  create: (input: IntegrationClientInput) => request<IntegrationClient & { token: string }>(`${path}/clients`, { method: 'POST', body: JSON.stringify(input) }),
  edit: (id: number, input: IntegrationClientInput) => request<IntegrationClient>(`${path}/clients/${id}`, { method: 'PUT', body: JSON.stringify(input) }),
  setActive: (id: number, active: boolean) => request<IntegrationClient>(`${path}/clients/${id}/active`, { method: 'PUT', body: JSON.stringify({ active }) }),
  rotate: (id: number) => request<IntegrationClient & { token: string }>(`${path}/clients/${id}/rotate`, { method: 'POST' }),
}

export type IntegrationDocumentation = {
  title: string; version: string; date: string; base_url: string; method: string; path: string; summary: string
  notes: string[]
  parameters: { name: string; location: string; required: string; description: string }[]
  response: { name: string; description: string }[]
  errors: { name: string; description: string }[]
  error_example: string
  examples: { language: string; instructions: string; code: string }[]
}
