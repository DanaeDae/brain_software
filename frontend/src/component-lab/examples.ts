import { eegElectrodes, type EegElectrodeName, type ElectrodePresentation, type ElectrodeTone } from '../data/eegElectrodes'
import type { SpectralReport } from '../api/spectralReports'
import type { DeviceDescriptor } from '../types/acquisition'
import type { PlaybackDisplay } from '../waveform/playback'
import type { SpectrumFrame } from '../waveform/spectrum'

const patient = { id: 'DEMO-001', name: '示例患者', birth_date: '1990-01-01', sex: 'unknown', disease_type: '示例', created_at: 1700000000, last_assessment_at: null, onset_date: null, clinical_notes: '' }
const record = { id: 1, eeg_number: 'EEG-001', device_name: '示例设备', recorded_at: 1700000000, ended_at: 1700000060, duration_seconds: 60, channel_count: 2, sample_rate: 250, filename: 'example.edf', size_bytes: 1024, available: true }

export const previewDescriptor: DeviceDescriptor = {
  channels: [{ id: '1', name: 'Fp1', unit: 'μV' }, { id: '2', name: 'Fp2', unit: 'μV' }],
  sample_rate_hz: 250, capabilities: {},
}

export const waveformMeasurementOverlayComponent = 'busi/acquisition/WaveformMeasurementOverlay.vue'
export const spectralPdfPreviewComponent = 'busi/reports/SpectralPdfPreview.vue'
export const spectrogramCanvasComponent = 'busi/acquisition/SpectrogramCanvas.vue'

const measurementSeconds = 0.4
const measurementSamples = previewDescriptor.sample_rate_hz * measurementSeconds
const measurementDisplay: PlaybackDisplay = {
  first_sample_index: 0, sample_count: measurementSamples, position: measurementSamples,
  eeg: [12, 8].map(frequency => Array.from({ length: measurementSamples }, (_, index) =>
    Math.round(50 * Math.sin(2 * Math.PI * frequency * index / previewDescriptor.sample_rate_hz)))),
  seconds: measurementSeconds, sensitivity: 50, visibleChannels: [0, 1],
  viewport: { width: 480, height: 168, left: 0, top: 0 },
  layout: { padding: 6, rowHeight: 54 },
}

const analysisRate = previewDescriptor.sample_rate_hz
const analysisChannels = {
  channelNames: previewDescriptor.channels.map(channel => channel.name),
  channelOrder: previewDescriptor.channels.map((_, index) => index),
}
const headDisplay: PlaybackDisplay = {
  ...measurementDisplay,
  sample_count: analysisRate,
  position: analysisRate,
  seconds: 1,
  eeg: [110, -75].map(amplitude => Array.from({ length: analysisRate }, (_, index) =>
    Math.round(amplitude * Math.sin(2 * Math.PI * 10 * index / analysisRate)))),
}
const spectrumWindow = 256
const analysisSpectrum: SpectrumFrame = {
  end_sample: spectrumWindow,
  window_size: spectrumWindow,
  amplitudes: [12, 8].map(peak => Array.from({ length: spectrumWindow / 2 + 1 }, (_, bin) => {
    const distance = bin * analysisRate / spectrumWindow - peak
    return Math.round((0.2 + 24 * Math.exp(-(distance ** 2) / 4)) * 100) / 100
  })),
}
const spectrumPreview = { spectrum: analysisSpectrum, source: 'filtered', smoothing: 0.9 }

function chart(content: string) {
  return 'data:image/svg+xml,' + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 260 80">${content}</svg>`)
}

const spectralReport: SpectralReport = {
  number: 'EEG-QAR-示例', institution: '示例机构', patient_name: patient.name, examination_number: record.eeg_number,
  generated_at: record.ended_at, recorded_at: record.recorded_at, sex_age: '未填写', source_label: '组件预览',
  parameters: [['采样率', '250 Hz'], ['分析时长', '30 秒'], ['窗函数', 'HANN']],
  summary: [
    { label: 'δ', range: '0.5–4', absolute: 2, relative: 10 },
    { label: 'θ', range: '4–8', absolute: 4, relative: 20 },
    { label: 'α', range: '8–13', absolute: 5, relative: 25 },
    { label: 'β', range: '13–30', absolute: 6, relative: 30 },
    { label: 'γ', range: '30–80', absolute: 3, relative: 15 },
  ],
  regions: [{ label: '前额区', powers: [2, 4, 5, 6, 3], theta_beta: 0.67, alpha_beta: 0.83 }],
  charts: {
    psd: chart(`
      <path d="M10 65H250 M10 65V10" fill="none" stroke="#94a3b8"/>
      <path d="M10 62L25 46 40 59 55 28 70 48 85 57 100 53 130 59 170 62 250 64" fill="none" stroke="#496ed6" stroke-width="2"/>
    `),
    relative: chart(`
      <path d="M10 65H250" stroke="#94a3b8"/>
      <path d="M30 65V49 M80 65V33 M130 65V25 M180 65V17 M230 65V41" stroke="#496ed6" stroke-width="22"/>
    `),
    topography: chart(`
      <defs><radialGradient id="power" cx="43%" cy="34%">
        <stop stop-color="#e98a43"/><stop offset="1" stop-color="#496ed6"/>
      </radialGradient></defs>
      <circle cx="130" cy="44" r="31" fill="url(#power)" stroke="#334155"/>
      <path d="M122 13L130 5 138 13" fill="none" stroke="#334155"/>
    `),
  },
}

