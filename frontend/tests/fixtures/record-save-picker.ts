import type { Page } from '@playwright/test'

export async function installRecordSavePicker(page: Page) {
  await page.addInitScript(() => {
    const state = {
      calls: [] as { suggestedName: string; active: boolean }[],
      files: [] as { name: string; bytes: number[] }[],
      cancel: false, failWrite: false, aborted: 0, selectedName: '', startIns: [] as string[],
    }
    Object.assign(window, { recordSaveTest: state })
    Object.defineProperty(window, 'showSaveFilePicker', { configurable: true, value: async (options: { suggestedName: string; startIn: string }) => {
      state.calls.push({ suggestedName: options.suggestedName, active: navigator.userActivation.isActive })
      state.startIns.push(options.startIn)
      if (state.cancel) throw new DOMException('Cancelled', 'AbortError')
      const name = state.selectedName || options.suggestedName
      return {
        name,
        createWritable: async () => {
          const bytes: number[] = []
          return {
            write: async (chunk: Uint8Array) => {
              if (state.failWrite) throw new DOMException('Disk full', 'QuotaExceededError')
              for (const byte of chunk) bytes.push(byte)
            },
            close: async () => { state.files.push({ name, bytes }) },
            abort: async () => { state.aborted++; bytes.length = 0 },
          }
        },
      }
    } })
  })
}
