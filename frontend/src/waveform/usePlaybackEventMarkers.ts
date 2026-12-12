import { computed, onMounted, onUnmounted, ref, shallowRef, toValue, watch, type MaybeRefOrGetter } from 'vue'
import { eventsApi } from '../api/events'
import { ApiError } from '../api/client'
import { showRequestFailure } from '../app/requestFeedback'
import type { EventDefinition, PlaybackEventMarker } from '../types/events'
import { playbackReadBlockSize, type PlaybackDisplay } from './playback'
interface Options {
  playing?: MaybeRefOrGetter<boolean>
  patientId: MaybeRefOrGetter<string>; recordId: MaybeRefOrGetter<number>
  display: MaybeRefOrGetter<PlaybackDisplay | undefined>; sampleRate: MaybeRefOrGetter<number>
  sampleCount: MaybeRefOrGetter<number>; draggingUid: MaybeRefOrGetter<string | null>
}
export function usePlaybackEventMarkers(options: Options) {
  const markers = shallowRef<PlaybackEventMarker[]>([])
  const pending = ref(new Set<string>())
  const loading = ref(false); const readError = ref(''); const writeError = ref('')
  const error = computed(() => writeError.value || readError.value)
  const selectedUid = ref<string | null>(null)
  const identity = computed(() => `${toValue(options.patientId)}:${toValue(options.recordId)}`)
  // Read complete time blocks ahead of the played cursor. Projection still hides
  // future events, but they are ready as soon as their samples enter the trace.
  const block = computed(() => {
    const display = toValue(options.display)
    const size = display ? playbackReadBlockSize(display.seconds, toValue(options.sampleRate)) : 1
    const count = toValue(options.sampleCount)
    const index = Math.floor(Math.max(0, display?.position || 0) / size)
    return { size, count, index, start_sample: Math.max(0, (index - 1) * size), end_sample: Math.min(count, (index + 2) * size) }
  })
  const readKey = computed(() => `${block.value.size}:${block.value.count}:${block.value.index}`)
  let disposed = false; let generation = 0; let requestNumber = 0; let mutation = 0; let queued = false
  let controller: AbortController | undefined; let timer: ReturnType<typeof setInterval> | undefined
  const retryIds = new Map<string, string>()
  function upsert(row: PlaybackEventMarker) {
    const previous = markers.value.find(x => x.marker_uid === row.marker_uid)
    if (previous && previous.version > row.version) return
    markers.value = markers.value.filter(x => x.marker_uid !== row.marker_uid)
    if (row.deleted_at === null) markers.value = [...markers.value, row]
  }
  async function refresh() {
    if (disposed || document.hidden || !toValue(options.display)) return
    controller?.abort(); controller = new AbortController()
    const id = ++requestNumber; const current = generation; const started = mutation
    const patient = toValue(options.patientId); const record = toValue(options.recordId); const query = { start_sample: Math.min(block.value.start_sample, block.value.count), end_sample: block.value.end_sample }
    loading.value = true
    try {
      const found = new Map<string, PlaybackEventMarker>(); let cursor: string | undefined
      const seen = new Set<string>()
      do {
        const page = await eventsApi.listMarkers(patient, record, { ...query, limit: 500, cursor }, controller.signal)
        if (disposed || current !== generation || id !== requestNumber) return
        for (const row of page.items) {
          const old = found.get(row.marker_uid)
          if (!old || old.version < row.version) found.set(row.marker_uid, row)
        }
        cursor = page.next_cursor || undefined
        if (cursor && seen.has(cursor)) throw new Error('标记分页读取失败，请重试')
        if (cursor) seen.add(cursor)
      } while (cursor)
      // Any concurrent local mutation invalidates this entire snapshot.
      if (mutation !== started) return
      const protectedIds = new Set([...pending.value, toValue(options.draggingUid)])
      const old = markers.value
      for (const row of old) {
        if (protectedIds.has(row.marker_uid)) found.set(row.marker_uid, row)
        else if (found.has(row.marker_uid) && found.get(row.marker_uid)!.version < row.version) found.set(row.marker_uid, row)
      }
      markers.value = [...found.values()].filter(x => x.deleted_at === null)
      if (selectedUid.value && !found.has(selectedUid.value)) selectedUid.value = null
      readError.value = ''
    } catch (cause) {
      if (!disposed && current === generation && id === requestNumber && !controller.signal.aborted) {
        const message = cause instanceof Error ? cause.message : '标记读取失败，请重试'
        if (readError.value !== message) showRequestFailure(cause, message)
        readError.value = message
      }
    } finally {
      if (!disposed && current === generation && id === requestNumber) {
        loading.value = false
        if (queued) { queued = false; void refresh() }
      }
    }
  }
  async function operation<T>(uid: string, action: (patient: string, record: number) => Promise<T>, apply: (value: T) => void): Promise<T | null> {
    if (disposed || pending.value.has(uid)) return null
    const current = generation; mutation++
    pending.value = new Set([...pending.value, uid]); writeError.value = ''
    try {
      const result = await action(toValue(options.patientId), toValue(options.recordId))
      if (disposed || generation !== current) return null
      mutation++; apply(result); return result
    } catch (cause) {
      if (!disposed && current === generation) {
        writeError.value = showRequestFailure(cause, cause instanceof Error ? cause.message : '标记未能保存，请重试')
        if (cause instanceof ApiError && cause.status === 409) void refresh()
      }
      return null
    } finally {
      if (!disposed && generation === current) { const next = new Set(pending.value); next.delete(uid); pending.value = next }
    }
  }
  async function createAt(sampleIndex: number, event: EventDefinition, requestUid?: string) {
    const key = `${identity.value}:${event.event_uid}:${event.version}:${sampleIndex}`
    const uid = requestUid || retryIds.get(key) || crypto.randomUUID(); retryIds.set(key, uid)
    return operation(uid, (patient, record) => eventsApi.createMarker(patient, record, { marker_uid: uid, event_uid: event.event_uid, event_version: event.version, sample_index: sampleIndex }), row => { upsert(row); retryIds.delete(key); selectedUid.value = row.deleted_at === null ? row.marker_uid : null })
  }
  async function moveTo(uid: string, sampleIndex: number, version: number) {
    return (await operation(uid, (p, r) => eventsApi.moveMarker(p, r, uid, { sample_index: sampleIndex, version }), upsert)) !== null
  }
  async function deleteByUid(uid: string, version: number) {
    const result = await operation(uid, async (p, r) => { await eventsApi.deleteMarker(p, r, uid, { version }); return true }, () => { markers.value = markers.value.filter(x => x.marker_uid !== uid); if (selectedUid.value === uid) selectedUid.value = null })
    return result === true
  }
  watch(identity, () => { generation++; requestNumber++; queued = false; controller?.abort(); markers.value = []; readError.value = ''; writeError.value = ''; pending.value = new Set(); retryIds.clear(); selectedUid.value = null; void refresh() })
  watch(readKey, (key, previous) => {
    const playing = options.playing && toValue(options.playing)
    const sameScale = previous && key.split(':').slice(0, 2).join(':') === previous.split(':').slice(0, 2).join(':')
    if (playing && sameScale && loading.value) { queued = true; return }
    queued = false; requestNumber++; controller?.abort(); void refresh()
  })
  watch(() => options.playing ? toValue(options.playing) : false, playing => {
    if (playing) return
    queued = false; requestNumber++; controller?.abort(); void refresh()
  })
  function focus() { if (!document.hidden) void refresh(); else { queued = false; requestNumber++; controller?.abort(); loading.value = false } }
  onMounted(() => { timer = setInterval(() => { if (!loading.value) void refresh() }, 3000); window.addEventListener('focus', focus); document.addEventListener('visibilitychange', focus); void refresh() })
  onUnmounted(() => { disposed = true; generation++; controller?.abort(); clearInterval(timer); window.removeEventListener('focus', focus); document.removeEventListener('visibilitychange', focus) })
  return { markers, pending, loading, error, selectedUid, refresh, createAt, moveTo, deleteByUid }
}