// One-page PDF containing the text "EEG report preview".
const previewPdfBase64 = [
  'JVBERi0xLjQKMSAwIG9iago8PCAvVHlwZSAvQ2F0YWxvZyAvUGFnZXMgMiAwIFIgPj4KZW5kb2JqCjIgMCBvYmoKPDwg',
  'L1R5cGUgL1BhZ2VzIC9LaWRzIFszIDAgUl0gL0NvdW50IDEgPj4KZW5kb2JqCjMgMCBvYmoKPDwgL1R5cGUgL1BhZ2Ug',
  'L1BhcmVudCAyIDAgUiAvTWVkaWFCb3ggWzAgMCAzMDAgMTcwXSAvUmVzb3VyY2VzIDw8IC9Gb250IDw8IC9GMSA0IDAg',
  'UiA+PiA+PiAvQ29udGVudHMgNSAwIFIgPj4KZW5kb2JqCjQgMCBvYmoKPDwgL1R5cGUgL0ZvbnQgL1N1YnR5cGUgL1R5',
  'cGUxIC9CYXNlRm9udCAvSGVsdmV0aWNhID4+CmVuZG9iago1IDAgb2JqCjw8IC9MZW5ndGggNjcgPj4Kc3RyZWFtCjAu',
  'MTUgMC4zIDAuNjQgcmcKQlQgL0YxIDIwIFRmIDMwIDExNSBUZCAoRUVHIHJlcG9ydCBwcmV2aWV3KSBUaiBFVAplbmRz',
  'dHJlYW0KZW5kb2JqCnhyZWYKMCA2CjAwMDAwMDAwMDAgNjU1MzUgZiAKMDAwMDAwMDAwOSAwMDAwMCBuIAowMDAwMDAw',
  'MDU4IDAwMDAwIG4gCjAwMDAwMDAxMTUgMDAwMDAgbiAKMDAwMDAwMDI0MSAwMDAwMCBuIAowMDAwMDAwMzExIDAwMDAw',
  'IG4gCnRyYWlsZXIKPDwgL1NpemUgNiAvUm9vdCAxIDAgUiA+PgpzdGFydHhyZWYKNDI3CiUlRU9GCg==',
].join('')

const impedanceSamples: Partial<Record<EegElectrodeName, { ohms: number; tone: ElectrodeTone }>> = {
  Fp1: { ohms: 18_200, tone: 'blue' },
  Fp2: { ohms: 32_500, tone: 'blue' },
  F4: { ohms: 81_000, tone: 'yellow' },
  Cz: { ohms: 48_600, tone: 'blue' },
  C4: { ohms: 126_000, tone: 'red' },
  CP3: { ohms: 66_000, tone: 'yellow' },
  P4: { ohms: 115_000, tone: 'red' },
  Oz: { ohms: 27_000, tone: 'blue' },
}
const impedancePresentation: ElectrodePresentation = Object.fromEntries(eegElectrodes.map(({ name }) => {
  const sample = impedanceSamples[name]
  return [name, sample
    ? { text: String(sample.ohms), label: `${name}，${sample.ohms} Ω`, tone: sample.tone }
    : { text: '—', label: `${name}，暂无读数`, tone: 'neutral' }]
}))
const impedanceReadings = Object.fromEntries(eegElectrodes.flatMap(({ name }, index) => {
  const sample = impedanceSamples[name]
  return sample ? [[index + 1, sample.ohms]] : []
}))

export const electrode3DComponent = 'busi/acquisition/EegElectrodeMap3D.vue'
export const electrode3DPresets = [
  { label: '8 通道', props: { channels: 8 } },
  { label: '16 通道', props: { channels: 16 } },
  { label: '32 通道', props: { channels: 32 } },
  { label: '阻抗着色', props: { channels: 32, presentation: impedancePresentation } },
] as const

