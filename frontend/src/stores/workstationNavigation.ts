import { computed, ref } from 'vue'

export const workstationNavCollapsed = ref(false)
export const workstationNavToggleLabel = computed(() => workstationNavCollapsed.value ? '展开侧栏' : '折叠侧栏')

export function toggleWorkstationNav() {
  workstationNavCollapsed.value = !workstationNavCollapsed.value
}
