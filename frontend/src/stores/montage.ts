import { shallowRef, watch } from 'vue'
import { getMontageSchemes } from '../api/settings'
import { eegChannelCounts, type EegChannelCount } from '../data/eegElectrodes'
import type { MontageScheme } from '../types/settings'
import { createDefaultMontage } from '../waveform/montage'
import { currentUser } from './auth'

const activeMontages = shallowRef<Partial<Record<EegChannelCount, MontageScheme>>>({})

watch(() => currentUser.value?.id, () => { activeMontages.value = {} }, { flush: 'sync' })

function storageKey() {
  return `eeg.activeMontage.${currentUser.value?.id ?? 'anonymous'}`
}

function readId(key: string) {
  try { return localStorage.getItem(key) } catch { return null }
}

export function activeMontageFor(count: number) {
  return activeMontages.value[count as EegChannelCount] ?? null
}

export function setActiveMontage(value: MontageScheme) {
  activeMontages.value = { ...activeMontages.value, [value.channel_count]: value }
  try { localStorage.setItem(`${storageKey()}.${value.channel_count}`, value.id) } catch { /* Display selection is best effort. */ }
}

export function restoreActiveMontages(schemes: MontageScheme[]) {
  const key = storageKey()
  const legacyId = readId(key)
  for (const count of eegChannelCounts) {
    const id = readId(`${key}.${count}`) ?? legacyId
    const saved = schemes.find(scheme => scheme.id === id && scheme.channel_count === count)
    setActiveMontage(saved ?? createDefaultMontage(count))
  }
}

export async function ensureActiveMontage() {
  if (eegChannelCounts.every(count => activeMontageFor(count))) return
  const userId = currentUser.value?.id
  try {
    const schemes = await getMontageSchemes()
    if (currentUser.value?.id === userId) restoreActiveMontages(schemes)
  } catch {
    // Consumers can use the wiring order until the service is available.
  }
}
