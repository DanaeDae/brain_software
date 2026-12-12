<script setup lang="ts">
import { ref, watch } from 'vue'
import AppButton from './AppButton.vue'
import AppIcon from './AppIcon.vue'
import AppInput from './AppInput.vue'

withDefaults(defineProps<{ label?: string; toggleDisabled?: boolean }>(), { label: '密码' })
const password = defineModel<string>({ required: true })
const visible = ref(false)

watch(password, value => {
  if (!value) visible.value = false
})
</script>

<template>
  <AppInput v-model="password" class="app-password-input" :type="visible ? 'text' : 'password'">
    <template #suffix>
      <AppButton text class="app-password-toggle" native-type="button" :disabled="toggleDisabled"
        :aria-label="`${visible ? '隐藏' : '显示'}${label}`" :aria-controls="$attrs.id"
        :aria-pressed="visible" @mousedown.prevent @click="visible = !visible">
        <AppIcon :name="visible ? 'eye' : 'eye-off'" />
      </AppButton>
    </template>
  </AppInput>
</template>

<style scoped>
/* At 18px, the native mask glyph is 8.5px wide with an 11.7px advance. */
@font-face {
  font-family: "EEG Password Mask";
  src: url('/src/assets/fonts/password-mask.woff2') format('woff2');
  unicode-range: U+2022, U+25CF;
}
.app-password-input :deep(.el-input__inner:not(:placeholder-shown)) {
  color: var(--eeg-color-text-strong);
  font-size: var(--eeg-font-body-size);
  line-height: var(--eeg-font-control-line);
}
.app-password-input :deep(.el-input__inner[type='password']:not(:placeholder-shown)) {
  font-family: "EEG Password Mask", var(--eeg-font-family);
  font-size: var(--eeg-font-size-18);
}
.app-password-toggle.el-button {
  --el-button-text-color: var(--eeg-color-text-strong);
  --el-button-hover-text-color: var(--el-button-text-color);
  --el-button-active-text-color: var(--el-button-text-color);
  --el-fill-color-light: var(--eeg-color-selected);
  --el-fill-color: var(--eeg-color-page);
  width: var(--eeg-icon-large);
  height: var(--eeg-control-height);
  padding: 0;
}
.app-password-toggle .app-icon {
  width: var(--eeg-icon-large);
  height: var(--eeg-icon-large);
}
</style>
