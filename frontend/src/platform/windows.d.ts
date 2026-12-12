export interface WindowState {
  desktop: boolean
  available: boolean
  busy: boolean
  topmost: boolean
  maximized: boolean
  minimized: boolean
  error: string
}
export interface WindowControls {
  connect(): Promise<WindowState>
  loadBootstrap(url: string): Promise<void>
  setWorkspaceMode(workspace: boolean): Promise<void>
  getState(): WindowState
  subscribe(listener: (state: WindowState) => void): () => void
  toggleTopmost(): Promise<void>
  minimize(): Promise<void>
  toggleMaximize(): Promise<void>
  drag(isActive?: () => boolean): Promise<void>
  close(): Promise<void>
  setCloseGuard(guard: () => Promise<boolean>): void
  hide(): Promise<void>
  dispose(): void
}
export function createWindowControls(options?: { getBridge?: () => unknown; timeoutMs?: number; storage?: () => Storage | undefined; getWindowSize?: () => { width: number; height: number } }): WindowControls
export const windows: WindowControls
