import type { eegReferencePoints, EegElectrodeName } from '../../../data/eegElectrodes'

type ElectrodePoint = EegElectrodeName | typeof eegReferencePoints[number]['name']

export const electrodeMapSize = { width: 544, height: 490, headDiameter: 430 } as const

// Point centers on the shared 544 × 490 MasterGo canvas. The 8- and 16-channel
// drawings use the corresponding subset of the same coordinates.
export const electrodeMapPositions = {
  CPz: [272, 299.96],
  Cz: [272, 257],
  Fz: [272, 171.07],
  AFz: [272, 128.11],
  C3: [190.65, 257],
  C4: [353.36, 257],
  CP3: [191.6, 304.37],
  CP4: [352.41, 304.37],
  FC3: [191.6, 209.62],
  FC4: [352.41, 209.62],
  Fpz: [272, 85.15],
  FCz: [272, 214.03],
  T7: [96.29, 257],
  T8: [447.71, 257],
  Pz: [272, 342.92],
  Oz: [272, 428.84],
  Fp1: [221.54, 90.15],
  Fp2: [322.47, 90.15],
  F3: [197.08, 168],
  F4: [346.93, 168],
  F7: [132.15, 147],
  F8: [411.86, 147],
  FT7: [106.2, 199.2],
  FT8: [437.82, 199.2],
  TP7: [106.2, 314.79],
  TP8: [437.82, 314.79],
  P3: [197.08, 347.99],
  P4: [346.93, 347.99],
  O1: [221.54, 423.84],
  O2: [322.47, 423.84],
  P7: [132.15, 366.99],
  P8: [411.86, 366.99],
  A1: [25.94, 257],
  A2: [518.07, 257],
  M2: [485, 300],
} satisfies Record<ElectrodePoint, readonly [x: number, y: number]>
