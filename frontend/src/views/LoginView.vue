<script setup lang="ts">
import AppInput from '../components/common/AppInput.vue'
import AppPasswordInput from '../components/common/AppPasswordInput.vue'
import { computed, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Loading } from '@element-plus/icons-vue'
import { ElIcon } from 'element-plus'
import 'element-plus/es/components/icon/style/css'
import { ApiError, ApiTimeoutError } from '../api/client'
import LoginLayout from '../layouts/LoginLayout.vue'
import { rememberedUsername, signIn } from '../stores/auth'
import { useBackendConnection } from '../platform/useBackendConnection'
import { AppMessage } from '../components/common/AppMessage'

// 登录依赖本地服务就绪，连接异常由应用级 AppMessage 提示。
const backend = useBackendConnection()

const router = useRouter()
const route = useRoute()
const remembered = rememberedUsername()
const username = ref(remembered)
const password = ref('')
const remember = ref(Boolean(remembered))
const submitting = ref(false)
const touched = ref(false)
const credentialError = ref(false)
let formMessage: ReturnType<typeof AppMessage> | undefined
function clearFormMessage() {
  formMessage?.close()
  formMessage = undefined
}
watch([username, password], () => {
  credentialError.value = false
  clearFormMessage()
})
watch(() => route.query.reason === 'service' && backend.ready.value, (unverified, _, onCleanup) => {
  if (!unverified) return
  const notice = AppMessage('warning', '暂时无法验证登录状态，请检查本地服务后重试。')
  onCleanup(() => notice.close())
}, { immediate: true })
onUnmounted(clearFormMessage)
const usernameError = computed(() => {
  if (!username.value) return '请输入账号'
  return /^[A-Za-z0-9_-]{1,64}$/.test(username.value) ? '' : '账号仅支持英文字母、数字、下划线和短横线'
})
const passwordError = computed(() => {
  if (!password.value) return '请输入密码'
  return /^[A-Za-z0-9_-]{1,128}$/.test(password.value) ? '' : '密码仅支持英文字母、数字、下划线和短横线'
})

async function submit() {
  if (submitting.value || !backend.ready.value) return
  touched.value = true
  clearFormMessage()
  credentialError.value = false
  const validationError = usernameError.value || passwordError.value
  if (validationError) {
    formMessage = AppMessage('error', validationError)
    return
  }
  submitting.value = true
  try {
    await signIn({ username: username.value, password: password.value }, remember.value)
    touched.value = false
    password.value = ''
    await router.replace('/workstation')
    if (router.currentRoute.value.path === '/change-password') {
      AppMessage('success', '首次登录请修改密码')
    }
  } catch (error) {
    if (error instanceof ApiTimeoutError) return
    if (error instanceof ApiError && error.status === 401) {
      credentialError.value = true
      formMessage = AppMessage('error', '账号名或登录密码不正确')
    } else {
      const type = error instanceof ApiError && error.status === 0 ? 'warning' : 'error'
      formMessage = AppMessage(type, error instanceof ApiError ? error.message : '登录未完成，请重试。')
    }
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <LoginLayout>
    <div class="login-content">
      <div class="section-kicker">欢迎使用</div>
      <h1 class="login-heading">欢迎登录工作站</h1>
      <p class="login-description">请使用装机时配置的账号登录。</p>
      <ElForm label-position="top" class="login-form" novalidate :disabled="submitting" :aria-busy="submitting" @submit.prevent="submit">
        <ElFormItem class="field login-account-field" label="账号" for="username">
          <AppInput id="username" v-model="username" name="username" autocomplete="username"
            placeholder="请输入账号" maxlength="64" :disabled="submitting"
            :aria-invalid="credentialError || (touched && Boolean(usernameError))" />
        </ElFormItem>
        <ElFormItem class="field" label="密码" for="password">
          <AppPasswordInput id="password" v-model="password" name="password" autocomplete="current-password"
            placeholder="请输入密码" maxlength="128" :disabled="submitting || backend.local" :toggle-disabled="submitting"
            :aria-invalid="credentialError || (touched && Boolean(passwordError))" />
        </ElFormItem>
        <ElCheckbox v-model="remember" class="remember-control" :disabled="submitting">记住账号</ElCheckbox>
        <ElButton class="primary-button login-button" native-type="submit" :aria-label="submitting ? '正在登录…' : '登录工作站'"
          :disabled="submitting || !backend.ready.value">
          <span>登录</span>
          <ElIcon v-if="submitting" class="is-loading" aria-hidden="true"><Loading /></ElIcon>
        </ElButton>
      </ElForm>
    </div>
  </LoginLayout>
</template>
