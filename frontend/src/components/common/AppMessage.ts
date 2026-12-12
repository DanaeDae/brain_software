import { ElMessage } from 'element-plus'
import 'element-plus/es/components/message/style/css'
import './app-message.css'
import { watch, type VNode, type WatchSource } from 'vue'

type MessageType = 'success' | 'error' | 'warning' | 'info'
interface MessageOptions {
  duration?: number
  showClose?: boolean
  onClose?: () => void
}
export function AppMessage(type: MessageType, message: string | VNode, options: MessageOptions = {}) {
  return ElMessage({
    type,
    message,
    grouping: true,
    duration: options.duration ?? (type === 'error' || type === 'warning' ? 5000 : 3000),
    showClose: options.showClose ?? true,
    onClose: options.onClose,
    customClass: 'app-message',
  })
}

export function useStatusMessage(source: WatchSource<string>, type: MessageType, options?: MessageOptions) {
  watch(source, (text, _, onCleanup) => {
    if (!text) return
    const message = AppMessage(type, text, options)
    onCleanup(() => message.close())
  }, { immediate: true })
}
