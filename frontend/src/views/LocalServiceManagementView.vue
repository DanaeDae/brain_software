<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { request } from '../api/client'
import AdminNavigation from '../components/busi/admin/AdminNavigation.vue'
import ServiceConnectionDetails from '../components/busi/connection/parts/ServiceConnectionDetails.vue'
import WorkstationHeader from '../components/busi/workstation/WorkstationHeader.vue'
import AppIcon from '../components/common/AppIcon.vue'
import AppTable from '../components/common/AppTable.vue'
import { currentUser } from '../stores/auth'
import { backendService } from '../stores/backendService'
import '../assets/workstation.css'
import './admin-records.css'

const router = useRouter()
const adminId = computed(() => {
  const user = currentUser.value
  return user?.role === 'admin' && !user.must_change_password ? user.id : null
})
const labels = {
  data_directory: '数据目录',
  database: '业务数据库',
  records: '原始脑电记录',
  messages: '消息数据库',
  audit: '安全审计库',
  keys: '密钥目录',
  logs: '诊断日志目录',
  exports: '临时导出目录',
  desktop_state: '桌面服务状态',
  electron_profile: '客户端配置目录',
}
const paths = ref<Record<string, string>>({})
const loading = ref(false)
const ready = backendService.ready
const fileAddresses = computed(() => Object.entries(labels).flatMap(([id, name]) =>
  paths.value[id] ? [{ id, name, path: paths.value[id] }] : []))

watch([ready, adminId], async ([connected, id], [, previousId], onCleanup) => {
  if (id !== previousId) paths.value = {}
  loading.value = connected && id !== null
  if (!loading.value) return
  const controller = new AbortController()
  onCleanup(() => controller.abort())
  try {
    const result = await request<Record<string, string>>('/admin/local-service/file-addresses', {
      signal: controller.signal,
    })
    if (!controller.signal.aborted) paths.value = result
  } catch {
    if (!controller.signal.aborted) paths.value = {}
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}, { immediate: true })
</script>

<template>
  <div class="client-workstation">
    <WorkstationHeader>
      <template #leading>
        <ElTooltip content="返回工作站" :trigger="['hover', 'focus']" :trigger-keys="[]"
          placement="bottom" popper-class="button-tooltip" :show-after="0">
          <ElButton class="window-control" native-type="button" aria-label="返回工作站" @click="router.push('/workstation')">
            <AppIcon name="admin-back" />
          </ElButton>
        </ElTooltip>
      </template>
    </WorkstationHeader>
    <div class="admin-records-layout">
      <AdminNavigation />
      <main class="admin-records-main admin-action-surface">
        <div class="admin-records-heading"><h1>本地服务管理</h1></div>
        <template v-if="adminId !== null">
          <ServiceConnectionDetails />
          <section class="client-pane file-addresses" aria-labelledby="file-addresses-title">
            <h2 id="file-addresses-title" class="app-section-title">文件地址</h2>
            <AppTable v-if="fileAddresses.length" :data="fileAddresses" row-key="id" table-layout="auto" class="file-address-table">
              <ElTableColumn prop="name" label="文件或目录" width="112" />
              <ElTableColumn label="存储路径">
                <template #default="{ row }"><span class="file-address-path">{{ row.path }}</span></template>
              </ElTableColumn>
            </AppTable>
            <p v-else class="file-address-status" role="status">
              {{ loading ? '正在读取文件地址…' : ready ? '暂时无法读取文件地址' : '服务连接后显示文件地址' }}
            </p>
          </section>
        </template>
      </main>
    </div>
  </div>
</template>

<style scoped>
.client-pane.file-addresses { flex: none; gap: var(--eeg-space-16); padding: var(--eeg-space-panel); }
.file-address-table :deep(.app-table__body) { contain: inline-size; min-height: 0; }
.file-address-table :deep(.el-table__body .cell) {
  padding-block: var(--eeg-space-8);
  white-space: normal;
  overflow-wrap: anywhere;
}
.file-address-path { display: block; user-select: text; }
.file-address-status { margin: 0; color: var(--eeg-color-secondary); }
@media (max-width: 640px) {
  .file-address-table :deep(.el-table__body .el-table__cell) { vertical-align: top; }
}
</style>
