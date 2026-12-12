<script setup lang="ts">
import { ElButton, ElAvatar, ElDropdown, ElDropdownMenu, ElDropdownItem } from 'element-plus'
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import 'element-plus/es/components/dropdown/style/css'
import 'element-plus/es/components/dropdown-menu/style/css'
import 'element-plus/es/components/dropdown-item/style/css'
import { currentUser } from '../../../stores/auth'
import AppIcon from '../../common/AppIcon.vue'
defineProps<{ busy: boolean }>()
const emit = defineEmits<{ logout: [] }>()
const username = computed(() => currentUser.value?.username || '账号')
const dropdown = ref<InstanceType<typeof ElDropdown>>()
const trigger = ref<InstanceType<typeof ElButton>>()
const menu = ref<InstanceType<typeof ElDropdownMenu>>()
const open = ref(false)
let openingWithKeyboard = false
function openWithKeyboard() {
  openingWithKeyboard = true
  dropdown.value?.handleOpen()
}
async function visibilityChanged(visible: boolean) {
  open.value = visible
  if (visible && openingWithKeyboard) {
    openingWithKeyboard = false
    await nextTick()
    menu.value?.$el.querySelector('[role="menuitem"]')?.focus()
  }
}
function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && open.value) {
    dropdown.value?.handleClose()
    trigger.value?.ref?.focus()
  }
}
onMounted(() => document.addEventListener('keydown', onKeydown))
onUnmounted(() => document.removeEventListener('keydown', onKeydown))
</script>

<template>
  <ElDropdown ref="dropdown" class="nav-account" size="default" trigger="click" :trigger-keys="[]" placement="bottom-start"
    :popper-options="{ modifiers: [{ name: 'offset', options: { offset: [-2, 6] } }] }"
    popper-class="nav-account-popper" :show-arrow="false"
    :disabled="busy" @visible-change="visibilityChanged" @command="emit('logout')">
    <ElButton ref="trigger" class="nav-account-button" native-type="button" aria-label="账号菜单" :aria-description="username"
      :aria-expanded="open" :disabled="busy"
      @keydown.enter.prevent.stop="openWithKeyboard" @keydown.space.prevent.stop="openWithKeyboard" @keydown.down.prevent.stop="openWithKeyboard">
      <ElAvatar aria-hidden="true" :size="32"><AppIcon name="workstation-avatar" /></ElAvatar>
      <span class="nav-account-name">{{ username }}</span>
      <AppIcon name="chevron" class="nav-account-caret" />
    </ElButton>
    <template #dropdown>
      <ElDropdownMenu ref="menu" class="nav-account-menu">
        <ElDropdownItem class="nav-account-logout" command="logout" :disabled="busy">退出登录</ElDropdownItem>
      </ElDropdownMenu>
    </template>
  </ElDropdown>
</template>

<style scoped>
.nav-account { display: inline-flex; align-items: center; flex-shrink: 0; }
.nav-account-button {
  height: var(--eeg-control-height);
  padding: 0;
  border: 0;
  border-radius: var(--eeg-radius-icon);
  background: transparent;
  color: var(--eeg-color-inverse);
  font: 400 var(--eeg-font-body-size)/1 "Microsoft YaHei UI", var(--eeg-font-family);
}
.nav-account-button :deep(> span) { gap: calc(var(--eeg-space-12) / 2); }
.nav-account-button :deep(.el-avatar) { flex: none; background: var(--eeg-color-brand-500); color: var(--eeg-color-inverse); }
.nav-account-button:not(:disabled):is(:hover, [aria-expanded="true"]) { background: rgb(255 255 255 / 16%); color: var(--eeg-color-inverse); }
.nav-account-button:focus-visible { outline: 2px solid var(--eeg-color-inverse); outline-offset: 2px; }
.nav-account-name {
  margin-inline-start: calc(var(--eeg-space-12) / 4);
  max-width: var(--eeg-space-112);
  overflow: hidden;
  text-overflow: ellipsis;
}
.nav-account-caret {
  width: var(--eeg-icon-small);
  height: var(--eeg-icon-small);
  /* The SVG has 3px of horizontal inset after rotation. */
  margin-inline: calc(var(--eeg-space-12) / -4);
  color: #979797;
  transform: rotate(90deg);
}
:global(.nav-account-popper.el-dropdown__popper.el-popper) {
  --el-bg-color-overlay: var(--eeg-color-surface);
  --el-border-color-light: var(--eeg-color-brand-100);
  --el-dropdown-menu-box-shadow: var(--eeg-shadow-message);
  --el-dropdown-menuItem-hover-fill: var(--eeg-color-error-bg);
  --el-dropdown-menuItem-hover-color: var(--eeg-color-error);
  box-sizing: content-box;
  width: var(--eeg-space-112);
  border-radius: var(--eeg-radius-control);
  overflow: hidden;
  font-family: var(--eeg-font-message-family);
}
.nav-account-menu.el-dropdown-menu {
  padding-block: calc(var(--eeg-space-12) / 2);
}
.nav-account-menu :deep(.nav-account-logout.el-dropdown-menu__item) {
  height: var(--eeg-space-36);
  padding: 0 var(--eeg-space-16) 0 var(--eeg-space-20);
  font-size: var(--eeg-font-body-size);
  line-height: var(--eeg-font-body-line);
}
.nav-account-menu :deep(.nav-account-logout.el-dropdown-menu__item:not(.is-disabled, :hover, :focus)) {
  color: var(--eeg-color-danger-menu-text);
}
.nav-account-menu :deep(.nav-account-logout.el-dropdown-menu__item:not(.is-disabled):active) {
  color: var(--eeg-color-error-active);
}
</style>
