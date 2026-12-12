<script setup lang="ts">
import { onUnmounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import AppButton from '../components/common/AppButton.vue'
import { AppMessage } from '../components/common/AppMessage'
import { hasGlobalRequestFeedback } from '../app/requestFeedback'
import AppPasswordInput from '../components/common/AppPasswordInput.vue'
import { authApi } from '../api/auth'
import { currentUser, signOut } from '../stores/auth'
import LoginLayout from '../layouts/LoginLayout.vue'
import { validatePassword } from '../utils/password'
const router = useRouter()
const newPasswordHint = '请设置 8–32 位密码，需同时包含英文字母与数字'
const passwordFields = reactive([
  { id: 'old-password', label: '原密码', placeholder: '请输入原密码', autocomplete: 'current-password', value: '' },
  { id: 'new-password', label: '新密码', placeholder: newPasswordHint, autocomplete: 'new-password', maxlength: 128, value: '' },
  { id: 'confirm-password', label: '确认新密码', placeholder: '请再次输入新密码', autocomplete: 'new-password', maxlength: 128, value: '' },
])
const [current, password, confirmation] = passwordFields
const busy = ref(false)
let formMessage: ReturnType<typeof AppMessage> | undefined
function clearFormMessage() {
  formMessage?.close()
  formMessage = undefined
}
onUnmounted(clearFormMessage)

async function returnToLogin() {
  if (busy.value) return
  clearFormMessage()
  busy.value = true
  try { await signOut(); await router.replace('/login') }
  catch (e) { if (!hasGlobalRequestFeedback(e)) formMessage = AppMessage('error', e instanceof Error ? e.message : '返回登录页失败，请重试') }
  finally { busy.value = false }
}
async function submit() {
  if (busy.value) return
  clearFormMessage()
  const passwordError = validatePassword(password.value, currentUser.value?.username, newPasswordHint)
  const validationError = passwordError || (password.value !== confirmation.value ? '两次输入的新密码不一致' : '')
  if (validationError) {
    formMessage = AppMessage('error', validationError)
    return
  }
  busy.value = true
  try {
    await authApi.changePassword(current.value, password.value)
    currentUser.value = null
    await router.replace('/login')
    AppMessage('success', '密码修改成功，请使用新密码登录')
  } catch (e) { if (!hasGlobalRequestFeedback(e)) formMessage = AppMessage('error', e instanceof Error ? e.message : '修改密码失败') }
  finally {
    for (const field of passwordFields) field.value = ''
    busy.value = false
  }
}
</script>
<template>
  <LoginLayout class="change-password-layout" with-back>
    <div class="login-content">
      <h1 class="login-heading">欢迎登录工作站</h1>
      <ElForm label-position="top" class="login-form change-password-form" @input="clearFormMessage" @submit.prevent="submit">
        <div class="change-password-fields">
          <ElFormItem v-for="field in passwordFields" :key="field.id" :label="field.label" :for="field.id">
            <AppPasswordInput :id="field.id" v-model="field.value" :label="field.label"
              :autocomplete="field.autocomplete" :maxlength="field.maxlength" :placeholder="field.placeholder"
              :toggle-disabled="busy" />
          </ElFormItem>
        </div>
        <div class="change-password-feedback">
          <p v-if="currentUser?.role === 'doctor'" class="change-password-hint">请先修改临时密码，再进入工作站。</p>
        </div>
        <ElButton class="primary-button login-button" native-type="submit" :disabled="busy">确认修改</ElButton>
      </ElForm>
      <AppButton link class="login-return-button" native-type="button" :disabled="busy" @click="returnToLogin">
        返回登录
      </AppButton>
    </div>
  </LoginLayout>
</template>
<style scoped>
.change-password-layout { border-radius: 0; }
.login-return-button.el-button {
  --el-button-text-color: #818a9d;
  --el-button-hover-link-text-color: var(--eeg-color-secondary);
  --el-button-active-color: var(--eeg-color-text);
  width: 100%;
  height: 54px;
  margin-top: var(--eeg-space-8);
  padding: 0;
  font-family: "Microsoft YaHei UI", var(--eeg-font-family);
  font-size: var(--eeg-font-size-16);
  font-weight: normal;
  line-height: var(--eeg-font-control-line);
  letter-spacing: var(--eeg-space-4);
}
.change-password-fields { display: grid; gap: var(--eeg-space-16); }
.change-password-fields > :deep(.el-form-item) { margin: 0; }
.change-password-fields :deep(.el-form-item__label) {
  margin-bottom: calc(var(--eeg-space-12) / 2);
  color: rgb(0 0 0 / 80%);
  font-weight: 600;
  line-height: 18px;
}
.change-password-feedback {
  display: grid;
  align-content: center;
  min-height: calc(var(--eeg-space-48) + var(--eeg-space-20));
  padding-block: var(--eeg-space-8);
}
.change-password-form .login-button { margin-top: 0; }
.change-password-hint { margin: 0; color: var(--eeg-color-secondary); font-size: var(--eeg-font-body-size); }
</style>
