import { randomUUID } from '../platform/uuid.js'
import { onMounted, onUnmounted, ref } from 'vue'
import { hasGlobalRequestFeedback } from '../app/requestFeedback'
import { AppMessage } from '../components/common/AppMessage'
import { getScreenCalibrations, importScreenCalibrations, putScreenCalibration } from '../api/settings'
import { backendService } from '../stores/backendService'
import type { ScreenCalibrationInfo, ScreenCalibrationInput } from '../types/settings'
import { PX_PER_MM } from './playback'
import { loadDevDisplayGeometry, readDevDisplayScale } from './devScreenCalibration'

// Read only for one-time migration. New configuration lives in SQLite.
export const SCREEN_CALIBRATION_STORAGE_KEY = 'eeg.playback.screen-calibration.v1'
export const SCREEN_CALIBRATION_SYNC_KEY = 'eeg.screen-calibration.changed'
export const SCREEN_CALIBRATION_CHANGED = 'eeg-screen-calibration-changed'
export const MIN_CALIBRATION_PERCENT = 70
export const MAX_CALIBRATION_PERCENT = 400
export interface ScreenCalibration { horizontal: number | null; vertical: number | null }

/** Geometry identifies a screen/zoom context, not a hardware monitor identity. */
export function screenCalibrationContext() {
  const display = window.screen as Screen & { availLeft?: number; availTop?: number }
  return JSON.stringify([display.width, display.height, display.availLeft ?? 0, display.availTop ?? 0, window.devicePixelRatio || 1])
}
function validScale(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value)
    && value >= PX_PER_MM * MIN_CALIBRATION_PERCENT / 100
    && value <= PX_PER_MM * MAX_CALIBRATION_PERCENT / 100
}
function validContext(key: string) {
  try {
    const parts: unknown = JSON.parse(key)
    return key.length <= 256 && Array.isArray(parts) && parts.length === 5
      && parts.every(value => typeof value === 'number' && Number.isFinite(value))
      && parts.slice(0, 4).every(Number.isInteger) && parts[0] > 0 && parts[1] > 0 && parts[4] > 0
  } catch { return false }
}
function legacyItems(): ScreenCalibrationInput[] {
  try {
    const value = JSON.parse(localStorage.getItem(SCREEN_CALIBRATION_STORAGE_KEY) || 'null')
    if (![1, 2].includes(value?.version) || !value.screens || typeof value.screens !== 'object' || Array.isArray(value.screens)) return []
    return Object.entries(value.screens).flatMap(([context, raw]) => {
      if (!validContext(context)) return []
      const axes = raw as Partial<ScreenCalibration> | null
      const horizontal = value.version === 1 ? null : axes?.horizontal
      const vertical = value.version === 1 ? raw : axes?.vertical
      if (!validScale(horizontal) && !validScale(vertical)) return []
      return [{ context_key: context, horizontal_px_per_mm: validScale(horizontal) ? horizontal : null, vertical_px_per_mm: validScale(vertical) ? vertical : null }]
    })
  } catch { return [] }
}

