import { computed, shallowRef } from 'vue'
import { authApi } from '../api/auth'
import { ApiError, getSessionGeneration, isSessionGenerationCurrent } from '../api/client'
import type { Credentials, User } from '../types/auth'

export const currentUser = shallowRef<User | null>(null)
export const canUseDebugMode = computed(() => {
  const user = currentUser.value
  return user?.username === 'admin' && user.role === 'admin' && !user.must_change_password
})
export const advancedAccessEnabled = computed(() =>
  canUseDebugMode.value && currentUser.value?.advanced_access === true,
)
const REMEMBERED_ACCOUNT = 'eeg.rememberedUsername'

export function rememberedUsername(): string {
  try { return localStorage.getItem(REMEMBERED_ACCOUNT) ?? '' } catch { return '' }
}

export async function refreshSession(): Promise<User | null> {
  try {
    currentUser.value = await authApi.me()
    return currentUser.value
  } catch (error) {
    currentUser.value = null
    if (error instanceof ApiError && error.status === 401) return null
    throw error
  }
}

export async function signIn(credentials: Credentials, remember: boolean): Promise<void> {
  currentUser.value = await authApi.login(credentials)
  try {
    if (remember) localStorage.setItem(REMEMBERED_ACCOUNT, credentials.username)
    else localStorage.removeItem(REMEMBERED_ACCOUNT)
  } catch { /* Account memory is optional; it must not prevent authentication. */ }
}

export async function setDebugMode(enabled: boolean): Promise<void> {
  if (!canUseDebugMode.value) return
  const generation = getSessionGeneration()
  const updatedUser = await authApi.setDebugMode(enabled)
  if (isSessionGenerationCurrent(generation) && currentUser.value?.id === updatedUser.id) {
    currentUser.value = updatedUser
  }
}

export async function signOut(reason: 'manual' | 'idle' = 'manual'): Promise<void> {
  await authApi.logout(reason)
  currentUser.value = null
}