// Preview-only data; the real components and business data remain unchanged.
export const examples: Record<string, Record<string, unknown>> = {
  'common/AppButton.vue': { appearance: 'primary' },
  'common/AppIcon.vue': { name: 'search' },
  'common/AppDateInput.vue': { id: 'preview-date', modelValue: '2026-01-01', ariaLabel: '示例日期' },
  'common/AppDateRange.vue': { start: '', end: '' },
  'common/AppInput.vue': { ariaLabel: '示例输入', placeholder: '请输入内容', clearable: true },
  'common/AppPasswordInput.vue': { ariaLabel: '示例密码', modelValue: 'Example1', placeholder: '请输入密码' },
  'common/AppSelect.vue': { ariaLabel: '示例选择', modelValue: 2, options: [
    { label: '选项一', value: 1 }, { label: '选项二', value: 2 }, { label: '选项三', value: 3 }, { label: '禁用选项', value: 4, disabled: true },
  ] },
  'common/AppDialog.vue': { title: '示例弹窗' },
  'busi/admin/AdminNavigation.vue': {},
  'common/AppTable.vue': { data: [patient], rowKey: 'id', pagination: true, page: 1, pageSize: 20, total: 1 },
  'common/ErrorDialog.vue': { message: '这是一个示例提示。' },
  'busi/workstation/AccountMenu.vue': { busy: false },
  'busi/connection/ServiceConnectionIndicator.vue': {},
  'busi/workstation/WorkstationBrand.vue': {},
  'busi/workstation/WorkstationHeader.vue': {},
  'busi/patients/PatientFormDialog.vue': {},
  'busi/acquisition/EegElectrodeMap.vue': { channels: 32 },
  'busi/acquisition/ImpedanceDialog.vue': { channels: 32, readingsOhms: impedanceReadings },
  [electrode3DComponent]: electrode3DPresets[2].props,
  'busi/acquisition/AcquisitionBatteryLevel.vue': { percentage: 75 },
  'busi/acquisition/AcquisitionDiagnosticsPanel.vue': { disabled: true },
  'busi/acquisition/WaveformDisplaySettings.vue': { descriptor: previewDescriptor, channels: [0, 1], sensitivity: 50, seconds: 10 },
  'busi/acquisition/WaveformEventToolbar.vue': { disabled: true },
  'busi/acquisition/WaveformMeasurementButton.vue': { active: false, disabled: false },
  [waveformMeasurementOverlayComponent]: {
    display: measurementDisplay, sampleRate: previewDescriptor.sample_rate_hz,
    channelNames: previewDescriptor.channels.map(channel => channel.name),
  },
  'busi/acquisition/EegWaveform.vue': { live: true },
  'busi/acquisition/FftPlotPanel.vue': {
    descriptor: previewDescriptor, channelOrder: analysisChannels.channelOrder, ...spectrumPreview,
  },
  'busi/acquisition/HeadPlotPanel.vue': {
    ...analysisChannels, display: headDisplay, rate: analysisRate,
  },
  [spectrogramCanvasComponent]: {
    spectrum: analysisSpectrum, rate: analysisRate, upper: [0], lower: [1],
    historyKey: 'preview', seconds: 5, maxFrequency: 40, logarithmic: true,
  },
  'busi/acquisition/SpectrumAnalysisPanel.vue': {
    ...analysisChannels, ...spectrumPreview, kind: 'band-power', rate: analysisRate,
  },
  'busi/acquisition/WaveformAnalysisPlot.vue': {
    ...analysisChannels, ...spectrumPreview, kind: 'fft', descriptor: previewDescriptor, display: headDisplay,
  },
  'busi/acquisition/RealtimeAcquisitionView.vue': {
    patient: { id: patient.id, name: patient.name }, minutes: null,
    initialSession: { id: 'preview', patient_id: patient.id, state: 'completed', source_type: 'ab32_test', descriptor: previewDescriptor,
      snapshot: { duration_minutes: null }, started_at: 1700000000, ended_at: 1700000060 },
  },
  'busi/records/RecordExportDialog.vue': { records: [{ ...record, patient_id: patient.id, source_type: 'ab32_test' }] },
  'busi/records/RecordPlaybackView.vue': { patientId: patient.id, recordId: record.id },
  [spectralPdfPreviewComponent]: { bytes: previewPdfBase64 },
  'busi/reports/SpectralReportDialog.vue': { patientId: patient.id, recordId: record.id },
  'busi/reports/SpectralReportPreview.vue': {
    report: spectralReport, modelValue: { institution: spectralReport.institution, comment: '', doctor: '' }, disabled: false,
  },
  'busi/settings/SettingsDialog.vue': { accountBusy: false },
}
export function exampleParams(name: string) { return JSON.stringify(examples[name] ?? {}, null, 2) }
