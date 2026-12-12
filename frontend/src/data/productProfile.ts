import type { EegChannelCount } from './eegElectrodes'

export type ProductProfile = {
  specification: string
  channel_counts: readonly [EegChannelCount, ...EegChannelCount[]]
  bandpass: {
    low: readonly [number, ...number[]]
    high: readonly [number, ...number[]]
    minimum: number
    maximum: number
  }
}

export const productProfile = __PRODUCT_PROFILE__
