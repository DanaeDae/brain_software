import type { DiagnosticRange, DiagnosticSaveResult, LogBundleKind } from '../api/diagnostics'
import { request } from '../api/client'
import type { RecordSaveOptions, RecordSaveResult, RecordFileSelection } from './recordSave'

export interface SystemInformation {
  installed_at?: string | null
  cpu: string | null; memory_bytes: number | null; resolution: string | null
  operating_system: string | null; computer_name: string | null; reason: string
  networks: { name: string; addresses: string[]; mac: string | null }[]
}
export interface DiskInformation { total_bytes: number; used_bytes: number; available_bytes: number }
type NativeInformation = Omit<SystemInformation, 'networks'> & { networks: SystemInformation['networks'] | null }
declare global {
  interface Window { eegSystem?: { reconnectBackend?(): Promise<'running' | 'restarted' | 'failed'>; onBackendExited?(listener: () => void): () => void; information(): Promise<NativeInformation | null>; disk(): Promise<DiskInformation | null>; saveDiagnosticsBundle?(range: DiagnosticRange, kind?: LogBundleKind): Promise<DiagnosticSaveResult>; saveRecording?(options: RecordSaveOptions): Promise<RecordSaveResult>; chooseRecordingFile?(filename: string): Promise<RecordFileSelection>; saveRecordingToFile?(options: RecordSaveOptions & { saveId: string }): Promise<RecordSaveResult>; releaseRecordingFile?(saveId: string): Promise<void> } }
}

async function native<T>(operation: () => Promise<T>, timeoutMs?: number): Promise<T | null> {
  let timer: ReturnType<typeof setTimeout> | undefined
  try {
    if (timeoutMs === undefined) return await operation()
    return await Promise.race([operation(), new Promise<null>(resolve => { timer = setTimeout(() => resolve(null), timeoutMs) })])
  }
  catch { return null }
  finally { if (timer !== undefined) clearTimeout(timer) }
}
const validDisk = (disk: DiskInformation | null): disk is DiskInformation => !!disk && [disk.total_bytes, disk.used_bytes, disk.available_bytes].every(value => Number.isSafeInteger(value) && value >= 0) && disk.total_bytes > 0
export async function readDiskInformation(): Promise<DiskInformation> {
  const result = await native(() => window.eegSystem?.disk() ?? Promise.resolve(null), 3000)
  return validDisk(result) ? result : request<DiskInformation>('/system/controls/disk')
}
export async function readSystemInformation(signal: AbortSignal): Promise<SystemInformation> {
  const readFallback = () => request<SystemInformation>('/system/controls/information', { signal, timeoutMs: null })
  const result = await native(() => window.eegSystem?.information() ?? Promise.resolve(null))
  signal.throwIfAborted()
  if (!result) return { ...await readFallback(), installed_at: null }
  const value = result.installed_at
  const installed_at = typeof value === 'string' && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(value) && Number.isFinite(Date.parse(value)) && new Date(value).toISOString().replace('.000Z', 'Z') === value ? value : null
  const host = { ...result, installed_at }
  if (host.cpu && host.memory_bytes && host.resolution && host.operating_system && host.computer_name && host.networks?.length && host.networks.every(item => item.mac && item.addresses.length)) return { ...host, networks: host.networks }
  try {
    const fallback = await readFallback()
    const networks = host.networks?.length ? host.networks.map(item => {
      const match = fallback.networks.find(other => other.name.toLowerCase() === item.name.toLowerCase())
      return { ...item, mac: item.mac || match?.mac || null, addresses: item.addresses.length ? item.addresses : match?.addresses || [] }
    }) : fallback.networks
    if (host.networks?.some(item => !item.mac)) {
      networks.push(...fallback.networks.filter(item => item.mac && !networks.some(existing => existing.name.toLowerCase() === item.name.toLowerCase())))
    }
    return { cpu: host.cpu || fallback.cpu, memory_bytes: host.memory_bytes || fallback.memory_bytes, resolution: host.resolution || fallback.resolution,
      operating_system: host.operating_system || fallback.operating_system, computer_name: host.computer_name || fallback.computer_name,
      networks, reason: fallback.reason, installed_at }
  } catch {
    return { ...host, networks: host.networks || [], reason: '部分系统信息暂时无法读取，请刷新重试。' }
  }
}
