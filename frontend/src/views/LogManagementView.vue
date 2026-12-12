<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AllLogsView from './AllLogsView.vue'
import SecurityAuditView from './SecurityAuditView.vue'
import AdminPageLayout from '../layouts/AdminPageLayout.vue'
import SystemLogsView from './SystemLogsView.vue'

const route = useRoute()
const router = useRouter()
const activeTab = computed({
  get: () => route.query.tab === 'system' || route.query.tab === 'behavior' ? route.query.tab : 'all',
  set: (tab) => { void router.replace({ query: tab === 'all' ? {} : { tab } }) },
})
</script>

<template>
  <AdminPageLayout title="日志管理" back-tooltip="focus">
    <ElTabs v-model="activeTab" class="log-management-tabs" aria-label="日志分类">
      <ElTabPane label="全部日志" name="all" class="log-management-pane" lazy>
        <AllLogsView />
      </ElTabPane>
      <ElTabPane label="行为日志" name="behavior" class="log-management-pane" lazy>
        <SecurityAuditView />
      </ElTabPane>
      <ElTabPane label="系统日志" name="system" class="log-management-pane" lazy>
        <SystemLogsView />
      </ElTabPane>
    </ElTabs>
  </AdminPageLayout>
</template>

<style scoped>
.log-management-tabs, .log-management-tabs :deep(.el-tabs__content),
.log-management-pane, .log-management-pane :deep(.log-panel) {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.log-management-tabs :deep(.el-tabs__content) { overflow: visible; }
.log-management-pane :deep(.log-panel) { gap: var(--eeg-space-16); }
.log-management-pane :deep(.log-panel .client-pane) { flex: 1; }
.log-management-pane :deep(.logs-feedback) { width: auto; margin: 0 var(--eeg-space-panel) var(--eeg-space-8); }
</style>
