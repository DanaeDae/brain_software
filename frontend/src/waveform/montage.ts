import { eegElectrodes, type EegChannelCount } from '../data/eegElectrodes'
import type { MontageScheme } from '../types/settings'

export const DEFAULT_MONTAGE_ID = 'default'
export const DEFAULT_MONTAGE_NAME = '内置方案'

export function createDefaultMontage(count: EegChannelCount = 32): MontageScheme {
  return {
    id: DEFAULT_MONTAGE_ID,
    version: 0,
    name: DEFAULT_MONTAGE_NAME,
    channel_count: count,
    reference_mode: 'ears',
    custom_reference: null,
    electrodes: eegElectrodes.slice(0, count).map(point => point.name),
  }
}

/** Return source sample rows for each displayed CH row. */
export function montageChannelOrder(montage: MontageScheme | null | undefined, channelCount: number): number[] {
  const defaults = eegElectrodes.map(point => point.name)
  const isCustomWiring = montage?.channel_count === channelCount &&
    montage.electrodes.some(electrode => defaults.indexOf(electrode) >= channelCount)
  return Array.from({ length: channelCount }, (_, targetIndex) => {
    // A point outside the fixed cap's active channels describes the wiring of its assigned input.
    if (isCustomWiring) return targetIndex
    const electrode = montage?.electrodes[targetIndex]
    const sourceIndex = electrode ? defaults.indexOf(electrode) : -1
    return sourceIndex >= 0 && sourceIndex < channelCount ? sourceIndex : targetIndex
  })
}

export function montageElectrodeNames(channelOrder: readonly number[], montage?: MontageScheme | null): string[] {
  if (montage?.channel_count === channelOrder.length) return [...montage.electrodes]
  return channelOrder.map(sourceIndex => eegElectrodes[sourceIndex]?.name ?? '—')
}

export function displayChannelName(name: string, index: number): string {
  const match = /^EEG\s*(\d+)$/i.exec(name.trim())
  return match ? `CH${match[1]}` : name || `CH${index + 1}`
}
