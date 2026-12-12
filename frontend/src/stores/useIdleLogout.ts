import { onUnmounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { acquisitionApi } from '../api/acquisition'
import { ApiError } from '../api/client'
import { currentUser, signOut } from './auth'
import { AppMessage } from '../components/common/AppMessage'

// Production default. Tests advance a virtual clock instead of waiting in real time.
export const IDLE_LOGOUT_TIMEOUT_MS = 30 * 60 * 1000
const STATUS_INTERVAL_MS = 15_000
const activityEvents = ['pointermove', 'pointerdown', 'keydown', 'wheel', 'scroll', 'touchstart', 'input'] as const

/** One listener per application window; acquisition remains owned by the backend. */
export function useIdleLogout(timeoutMs = IDLE_LOGOUT_TIMEOUT_MS): void {
  const router = useRouter()
  const route = useRoute()
  let lastActivity = Date.now()
  let userId: number | undefined
  let generation = 0
  let exempt = false
  let checking = false
  let disposed = false
  let timer: ReturnType<typeof setTimeout> | undefined
  let channel: BroadcastChannel | undefined
  try { channel = new BroadcastChannel('eeg.idle-session') } catch { /* The server still protects acquisition. */ }

  function activity() {
    if (userId === undefined) return
    lastActivity = Date.now()
    channel?.postMessage({ type: 'activity', userId, at: lastActivity })
  }
  function schedule() {
    clearTimeout(timer)
    if (disposed || userId === undefined) return
    const remaining = timeoutMs - (Date.now() - lastActivity)
    timer = setTimeout(() => { void check() }, Math.min(STATUS_INTERVAL_MS, Math.max(1, remaining)))
  }
  async function check() {
    if (disposed || userId === undefined || checking) return
    clearTimeout(timer)
    checking = true
    const attempt = generation
    const id = userId
    try {
      // Forced-password-change accounts cannot prepare acquisition (or query its API).
      const status = currentUser.value?.must_change_password
        ? { active: false }
        : await acquisitionApi.exitStatus()
      if (disposed || generation !== attempt) return
      // Missing/malformed/unknown status must never authorize logout.
      if (status?.active !== false) {
        exempt = true
        lastActivity = Date.now()
        return
      }
      if (exempt) {
        exempt = false
        activity() // A full new idle period starts after acquisition/save finishes.
        return
      }
      // Recheck after the request: input may have arrived while status was in flight.
      if (Date.now() - lastActivity < timeoutMs) return
      await signOut('idle')
      channel?.postMessage({ type: 'logout', userId: id })
      await router.replace('/login')
      AppMessage('info', '长时间未操作，已自动退出登录')
    } catch (error) {
      if (disposed || generation !== attempt) return
      // Includes a concurrent acquisition's 409. Keep the session on every failure.
      exempt = true
      lastActivity = Date.now()
      if (error instanceof ApiError && error.status === 409) return
    } finally {
      checking = false
      schedule()
    }
  }
  const stop = watch([() => currentUser.value?.id, () => !!route.meta.public], ([id, publicPage]) => {
    generation++
    clearTimeout(timer)
    userId = publicPage ? undefined : id
    exempt = false
    lastActivity = Date.now()
    if (userId !== undefined) {
      activity()
      void check()
    }
  }, { immediate: true })

  if (channel) channel.onmessage = event => {
    const data = event.data
    if (userId === undefined || data?.userId !== userId) return
    if (data.type === 'activity' && Number.isFinite(data.at)) {
      lastActivity = Math.max(lastActivity, Math.min(Date.now(), data.at))
    } else if (data.type === 'logout') {
      currentUser.value = null
      void router.replace('/login')
    }
  }
  for (const event of activityEvents) document.addEventListener(event, activity, { capture: true, passive: true })
  // Timers may be throttled in background windows or suspended during sleep.
  const wake = () => { void check() }
  window.addEventListener('focus', wake)
  window.addEventListener('pageshow', wake)
  document.addEventListener('visibilitychange', wake)
  onUnmounted(() => {
    disposed = true
    generation++
    stop()
    clearTimeout(timer)
    channel?.close()
    for (const event of activityEvents) document.removeEventListener(event, activity, true)
    window.removeEventListener('focus', wake)
    window.removeEventListener('pageshow', wake)
    document.removeEventListener('visibilitychange', wake)
  })
}
