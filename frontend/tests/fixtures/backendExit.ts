import type { Page } from '@playwright/test'

type BackendExitTestWindow = Window & {
  notifyBackendExit?: () => void
  eegSystem?: object
}

export async function simulateBackendExit(page: Page) {
  await page.addInitScript(() => {
    const host = window as BackendExitTestWindow
    host.eegSystem = {
      onBackendExited(notify: () => void) {
        host.notifyBackendExit = notify
        return () => { delete host.notifyBackendExit }
      },
      information: async () => null,
      disk: async () => null,
    }
  })
  return () => page.evaluate(() => {
    const notify = (window as BackendExitTestWindow).notifyBackendExit
    if (!notify) throw new Error('Backend exit listener is unavailable')
    notify()
  })
}
