import { onUnmounted } from 'vue'

export function useSettingsAutoSave(save: () => Promise<void>) {
  let timer: ReturnType<typeof setTimeout> | undefined
  let inFlight: Promise<void> | undefined

  function cancel() {
    clearTimeout(timer)
    timer = undefined
  }

  async function flush() {
    if (inFlight) await inFlight
    if (timer === undefined) return inFlight
    cancel()
    inFlight = save()
    try { await inFlight }
    finally { inFlight = undefined }
  }

  function schedule() {
    cancel()
    timer = setTimeout(() => { void flush() }, 400)
  }

  onUnmounted(cancel)
  return { schedule, flush, cancel }
}
