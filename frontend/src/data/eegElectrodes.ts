export const eegChannelCounts = [8, 16, 32] as const
export type EegChannelCount = typeof eegChannelCounts[number]

// Array order follows the wiring table. Coordinates describe the 3D cap projection.
// Small front-to-back offsets within the Fp, F, P, and O rows follow the cap drawing.
export const eegElectrodes = [
  { name: 'CPz', x: 410, y: 459 },
  { name: 'Cz', x: 410, y: 380 },
  { name: 'Fz', x: 410, y: 250 },
  { name: 'AFz', x: 410, y: 201 },
  { name: 'C3', x: 308, y: 380 },
  { name: 'C4', x: 513, y: 380 },
  { name: 'CP3', x: 307, y: 459 },
  { name: 'CP4', x: 513, y: 459 },
  { name: 'FC3', x: 307, y: 308 },
  { name: 'FC4', x: 513, y: 308 },
  { name: 'Fpz', x: 410, y: 151 },
  { name: 'FCz', x: 410, y: 308 },
  { name: 'T7', x: 185, y: 380 },
  { name: 'T8', x: 635, y: 380 },
  { name: 'Pz', x: 410, y: 510 },
  { name: 'Oz', x: 410, y: 609 },
  { name: 'Fp1', x: 342, y: 153 },
  { name: 'Fp2', x: 474, y: 153 },
  { name: 'F3', x: 313, y: 249 },
  { name: 'F4', x: 504, y: 249 },
  { name: 'F7', x: 232, y: 249 },
  { name: 'F8', x: 590, y: 249 },
  { name: 'FT7', x: 206, y: 308 },
  { name: 'FT8', x: 615, y: 308 },
  { name: 'TP7', x: 206, y: 459 },
  { name: 'TP8', x: 615, y: 459 },
  { name: 'P3', x: 313, y: 510 },
  { name: 'P4', x: 504, y: 510 },
  { name: 'O1', x: 344, y: 608 },
  { name: 'O2', x: 477, y: 608 },
  { name: 'P7', x: 231, y: 511 },
  { name: 'P8', x: 590, y: 511 },
] as const

export const eegReferencePoints = [
  { name: 'A1', x: 93, y: 380, role: '参考电极' },
  { name: 'A2', x: 725, y: 380, role: '参考电极' },
  { name: 'M2', x: 719, y: 453, role: '接地电极' },
] as const

export function splitElectrodeLabel(label: string): [main: string, subscript: string] {
  const match = /^(F)(p[12z])$/.exec(label) ?? /^(AF|FC|FT|CP|TP|PO|[ACFIMNOPT])(z|[0-9]+)$/.exec(label)
  return match ? [match[1]!, match[2]!] : [label, '']
}

export type EegElectrodeName = typeof eegElectrodes[number]['name']
export type ElectrodeTone = 'neutral' | 'blue' | 'yellow' | 'red'
export type ElectrodePresentation = Readonly<Partial<Record<EegElectrodeName, {
  text?: string
  label?: string
  tone?: ElectrodeTone
}>>>
