import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError } from '../api/client'
import { configurationApi } from '../api/examinationConfiguration'
import type { DeviceInfo, RecordConfiguration } from '../types/examinationConfiguration'
import { currentUser } from './auth'

export function useExaminationConfiguration() {
  const router = useRouter()
  const mode = ref<'prepare' | 'history'>('prepare')
  const devices = ref<DeviceInfo[]>([])
  const draftDeviceId = ref<number | null>(null)
  const historicalConfiguration = ref<RecordConfiguration | null>(null)
  const selectedRecordId = ref<number | null>(null)
  const loading = ref(false)
  const error = ref('')
  const historyLoading = ref(false)
  const historyError = ref('')
  const showDisabledDevices = ref(false)
  const draftDevice = computed(() => devices.value.find(d => d.id === draftDeviceId.value) ?? null)
  let optionsGeneration = 0
  let historyGeneration = 0
  let disposed = false
  onUnmounted(() => { disposed = true; ++optionsGeneration; ++historyGeneration })

  async function failure(reason: unknown): Promise<string> {
    if (reason instanceof ApiError && reason.status === 401) {
      currentUser.value = null
      clearHistory()
      await router.replace('/login')
      return ''
    }
    return reason instanceof Error ? reason.message : '配置暂不可用，请重试。'
  }
  async function loadOptions() {
    const generation = ++optionsGeneration
    loading.value = true
    error.value = ''
    try {
      const d = await configurationApi.devices()
      if (disposed || generation !== optionsGeneration) return
      devices.value = d
      if (!d.some(row => row.id === draftDeviceId.value && row.disabled_at === null)) draftDeviceId.value = null
    } catch (reason) {
      if (!disposed && generation === optionsGeneration) error.value = await failure(reason)
    } finally { if (!disposed && generation === optionsGeneration) loading.value = false }
  }
  function clearHistory() {
    ++historyGeneration
    mode.value = 'prepare'
    selectedRecordId.value = null
    historicalConfiguration.value = null
    historyLoading.value = false
    historyError.value = ''
  }
  async function selectRecord(patientId: string, recordId: number) {
    const generation = ++historyGeneration
    mode.value = 'history'
    selectedRecordId.value = recordId
    historicalConfiguration.value = null
    historyLoading.value = true
    historyError.value = ''
    try {
      const result = await configurationApi.recordConfiguration(patientId, recordId)
      if (!disposed && generation === historyGeneration && selectedRecordId.value === recordId) historicalConfiguration.value = result
    } catch (reason) {
      if (!disposed && generation === historyGeneration) historyError.value = await failure(reason)
    } finally { if (!disposed && generation === historyGeneration) historyLoading.value = false }
  }
  onMounted(() => { void loadOptions() })
  return { mode, devices, draftDeviceId, draftDevice,
    historicalConfiguration, selectedRecordId, loading, error, historyLoading, historyError,
    showDisabledDevices, loadOptions, selectRecord, clearHistory }
}
