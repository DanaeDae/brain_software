<script lang="ts">
import { ref } from 'vue'

const adminNavCollapsed = ref(false)
</script>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, watch } from 'vue'
import { adminMessagesApi } from '../../../api/adminMessages'
import { advancedAccessEnabled, currentUser } from '../../../stores/auth'
import { backendService } from '../../../stores/backendService'
import { useRoute, useRouter } from 'vue-router'
import AppIcon from '../../common/AppIcon.vue'

const entries = [
  { path: '/admin', icon: 'user', label: '账号管理' },
  { path: '/admin/integration', icon: 'link', label: '三方对接管理' },
  { path: '/admin/acquisition-box-firmware', icon: 'acquisition-box', label: '采集盒管理' },
  { path: '/admin/local-service', icon: 'server', label: '本地服务管理' },
  { path: '/admin/logs', icon: 'record', label: '日志管理' },
] as const

const route = useRoute(), router = useRouter()
const adminAdditionalNavigationVisible = computed(() =>
  advancedAccessEnabled.value && currentUser.value?.role === 'admin',
)
const visibleEntries = computed(() => adminAdditionalNavigationVisible.value ? entries : entries.slice(0, 1))
const toggleLabel = computed(() => adminNavCollapsed.value ? '展开侧栏' : '折叠侧栏')
const canLoadUnread = computed(() =>
  adminAdditionalNavigationVisible.value && backendService.ready.value)
const unread = ref(0)
let timer: ReturnType<typeof setInterval> | undefined
let active = true
async function loadUnread() {
  if (!canLoadUnread.value) return
  try {
    const result = await adminMessagesApi.list(1, 1)
    if (active && canLoadUnread.value) unread.value = result.unread
  } catch { if (active) unread.value = 0 }
}
function updateUnread(event: Event) {
  if (canLoadUnread.value) unread.value = (event as CustomEvent<number>).detail
}
watch(canLoadUnread, canLoad => {
  if (canLoad) void loadUnread()
  else unread.value = 0
})
onMounted(() => {
  window.addEventListener('eeg:admin-messages-unread', updateUnread)
  void loadUnread()
  timer = setInterval(loadUnread, 10000)
})
onUnmounted(() => {
  active = false
  clearInterval(timer)
  window.removeEventListener('eeg:admin-messages-unread', updateUnread)
})
</script>
<template>
  <nav class="account-nav workstation-nav" :class="{ 'workstation-nav--collapsed': adminNavCollapsed }" aria-label="管理后台导航">
    <ElMenu id="admin-business-navigation" class="workstation-menu" :default-active="route.path"
      :collapse="adminNavCollapsed" :collapse-transition="false" @select="router.push($event)">
      <ElMenuItem v-for="entry in visibleEntries" :key="entry.path" :index="entry.path" class="nav-entry"
        :aria-current="route.path === entry.path ? 'page' : undefined" :aria-label="entry.label">
        <AppIcon :name="entry.icon" />
        <template #title><span>{{ entry.label }}</span></template>
      </ElMenuItem>
      <ElMenuItem v-if="adminAdditionalNavigationVisible" index="/admin/messages" class="nav-entry" :aria-current="route.path === '/admin/messages' ? 'page' : undefined"
        :aria-label="unread ? `消息中心，${unread} 条未读` : '消息中心'">
        <ElBadge class="account-nav-message-icon" is-dot :hidden="!adminNavCollapsed || unread === 0">
          <AppIcon name="server" />
        </ElBadge>
        <template #title><ElBadge :value="unread" :hidden="unread === 0" :max="99"><span>消息中心</span></ElBadge></template>
      </ElMenuItem>
    </ElMenu>
    <ElTooltip :content="toggleLabel" :trigger="['hover', 'focus']" :trigger-keys="[]" placement="right" popper-class="button-tooltip">
      <div class="nav-collapse-control">
        <ElButton class="window-control nav-collapse-toggle" native-type="button" :aria-label="toggleLabel"
          :aria-expanded="!adminNavCollapsed" aria-controls="admin-business-navigation" @click="adminNavCollapsed = !adminNavCollapsed">
          <AppIcon :name="adminNavCollapsed ? 'nav-expand' : 'nav-collapse'" />
        </ElButton>
      </div>
    </ElTooltip>
  </nav>
</template>
<style scoped>
.account-nav .workstation-menu { overflow: hidden auto; }
.account-nav-message-icon { display: flex; flex: none; }
@media (max-width: 640px) {
  .account-nav { --workstation-nav-expanded-width: var(--eeg-space-112); }
  .account-nav:not(.workstation-nav--collapsed) :deep(.workstation-menu .el-menu-item.nav-entry) { padding: 0 var(--eeg-space-4); white-space: normal; }
  .account-nav .nav-entry span, .account-nav :deep(.nav-entry .el-badge) { min-width: 0; overflow-wrap: anywhere; }
  .account-nav .app-icon { flex-shrink: 0; }
}
</style>
