<script setup lang="ts">
import { nextTick, onMounted, onUnmounted, ref } from 'vue'
import AppButton from './AppButton.vue'
import AppDialog from './AppDialog.vue'

defineProps<{ message: string }>()
const emit = defineEmits<{ close: [] }>()
const returnTarget = document.activeElement instanceof HTMLElement ? document.activeElement : null
onUnmounted(() => { void nextTick(() => { if (returnTarget?.isConnected) returnTarget.focus() }) })
const confirm = ref<InstanceType<typeof AppButton>>()

async function focusConfirm() {
  await nextTick()
  confirm.value?.focus()
}
onMounted(focusConfirm)
</script>

<template>
  <AppDialog title="操作未完成" width="var(--eeg-dialog-confirmation)" alert hide-close
    @close="emit('close')" @open-auto-focus="focusConfirm" @opened="focusConfirm">
    <template #content><p>{{ message }}</p></template>
    <template #footer>
      <AppButton ref="confirm" type="primary" native-type="button" @click="emit('close')">知道了</AppButton>
    </template>
  </AppDialog>
</template>
