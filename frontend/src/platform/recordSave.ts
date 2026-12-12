import { ApiError, getSessionGeneration, isSessionGenerationCurrent, request } from '../api/client'
import { currentUser } from '../stores/auth'

export type RecordFileSelection = { status: 'selected'; saveId: string } | { status: 'cancelled' } | { status: 'failed'; code: string }
export interface RecordSaveOptions { url: string; filename: string }
export type RecordSaveResult = { status: 'saved'; filename: string } | { status: 'cancelled' } |
  { status: 'failed'; code: string }
export interface RecordSaveTarget {
  save(url: string, signal: AbortSignal): Promise<RecordSaveResult>
  release?(): Promise<void>
}
interface WritableFile {
  write(chunk: Uint8Array): Promise<void>
  close(): Promise<void>
  abort(): Promise<void>
}
interface SaveHandle { name: string; createWritable(): Promise<WritableFile> }
type SavePicker = (options: object) => Promise<SaveHandle>

export async function chooseRecordSave(filename: string): Promise<RecordSaveTarget | null> {
  const suggestedName = filename.replace(/[<>:"/\\|?*\u0000-\u001f]/g, '_').slice(0, 200) || 'EEG.edf'
  const pdf = suggestedName.toLowerCase().endsWith('.pdf')
  const bridge = window.eegSystem
  const session = getSessionGeneration()
  const owner = currentUser.value?.id
  let released = false
  const active = () => !released && !!owner && currentUser.value?.id === owner && isSessionGenerationCurrent(session)
  if (bridge?.chooseRecordingFile && bridge.saveRecordingToFile && bridge.releaseRecordingFile) {
    const selected = await bridge.chooseRecordingFile(suggestedName)
    if (selected.status === 'cancelled') return null
    if (selected.status !== 'selected') throw new Error('无法打开保存窗口，请检查登录状态和文件访问权限后重试。')
    const release = async () => { if (!released) { released = true; await bridge.releaseRecordingFile!(selected.saveId).catch(() => {}) } }
    if (!active()) { await release(); throw new Error('登录状态已变化，请重新登录后保存。') }
    return {
      async save(url, signal) {
        if (signal.aborted) return { status: 'cancelled' }
        if (!active()) throw new Error('登录状态已变化，请重新登录后保存。')
        const result = await bridge.saveRecordingToFile!({ saveId: selected.saveId, url, filename: suggestedName })
        if (!active()) throw new Error('登录状态已变化，请重新登录后保存。')
        return result
      }, release,
    }
  }
  const native = bridge?.saveRecording
  if (native) return { save: (url, signal) => signal.aborted
    ? Promise.resolve({ status: 'cancelled' }) : native({ url, filename: suggestedName }) }

  const picker = (window as Window & { showSaveFilePicker?: SavePicker }).showSaveFilePicker
  if (!window.isSecureContext || !picker) {
    throw new Error('当前环境无法选择保存位置，请使用 Chrome 或 Edge，并通过 HTTPS 或 localhost 访问。')
  }
  let handle: SaveHandle
  try {
    handle = await picker.call(window, { id: pdf ? 'eeg-spectral-report' : 'eeg-recording', startIn: 'downloads', suggestedName,
      types: pdf ? [{ description: 'PDF 文件', accept: { 'application/pdf': ['.pdf'] } }]
        : [{ description: '脑电数据文件', accept: { 'application/octet-stream': [`.${suggestedName.split('.').pop() || 'edf'}`] } }],
      excludeAcceptAllOption: true })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') return null
    throw new Error('无法打开保存窗口，请检查浏览器的文件访问权限后重试。')
  }
  if (!active()) throw new Error('登录状态已变化，请重新登录后保存。')
  return { ...browserSaveTarget(handle, owner, active, pdf), async release() { released = true } }
}

function browserSaveTarget(handle: SaveHandle, owner: number | undefined, active: () => boolean, pdf: boolean): RecordSaveTarget {
  return { async save(url, signal) {
    let writable: WritableFile | undefined
    let reader: ReadableStreamDefaultReader<Uint8Array> | undefined
    function check() {
      if (signal.aborted) throw new DOMException('Cancelled', 'AbortError')
      if (!active()) throw new Error('登录状态已变化，请重新登录后保存。')
    }
    try {
      check()
      const response = await fetch(url, { credentials: 'same-origin', redirect: 'error', cache: 'no-store',
        headers: { 'X-EEG-Client': 'desktop' }, signal })
      if (!response.ok) {
        if (response.status === 401 && active()) window.dispatchEvent(new Event('eeg:session-expired'))
        throw new ApiError(response.status, '文件不存在、已过期或无权访问，请重新导出。')
      }
      const mediaTypes = pdf ? ['application/pdf'] : ['application/octet-stream', 'application/zip']
      const expected = Number(response.headers.get('content-length'))
      if (!response.body || (pdf && (!Number.isSafeInteger(expected) || expected < 6 || expected > 16 * 1024 ** 2)) || !mediaTypes.includes(
        response.headers.get('content-type')?.split(';')[0]?.trim() || '')) {
        await response.body?.cancel()
        throw new Error('下载内容无效，请重新导出。')
      }
      reader = response.body.getReader()
      check()
      writable = await handle.createWritable()
      let received = 0
      while (true) {
        const { value, done } = await reader.read()
        check()
        if (done) break
        received += value.byteLength
        if (pdf && received > expected) throw new Error('PDF 字节数不一致')
        await writable.write(value)
      }
      if (pdf && received !== expected) throw new Error('PDF 字节数不一致')
      const user = await request<{ id: number }>('/auth/me', { signal })
      check()
      if (user.id !== owner) throw new Error('登录状态已变化，请重新登录后保存。')
      await writable.close()
      writable = undefined
      return { status: 'saved', filename: handle.name }
    } catch (error) {
      await writable?.abort().catch(() => {})
      if (signal.aborted || error instanceof DOMException && error.name === 'AbortError') return { status: 'cancelled' }
      if (error instanceof ApiError || error instanceof Error && error.message.startsWith('登录状态')) throw error
      throw new Error('保存失败，请检查磁盘空间、文件权限和网络连接后重试。')
    } finally { await reader?.cancel().catch(() => {}) }
  } }
}


export function recordingFilename(number: string, format: 'edf' | 'bdf') {
  let stem = number.replace(/[<>:"/\\|?*\u0000-\u001f\u007f]/g, '_').replace(/[. ]+$/g, '').slice(0, 160) || 'EEG'
  if (/^(CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:[. ]|$)/i.test(stem)) stem = `EEG_${stem}`
  return `${stem}.${format}`
}
