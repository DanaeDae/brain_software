import { computed, readonly, shallowRef } from 'vue'
import { createBackendConnection } from '../platform/backend.js'
import { windows } from '../platform/windows.js'

// The main application window owns backend startup and recovery.
const local = location.protocol === 'file:'
const connection = createBackendConnection({
  canStart: true,
  reconnectNative: window.eegSystem?.reconnectBackend,
  onBackendExited: (listener: () => void) => window.eegSystem?.onBackendExited?.(listener),
  navigateBootstrap: (url: string) => windows.loadBootstrap(url),
  resumeHash: () => local ? new URLSearchParams(location.search).get('resume') : location.hash,
})
const state = shallowRef(connection.getState())
connection.subscribe(value => { state.value = value })
let started: Promise<void> | undefined

export const backendService = {
  state: readonly(state),
  ready: computed(() => state.value.status === 'ready' && !local),
  local,
  start: () => started ??= connection.connect(),
  retry: () => connection.retry(),
  dispose: () => connection.dispose(),
}
