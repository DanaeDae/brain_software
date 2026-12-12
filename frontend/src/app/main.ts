import '../assets/tokens.css'
import { createApp } from 'vue'
import { windows } from '../platform/windows.js'
import { backendService } from '../stores/backendService'
void windows.connect().catch(() => { /* Header presents connection errors and retry. */ })
// Attachment downloads and cancelled navigation can fire beforeunload without leaving.
// Release shared connections only when this page is actually destroyed, not cached.
window.addEventListener('pagehide', event => {
  if (event.persisted) return
  windows.dispose()
  backendService.dispose()
})
import App from './App.vue'
import { SERVICE_REQUEST_BLOCKED_EVENT, SERVICE_REQUEST_TIMEOUT_EVENT, SERVICE_REQUEST_TIMEOUT_MESSAGE } from '../api/client'
import { AppMessage } from '../components/common/AppMessage'
import { router } from './router'
import { installElementPlus } from './elementPlus'
import '../assets/styles.css'
import '../assets/element-theme.css'

const app = createApp(App)
installElementPlus(app)
window.addEventListener(SERVICE_REQUEST_TIMEOUT_EVENT, event => {
  AppMessage('error', (event as CustomEvent<string>).detail || SERVICE_REQUEST_TIMEOUT_MESSAGE)
})
window.addEventListener(SERVICE_REQUEST_BLOCKED_EVENT, () => AppMessage('error', '本地服务未连接，当前操作无法完成'))
app.use(router)
await router.isReady()
app.mount('#app')
