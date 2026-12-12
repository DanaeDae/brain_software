import { onUnmounted } from 'vue'
import { windows } from './windows.js'

export function useWindowDrag(onError: (message: string) => void) {
let cancelDrag = () => {}
onUnmounted(() => cancelDrag())
function prepareDrag(event: MouseEvent) {
  if (event.button !== 0 || (!windows.getState().available || windows.getState().busy)) return
  cancelDrag()
  event.preventDefault()
  let active = true, starting = false
  const blur = () => {
    // Restore/native move may temporarily change focus during hand-off.
    if (!starting) cancel()
  }
  const cancel = () => {
    active = false
    window.removeEventListener('mousemove', move)
    window.removeEventListener('mouseup', cancel)
    window.removeEventListener('blur', blur)
  }
  const move = (next: MouseEvent) => {
    if (!(next.buttons & 1)) { cancel(); return }
    if (starting || !active) return
    if (Math.hypot(next.clientX - event.clientX, next.clientY - event.clientY) < 4) return
    starting = true
    // Keep listening until release. If the restore-time call wasn't taken up
    // by the host, the next held movement starts dragging from a fresh event.
    void windows.drag(() => active && document.hasFocus()).catch(error => {
      cancel()
      onError(error instanceof Error ? error.message : '窗口拖动失败')
    }).finally(() => {
      starting = false
      if (!document.hasFocus()) cancel()
    })
  }
  cancelDrag = cancel
  window.addEventListener('mousemove', move)
  window.addEventListener('mouseup', cancel)
  window.addEventListener('blur', blur)
}
  return { prepareDrag, cancelDrag: () => cancelDrag() }
}