let cache = new Map<string, ScreenCalibration>()
let pending: Promise<void> | null = null
let imported = false
let mutation = 0
const loaded = ref(false)
const error = ref('')
const loading = ref(false)
let readers = 0
let warning: ReturnType<typeof AppMessage> | undefined
function clearWarning() {
  warning?.close()
  warning = undefined
}
function apply(rows: ScreenCalibrationInfo[]) {
  const next = new Map(rows.map(row => [row.context_key, { horizontal: row.horizontal_px_per_mm, vertical: row.vertical_px_per_mm }]))
  const changed = JSON.stringify([...next]) !== JSON.stringify([...cache])
  cache = next
  loaded.value = true
  error.value = ''
  clearWarning()
  if (changed) window.dispatchEvent(new Event(SCREEN_CALIBRATION_CHANGED))
}
function notifyWindows() {
  // Notification is best effort: localStorage availability never determines save success.
  try { localStorage.setItem(SCREEN_CALIBRATION_SYNC_KEY, randomUUID()) } catch { /* Polling also refreshes other windows. */ }
}
export function loadScreenCalibrations(): Promise<void> {
  if (pending) return pending
  const version = mutation
  loading.value = !loaded.value
  pending = (async () => {
    let rows = await getScreenCalibrations()
    if (!imported) {
      const items = legacyItems()
      for (let offset = 0; offset < items.length; offset += 256) rows = await importScreenCalibrations(items.slice(offset, offset + 256))
      imported = true
      // Only after all database imports have committed may the old source be removed.
      try { localStorage.removeItem(SCREEN_CALIBRATION_STORAGE_KEY) } catch { /* Import is idempotent. */ }
      if (items.length) notifyWindows()
    }
    if (mutation === version) apply(rows)
  })().catch(cause => {
    error.value = cause instanceof Error ? cause.message : '屏幕校准暂不可用，请重试。'
    if (hasGlobalRequestFeedback(cause)) clearWarning()
    else if (readers && !warning) {
      warning = AppMessage('warning', '屏幕校准读取失败，当前尺寸未确认。', { duration: 0 })
    }
    throw cause
  }).finally(() => { loading.value = false; pending = null })
  return pending
}
export function readScreenCalibration(context: string): ScreenCalibration {
  const saved = cache.get(context)
  const automatic = automaticScreenCalibration(context)
  return {
    horizontal: saved?.horizontal ?? automatic?.horizontal ?? null,
    vertical: saved?.vertical ?? automatic?.vertical ?? null,
  }
}
export function automaticScreenCalibration(context: string) {
  const scale = import.meta.env.DEV ? readDevDisplayScale(context) : null
  return scale && validScale(scale.horizontal) && validScale(scale.vertical) ? scale : null
}
export async function saveScreenCalibration(context: string, value: ScreenCalibration) {
  if (!validContext(context) || ![value.horizontal, value.vertical].every(scale => scale === null || validScale(scale))) throw new RangeError('Invalid screen calibration')
  // Complete initial load/import first so a late GET cannot undo a successful write.
  if (!loaded.value || error.value) await loadScreenCalibrations()
  else if (pending) await pending
  const row = await putScreenCalibration({ context_key: context, horizontal_px_per_mm: value.horizontal, vertical_px_per_mm: value.vertical })
  mutation++
  cache.set(row.context_key, { horizontal: row.horizontal_px_per_mm, vertical: row.vertical_px_per_mm })
  window.dispatchEvent(new Event(SCREEN_CALIBRATION_CHANGED))
  notifyWindows()
}

/** Consumers keep synchronous Canvas reads; all persistence uses the backend. */
let lastDevDisplayContext = ''
function checkDevDisplay(force = false) {
  const context = screenCalibrationContext()
  const fingerprint = `${context}:${window.visualViewport?.scale ?? 1}`
  if (force || lastDevDisplayContext !== fingerprint) {
    lastDevDisplayContext = fingerprint
    window.dispatchEvent(new Event(SCREEN_CALIBRATION_CHANGED))
  }
}

export function useScreenCalibrationSync() {
  const refresh = () => {
    if (backendService.ready.value) void loadScreenCalibrations().catch(() => { /* The shared warning reports the failure. */ })
    if (import.meta.env.DEV) void loadDevDisplayGeometry().then(checkDevDisplay)
  }
  const stored = (event: StorageEvent) => { if (event.key === SCREEN_CALIBRATION_SYNC_KEY || event.key === null) refresh() }
  let timer: ReturnType<typeof setInterval> | undefined
  let displayTimer: ReturnType<typeof setInterval> | undefined
  onMounted(() => {
    readers++
    refresh()
    window.addEventListener('storage', stored)
    window.addEventListener('focus', refresh)
    timer = setInterval(() => { if (document.visibilityState === 'visible') refresh() }, 5000)
    if (import.meta.env.DEV) {
      displayTimer = setInterval(() => {
        if (document.visibilityState === 'visible') checkDevDisplay()
      }, 250)
    }
  })
  onUnmounted(() => {
    if (--readers === 0) clearWarning()
    clearInterval(timer)
    clearInterval(displayTimer)
    window.removeEventListener('storage', stored)
    window.removeEventListener('focus', refresh)
  })
  return { loading, error, loaded, refresh }
}
export function readVerticalCalibration(context: string) { return readScreenCalibration(context).vertical }
export function saveVerticalCalibration(context: string, pixelsPerMm: number) {
  return saveScreenCalibration(context, { horizontal: cache.get(context)?.horizontal ?? null, vertical: pixelsPerMm })
}
