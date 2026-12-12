<script setup lang="ts">
import { useRouter } from 'vue-router'
import { ElTooltip } from 'element-plus'
import 'element-plus/es/components/tooltip/style/css'
import AdminNavigation from '../components/busi/admin/AdminNavigation.vue'
import WorkstationHeader from '../components/busi/workstation/WorkstationHeader.vue'
import AppButton from '../components/common/AppButton.vue'
import AppIcon from '../components/common/AppIcon.vue'
import '../assets/workstation.css'
import '../views/admin-records.css'

withDefaults(defineProps<{
  title?: string
  backTooltip?: 'hover' | 'focus' | false
}>(), { backTooltip: 'hover' })

const router = useRouter()
</script>

<template>
  <div class="client-workstation admin-page-layout">
    <WorkstationHeader>
      <template #leading>
        <ElTooltip :disabled="backTooltip === false" :trigger="backTooltip === 'focus' ? ['hover', 'focus'] : 'hover'"
          :trigger-keys="[]" content="返回工作站" placement="bottom" popper-class="button-tooltip" :show-after="0">
          <AppButton class="window-control" native-type="button" aria-label="返回工作站" @click="router.push('/workstation')">
            <AppIcon name="admin-back" />
          </AppButton>
        </ElTooltip>
      </template>
    </WorkstationHeader>
    <div class="admin-records-layout">
      <AdminNavigation />
      <main class="admin-records-main admin-action-surface">
        <div v-if="title" class="admin-records-heading"><h1><slot name="title">{{ title }}</slot></h1></div>
        <slot />
      </main>
    </div>
  </div>
</template>
