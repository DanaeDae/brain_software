import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError } from '../api/client'
import { showRequestFailure } from '../app/requestFeedback'
import { AppMessage } from '../components/common/AppMessage'
import { emptyFilters, patientsApi } from '../api/patients'
import type { PatientDetail, PatientFilters, PatientSummary } from '../types/patients'

export function usePatients() {
  const router = useRouter()
  const patients = ref<PatientSummary[]>([])
  const filters = ref(emptyFilters())
  const selectedIds = ref<string[]>([])
  const total = ref(0)
  const page = ref(1)
  const pageSize = ref(20)
  const loading = ref(false)
  const deleting = ref(false)
  const error = ref('')
  let listGeneration = 0
  let disposed = false
  onUnmounted(() => { disposed = true; listGeneration++ })
  const singleId = computed(() => selectedIds.value.length === 1 ? selectedIds.value[0]! : null)

  async function fail(reason: unknown, refreshWarning?: string) {
    if (reason instanceof ApiError && reason.status === 401) {
      await router.replace('/login')
      return
    }
    const message = refreshWarning ?? (reason instanceof Error ? reason.message : '操作未完成，请重试。')
    error.value = showRequestFailure(reason, message, refreshWarning ? 'warning' : 'error')
  }

  function clearSelection() {
    selectedIds.value = []
  }

  async function load(nextPage = 1, refreshWarning?: string): Promise<boolean> {
    if (disposed) return false
    const generation = ++listGeneration
    clearSelection()
    loading.value = true
    error.value = ''
    try {
      const result = await patientsApi.list({ ...filters.value }, nextPage, pageSize.value)
      if (generation !== listGeneration) return false
      patients.value = result.items
      total.value = result.total
      page.value = result.page
      if (!result.items.length && nextPage > 1 && result.total > 0) {
        return await load(Math.ceil(result.total / pageSize.value), refreshWarning)
      }
      return true
    } catch (reason) {
      if (generation === listGeneration) {
        patients.value = []
        total.value = 0
        await fail(reason, refreshWarning)
      }
      return false
    } finally {
      if (generation === listGeneration) loading.value = false
    }
  }

  onMounted(() => { void load() })

  function selectSingle(id: string) {
    if (loading.value || deleting.value || !patients.value.some((row) => row.id === id)) return
    selectedIds.value = [id]
  }
  function toggle(id: string) {
    if (loading.value || deleting.value) return
    selectedIds.value = selectedIds.value.includes(id)
      ? selectedIds.value.filter((selected) => selected !== id) : [...selectedIds.value, id]
  }
  function toggleAll() {
    if (loading.value || deleting.value) return
    selectedIds.value = selectedIds.value.length === patients.value.length ? [] : patients.value.map((row) => row.id)
  }
  async function search(values: PatientFilters) {
    filters.value = { ...values }
    await load()
  }
  async function setPageSize(size: number) {
    if (loading.value || deleting.value) return
    page.value = 1
    pageSize.value = size
    await load()
  }
  async function refreshAfterChange(success: string, nextPage = 1) {
    const refreshed = await load(nextPage, `${success}，但列表刷新失败，请重试刷新。`)
    if (disposed) return
    if (refreshed) AppMessage('success', success)
  }
  async function created(patient: PatientDetail) {
    filters.value = emptyFilters()
    await refreshAfterChange(`患者 ${patient.name} 建档成功`)
    selectSingle(patient.id)
  }
  async function removePatients(ids: string[]) {
    if (deleting.value) return false
    deleting.value = true
    try {
      await patientsApi.remove(ids)
      await refreshAfterChange(`已删除 ${ids.length} 位患者`, page.value)
      return true
    } catch (reason) {
      if (disposed) return false
      if (reason instanceof ApiError && reason.status === 401) { await fail(reason); return false }
      const uncertain = reason instanceof ApiError && (reason.status === 0 || reason.status >= 500)
      showRequestFailure(reason, uncertain ? '删除结果未确认，请刷新检查，勿重复提交。' : '删除失败，请重试', uncertain ? 'warning' : 'error')
      return false
    }
    finally { deleting.value = false }
  }
  return { patients, selectedIds, total, page, pageSize, loading, deleting, error, singleId,
    load, setPageSize, selectSingle, toggle, toggleAll, search, created, removePatients, refreshAfterChange, fail }
}
