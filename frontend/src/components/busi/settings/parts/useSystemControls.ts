import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError } from '../../../../api/client'
import { showRequestFailure } from '../../../../app/requestFeedback'
import { systemControlsApi } from '../../../../api/systemControls'
import { currentUser } from '../../../../stores/auth'
import type { SystemControlsState } from '../../../../types/settings'

type Operation = { kind: 'volume'; value: number; id: string } | { kind: 'brightness'; value: number; id: string }
export function useSystemControls(active: () => boolean, blocked: () => boolean) {
  const router = useRouter()
  const state = ref<SystemControlsState | null>(null)
  const loading = ref(false)
  const applying = ref(false)
  const selectedDisplayId = ref<string | null>(null)
  const volumeDraft = ref<number | null>(null)
  const brightnessDraft = ref<number | null>(null)
  const queued = ref(0)
  const busy = computed(() => applying.value || queued.value > 0)
  const display = computed(() => state.value?.displays.find(item => item.id === selectedDisplayId.value) ?? null)
  const canVolume = computed(() => active() && !blocked() && !!state.value?.volume.supported && !!state.value.volume.device_id)
  const canBrightness = computed(() => active() && !blocked() && !!display.value?.supported)
  const pending = new Map<Operation['kind'], Operation>()
  let disposed = false
  let revision = 0
  let timer: number | undefined

  async function handleFailure(reason: unknown, notify = true) {
    if (reason instanceof ApiError && reason.status === 401) {
      currentUser.value = null
      state.value = null
      await router.replace('/login')
      return
    }
    if (notify) showRequestFailure(reason, reason instanceof Error ? reason.message : '系统控制未完成，请重试。')
  }
  function schedule() {
    if (timer === undefined && !disposed) timer = window.setTimeout(() => { timer = undefined; void flush() }, 200)
  }
  function clearPending() {
    pending.clear()
    queued.value = 0
    if (timer !== undefined) window.clearTimeout(timer)
    timer = undefined
  }
  async function load(reconcile = false) {
    if (disposed || loading.value || (!reconcile && busy.value)) return
    const generation = revision
    loading.value = true
    try {
      const result = await systemControlsApi.read()
      if (disposed || generation !== revision) return
      state.value = result
      volumeDraft.value = result.volume.value
      if (!result.displays.some(item => item.id === selectedDisplayId.value && item.supported)) {
        selectedDisplayId.value = result.displays.find(item => item.supported)?.id ?? null
      }
      brightnessDraft.value = display.value?.value ?? null
    } catch (reason) {
      if (!disposed && generation === revision) {
        state.value = null
        volumeDraft.value = brightnessDraft.value = null
        await handleFailure(reason, !reconcile)
      }
    } finally {
      if (!disposed) {
        loading.value = false
        if (pending.size) schedule()
      }
    }
  }
  function enqueue(kind: Operation['kind'], value: number | number[]) {
    if (disposed || typeof value !== 'number' || !Number.isInteger(value) || value < 0 || value > 100) return
    if (kind === 'volume') {
      if (!canVolume.value) return
      volumeDraft.value = value
      pending.set(kind, { kind, value, id: state.value!.volume.device_id! })
    } else {
      if (!canBrightness.value) return
      brightnessDraft.value = value
      pending.set(kind, { kind, value, id: display.value!.id })
    }
    ++revision
    queued.value = pending.size
    schedule()
  }
  async function flush() {
    if (disposed || applying.value || loading.value || !active() || blocked() || !pending.size) return
    const operation = pending.values().next().value as Operation
    pending.delete(operation.kind)
    applying.value = true
    queued.value = pending.size
    try {
      if (operation.kind === 'volume') {
        const result = await systemControlsApi.volume(operation.value, operation.id)
        if (disposed) return
        if (state.value) state.value.volume = result
        if (!pending.has('volume')) volumeDraft.value = result.value
      } else {
        const result = await systemControlsApi.brightness(operation.value, operation.id)
        if (disposed) return
        const index = state.value?.displays.findIndex(item => item.id === operation.id) ?? -1
        if (state.value && index >= 0) state.value.displays[index] = result
        if (!pending.has('brightness') && selectedDisplayId.value === operation.id) brightnessDraft.value = result.value
      }
    } catch (reason) {
      if (disposed) return
      clearPending()
      state.value = null
      volumeDraft.value = brightnessDraft.value = null
      await handleFailure(reason)
      if (!disposed && !(reason instanceof ApiError && reason.status === 401)) await load(true)
    } finally {
      if (!disposed) {
        applying.value = false
        if (pending.size) schedule()
      }
    }
  }
  watch(active, value => { if (!value) clearPending() })
  onMounted(() => {
    void load()
  })
  onUnmounted(() => { disposed = true; clearPending() })
  return { state, loading, applying, busy, volumeDraft, brightnessDraft,
    display, canVolume, canBrightness, enqueue }
}
