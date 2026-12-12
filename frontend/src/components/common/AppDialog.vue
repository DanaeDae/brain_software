<script setup lang="ts">
import { ref, watchPostEffect } from 'vue'
import { ElDialog } from 'element-plus'
import 'element-plus/es/components/dialog/style/css'
import '../../assets/tokens.css'
import '../../assets/app-dialog.css'
import AppButton from './AppButton.vue'
import AppIcon from './AppIcon.vue'

const props = defineProps<{
  title: string
  message?: string
  busy?: boolean
  width?: string | number
  height?: string | number
  wide?: boolean
  fullscreen?: boolean
  hideClose?: boolean
  alert?: boolean
}>()
const emit = defineEmits<{ close: [] }>()
const header = ref<HTMLElement>()

watchPostEffect(() => {
  // Element Plus forwards attributes to the panel inside the modal role.
  if (props.alert) header.value?.closest('.el-overlay-dialog')?.setAttribute('role', 'alertdialog')
})

function close() {
  if (!props.busy) emit('close')
}
</script>

<template>
  <ElDialog :model-value="true" :title="title" :width="width" :fullscreen="fullscreen" class="client-dialog"
    :style="{ '--app-dialog-height': typeof height === 'number' ? `${height}px` : height }"
    :class="{ 'client-dialog-wide': wide, 'client-dialog-structured': message || $slots.content || $slots.footer }"
    align-center append-to-body :show-close="false" :close-on-click-modal="false" :close-on-press-escape="!busy"
    :modal-class="fullscreen ? 'client-dialog-overlay' : 'client-dialog-overlay app-dialog-overlay'" footer-class="dialog-actions"
    :before-close="close">
    <template #header>
      <div ref="header" class="client-dialog-header">
        <div class="client-dialog-title"><h2>{{ title }}</h2><slot name="title-extra" /></div>
        <AppButton v-if="!hideClose" class="icon-button" native-type="button" aria-label="关闭" :disabled="busy" @click="close">
          <template #icon><AppIcon name="close" /></template>
        </AppButton>
      </div>
    </template>
    <div v-if="message || $slots.content || $slots.footer" class="app-dialog-content">
      <p v-if="message" class="app-dialog-message">{{ message }}</p>
      <slot name="content"><slot /></slot>
    </div>
    <slot v-else />
    <template v-if="$slots.footer" #footer>
      <slot name="footer" />
    </template>
  </ElDialog>
</template>
