export interface BackendState {
  status: 'waitingBridge' | 'starting' | 'connecting' | 'ready' | 'failed'
  message: string
  baseUrl: string
  frontendUrl: string
  backendUrl: string | null
  databasePath: string | null
  checkedAt: number | null
  lastSuccessAt: number | null
  connectedAt: number | null
  latencyMs: number | null
  error: string
}
export interface BackendConnection {
  connect(): Promise<void>
  retry(): Promise<void>
  getState(): BackendState
  subscribe(listener: (state: BackendState) => void): () => void
  dispose(): void
}
export function createBackendConnection(options?: Record<string, unknown>): BackendConnection
