<script setup lang="ts">
import AdminPageLayout from '../layouts/AdminPageLayout.vue'
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { showRequestFailure } from '../app/requestFeedback'
import { adminMessagesApi, type AdminMessage, type AdminMessageFilters } from '../api/adminMessages'
import AppButton from '../components/common/AppButton.vue'
import AppSelect from '../components/common/AppSelect.vue'
import AppTable from '../components/common/AppTable.vue'
import { currentUser } from '../stores/auth'
import { backendService } from '../stores/backendService'

const rows = ref<AdminMessage[]>([]), total = ref(0)
const page = ref(1), pageSize = ref(20)
const draftFilters = ref<AdminMessageFilters>({})
const appliedFilters = ref<AdminMessageFilters>({})
const filtered = computed(() => typeof appliedFilters.value.active === 'boolean' ||
  typeof appliedFilters.value.read === 'boolean' || Boolean(appliedFilters.value.kind))
const kinds: Record<AdminMessage['kind'], string> = {
  disk_low: '磁盘空间不足', disk_full: '磁盘空间已满', disk_write_failed: '磁盘写入失败',
  service: '服务异常', audit: '审计异常', audit_gap: '审计记录缺失',
}
const busy = ref(false), loadFailed = ref(false), updating = ref<string>()
const connected = computed(() => backendService.ready.value)
const time = (value: string) => new Date(value).toLocaleString('zh-CN', { hour12: false })
let query: AbortController | undefined
let timer: ReturnType<typeof setInterval> | undefined
let active = true

function title(row: AdminMessage) {
  const disk = row.resource === 'audit' ? '审计盘' : '数据盘'
  if (row.kind === 'disk_low') return `${disk}空间不足`
  if (row.kind === 'disk_write_failed') return `${disk}空间不足，写入受影响`
  if (row.kind === 'disk_full') return `${disk}空间已满`
  if (row.kind === 'service') return row.details.event?.includes('start_failed') || row.details.event === 'backend_spawn_failed'
    ? '本地服务启动失败' : '本地服务异常退出'
  if (row.kind === 'audit_gap') return '部分审计记录缺失'
  return row.details.state === 'integrity_failed' ? '审计记录完整性异常' : '审计记录暂时无法写入'
}

function advice(row: AdminMessage) {
  if (row.kind.startsWith('disk_')) {
    const available = row.details.available_bytes
    const space = available === undefined ? '' : available < 1024 ** 3
      ? `剩余 ${available > 0 && available < 1024 ** 2 ? '不足 1' : Math.floor(available / 1024 ** 2)} MB。`
      : `剩余 ${(available / 1024 ** 3).toFixed(1)} GB。`
    return `${space}请检查磁盘空间，必要时联系维护人员。`
  }
  if (row.kind === 'service') return row.active ? '请检查本地服务或重新打开工作站。' : '本地服务已重新连接。'
  if (row.kind === 'audit_gap') {
    const since = row.details.affected_from ? `最早可能从 ${time(row.details.affected_from)} 开始。` : ''
    return `${since}请核对该时段的审计覆盖情况。`
  }
  return '业务操作可继续。请检查审计存储并核验记录。'
}

async function load(quiet = false) {
  if (!active || !connected.value || currentUser.value?.role !== 'admin') return
  if (quiet && busy.value) return
  query?.abort()
  const controller = new AbortController()
  query = controller
  if (!quiet) busy.value = true
  try {
    const result = await adminMessagesApi.list(page.value, pageSize.value, appliedFilters.value, controller.signal)
    if (controller.signal.aborted || currentUser.value?.role !== 'admin') return
    rows.value = result.items
    total.value = result.total
    loadFailed.value = false
    window.dispatchEvent(new CustomEvent('eeg:admin-messages-unread', { detail: result.unread }))
  } catch (cause) {
    if (!controller.signal.aborted) {
      if (!quiet || !loadFailed.value) showRequestFailure(cause, '暂时无法读取消息', 'warning')
      loadFailed.value = true
    }
  } finally { if (!controller.signal.aborted) busy.value = false }
}

async function markRead(id: string) {
  updating.value = id
  try { await adminMessagesApi.markRead(id); await load() }
  catch (cause) { if (active) showRequestFailure(cause, '暂时无法标记已读，请重试') }
  finally { updating.value = undefined }
}
function search() {
  appliedFilters.value = { ...draftFilters.value }
  page.value = 1
  void load()
}
function clear() { query?.abort(); rows.value = []; total.value = 0; busy.value = false }
watch(currentUser, user => { if (user?.role !== 'admin') clear() })
watch(connected, value => { if (value) void load(); else clear() })
onMounted(() => { void load(); timer = setInterval(() => { void load(true) }, 5000) })
onUnmounted(() => { active = false; clearInterval(timer); clear() })
</script>

<template>
  <AdminPageLayout title="消息中心" :back-tooltip="false">
    <section class="client-pane" aria-label="异常消息">
      <ElForm class="admin-records-filters" label-position="top" @submit.prevent="search">
        <ElFormItem label="恢复状态"><AppSelect v-model="draftFilters.active" clearable
          placeholder="全部状态" aria-label="恢复状态">
          <ElOption label="未恢复" :value="true" /><ElOption label="已恢复" :value="false" />
        </AppSelect></ElFormItem>
        <ElFormItem label="阅读状态"><AppSelect v-model="draftFilters.read" clearable
          placeholder="全部阅读状态" aria-label="阅读状态">
          <ElOption label="未读" :value="false" /><ElOption label="已读" :value="true" />
        </AppSelect></ElFormItem>
        <ElFormItem label="异常类型"><AppSelect v-model="draftFilters.kind" clearable
          placeholder="全部类型" aria-label="异常类型">
          <ElOption v-for="(label, kind) in kinds" :key="kind" :label="label" :value="kind" />
        </AppSelect></ElFormItem>
        <div class="admin-records-actions">
          <AppButton appearance="outline" native-type="submit" :disabled="!connected || busy">查询</AppButton>
          <AppButton appearance="outline" native-type="button" :disabled="!connected || busy" @click="load()">刷新</AppButton>
        </div>
      </ElForm>
      <AppTable appearance="workstation" :data="rows" row-key="id" :loading="busy" pagination :page="page" :page-size="pageSize" :total="total"
        :filtered="filtered"
        @update:page="page = $event; load()" @update:page-size="pageSize = $event; page = 1; load()">
        <template v-if="!connected || loadFailed" #empty><span /></template>
        <ElTableColumn label="首次发生" min-width="166"><template #default="{ row }">{{ time(row.first_at) }}</template></ElTableColumn>
        <ElTableColumn label="异常" min-width="174"><template #default="{ row }">{{ title(row as AdminMessage) }}</template></ElTableColumn>
        <ElTableColumn label="状态" min-width="104"><template #default="{ row }">
          <ElTag :type="row.active ? 'warning' : 'success'">{{ row.kind === 'disk_write_failed' ? '待核查' : row.active ? '未恢复' : '已恢复' }}</ElTag>
        </template></ElTableColumn>
        <ElTableColumn label="处理建议" min-width="220" show-overflow-tooltip><template #default="{ row }">{{ advice(row as AdminMessage) }}</template></ElTableColumn>
        <ElTableColumn label="操作" class-name="table-actions" width="100"><template #default="{ row }">
          <AppButton v-if="!row.read" native-type="button" text class="table-action" :loading="updating === row.id" @click="markRead(row.id)">标为已读</AppButton>
          <span v-else>已读</span>
        </template></ElTableColumn>
      </AppTable>
    </section>
  </AdminPageLayout>
</template>
