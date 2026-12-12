<script setup lang="ts">
import AdminPageLayout from '../layouts/AdminPageLayout.vue'
import AppInput from '../components/common/AppInput.vue'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElTooltip } from 'element-plus'
import { currentUser } from '../stores/auth'
import 'element-plus/es/components/tooltip/style/css'
import { ApiError, request } from '../api/client'
import { showRequestFailure } from '../app/requestFeedback'
import AppDialog from '../components/common/AppDialog.vue'
import AppIcon from '../components/common/AppIcon.vue'
import AppButton from '../components/common/AppButton.vue'
import AppTable from '../components/common/AppTable.vue'
import { validatePassword } from '../utils/password'
import { validateNewUsername } from '../utils/username'
import { AppMessage } from '../components/common/AppMessage'
type Account = { id: number; username: string; active: boolean; role: 'admin' | 'doctor' }
const roleLabels: Record<Account['role'], string> = { admin: '管理员', doctor: '医师' }
const createAccountLabel = '新建账号'
let disposed = false
let usernameErrorMessage: ReturnType<typeof AppMessage> | undefined
onUnmounted(() => {
  disposed = true
  usernameErrorMessage?.close()
})
const router = useRouter(), accounts = ref<Account[]>([]), username = ref('')
const creating = ref(false), page = ref(1), pageSize = ref(20)
const accountKeyword = ref('')
const searchKeyword = computed(() => accountKeyword.value.trim().toLowerCase())
const filteredAccounts = computed(() => {
  const keyword = searchKeyword.value
  if (!keyword) return accounts.value
  return accounts.value.filter(account => account.username.toLowerCase().includes(keyword))
})
const visibleAccounts = computed(() => filteredAccounts.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value))
const confirmation = ref<{ account: Account; kind: 'active' | 'reset' } | null>(null)
const confirmationCopy = computed(() => {
  const pending = confirmation.value
  if (!pending) return null
  const { account, kind } = pending
  if (kind === 'reset') return { title: '重置密码', message: `确定重置 ${account.username} 的密码吗？`, button: '重置', danger: true }
  const verb = account.active ? '停用' : '启用'
  return { title: `${verb}账号`, message: `确定${verb} ${account.username} 的账号吗？`, button: verb, danger: account.active }
})
const error = ref(''), listFailed = ref(false), busy = ref(false)
const changingAdmin = ref(false), adminChangeSuccess = ref(false), currentPassword = ref(''), adminPassword = ref(''), adminConfirmation = ref('')
function closeAdminChange() { if (busy.value) return; changingAdmin.value = false; currentPassword.value = ''; adminPassword.value = ''; adminConfirmation.value = ''; error.value = '' }
async function changeAdminPassword() {
  if (busy.value) return
  const invalid = validatePassword(adminPassword.value, currentUser.value?.username)
  if (invalid) { AppMessage('error', invalid); return }
  if (adminPassword.value !== adminConfirmation.value) { AppMessage('error', '两次输入的新密码不一致'); return }
  busy.value = true; error.value = ''
  try {
    await request('/auth/admin-change-password', { method: 'POST', body: JSON.stringify({ current_password: currentPassword.value, new_password: adminPassword.value }) })
    currentUser.value = null; changingAdmin.value = false; adminChangeSuccess.value = true
  } catch (e) {
    if (!disposed) showRequestFailure(e, e instanceof ApiError && e.status === 0
      ? '修改结果未确认，请重新登录检查。'
      : e instanceof Error ? e.message : '修改密码失败，请重试。')
  }
  finally { busy.value = false }
}
const rules = '账号为 4–20 位英文字母、数字、下划线或短横线，不能为纯数字或保留名称 admin、root、test。'
async function load() { accounts.value = await request<Account[]>('/admin/users') }
async function reload() {
  if (busy.value) return
  busy.value = true; listFailed.value = false
  try { await load() } catch (e) {
    if (disposed || e instanceof ApiError && e.status === 401) return
    listFailed.value = true
    showRequestFailure(e, '账号列表暂时无法读取，请重新打开账号管理。')
  }
  finally { busy.value = false }
}
async function action(fn: () => Promise<void>, actionName: string, success: string) {
  if (busy.value) return
  busy.value = true; error.value = ''; listFailed.value = false
  try {
    try { await fn() }
    catch (e) {
      if (disposed || e instanceof ApiError && e.status === 401) return
      const detail = e instanceof ApiError && e.status >= 400 && e.status < 500 ? e.message : ''
      const message = e instanceof ApiError && (e.status === 0 || e.status >= 500) ? `${actionName}结果未确认，请刷新后检查，勿重复提交。` : `${actionName}失败${detail ? `：${detail}` : '，请重试。'}`
      showRequestFailure(e, message, e instanceof ApiError && (e.status === 0 || e.status >= 500) ? 'warning' : 'error')
      return
    }
    if (disposed) return
    try { await load() }
    catch (e) {
      if (disposed || e instanceof ApiError && e.status === 401) return
      listFailed.value = true
      showRequestFailure(e, `${success}，列表未能刷新，请重新打开账号管理。`, 'warning')
      return
    }
    if (!disposed) AppMessage('success', success)
  }
  finally { busy.value = false }
}
function clearUsernameError() {
  usernameErrorMessage?.close()
  usernameErrorMessage = undefined
  error.value = ''
}
function closeCreate() {
  if (busy.value) return
  creating.value = false
  username.value = ''
  clearUsernameError()
}
function create() {
  if (busy.value) return
  clearUsernameError()
  error.value = validateNewUsername(username.value)
  if (error.value) {
    usernameErrorMessage = AppMessage('error', error.value)
    return
  }
  return action(async () => {
    await request('/admin/users', { method: 'POST', body: JSON.stringify({ username: username.value }) })
    username.value = ''
    creating.value = false
  }, '创建账号', '账号已创建')
}
function confirmAccountAction() {
  const pending = confirmation.value
  if (!pending || busy.value) return
  const { account, kind } = pending
  if (kind === 'reset') {
    return action(async () => {
      await request(`/admin/users/${account.id}/reset-password`, { method: 'POST' })
      confirmation.value = null
    }, '重置密码', '密码已重置为账号名，请登录后修改')
  }
  const active = !account.active
  return action(async () => {
    await request(`/admin/users/${account.id}/active`, { method: 'PUT', body: JSON.stringify({ active }) })
    confirmation.value = null
  }, active ? '启用账号' : '停用账号', active ? '账号已启用' : '账号已停用')
}
onMounted(() => {
  void reload()
})
</script>
<template>
  <AdminPageLayout title="账号管理">
    <template #title>账号管理</template>
    <section class="account-list" role="region" aria-label="账号列表">
      <div class="account-toolbar">
        <div class="account-search" role="search" aria-label="账号搜索">
          <AppInput v-model="accountKeyword" aria-label="搜索账号" type="search" size="large" placeholder="搜索账号"
            :disabled="busy" clearable @update:model-value="page = 1">
            <template #prefix><AppIcon name="search" /></template>
          </AppInput>
        </div>
        <AppButton appearance="primary" native-type="button" :disabled="busy" @click="error = ''; creating = true">
          <template #icon><AppIcon name="plus" /></template>{{ createAccountLabel }}
        </AppButton>
      </div>
      <AppTable appearance="workstation" :data="visibleAccounts" row-key="id" :loading="busy" :filtered="!!searchKeyword"
        pagination :page="page" :page-size="pageSize" :total="filteredAccounts.length" @update:page="page = $event" @update:page-size="pageSize = $event; page = 1">
        <ElTableColumn prop="username" label="账号" min-width="240" />
        <ElTableColumn label="角色" min-width="240"><template #default="{ row }">{{ roleLabels[row.role as Account['role']] }}</template></ElTableColumn>
        <ElTableColumn label="状态" min-width="240">
          <template #default="{ row }">
            <ElTag class="account-status" :type="row.active ? 'success' : 'info'" disable-transitions>
              {{ row.active ? '已启用' : '已停用' }}
            </ElTag>
          </template>
        </ElTableColumn>
        <ElTableColumn label="操作" class-name="table-actions" min-width="240">
          <template #default="{ row }">
            <span class="table-row-actions">
              <template v-if="row.role === 'doctor'">
                <AppButton native-type="button" link type="primary" :disabled="busy" @click="confirmation = { kind: 'reset', account: row as Account }">
                  重置密码
                </AppButton>
                <AppButton native-type="button" link type="primary" :disabled="busy" @click="confirmation = { kind: 'active', account: row as Account }">
                  {{ row.active ? '停用' : '启用' }}
                </AppButton>
              </template>
              <AppButton v-else-if="row.id === currentUser?.id" native-type="button" link type="primary" :disabled="busy" @click="error = ''; changingAdmin = true">
                修改密码
              </AppButton>
            </span>
          </template>
        </ElTableColumn>
        <template v-if="listFailed" #empty><span /></template>
      </AppTable>
    </section>
    <AppDialog v-if="adminChangeSuccess" class="admin-action-surface" title="修改成功" @close="router.replace('/login')">
      <template #content><p>密码修改成功，请重新登录</p></template>
      <template #footer><AppButton native-type="button" class="client-button accent" @click="router.replace('/login')">确定</AppButton></template>
    </AppDialog>
    <AppDialog v-if="changingAdmin" class="admin-action-surface" title="修改管理员密码" :busy="busy" @close="closeAdminChange">
      <template #content><ElForm label-position="top" id="admin-password-form" class="account-create" @submit.prevent="changeAdminPassword">
        <ElFormItem label="当前密码" for="admin-current"><AppInput id="admin-current" v-model="currentPassword" type="password" autocomplete="current-password" /></ElFormItem>
        <ElFormItem label="新密码" for="admin-new"><AppInput id="admin-new" v-model="adminPassword" type="password" autocomplete="new-password" placeholder="8–32 位，包含字母和数字" /></ElFormItem>
        <ElFormItem label="确认新密码" for="admin-confirm"><AppInput id="admin-confirm" v-model="adminConfirmation" type="password" autocomplete="new-password" /></ElFormItem>
      </ElForm></template>
      <template #footer><AppButton native-type="button" class="client-button" :disabled="busy" @click="closeAdminChange">取消</AppButton><AppButton class="client-button accent" native-type="submit" form="admin-password-form" :disabled="busy">确认修改</AppButton></template>
    </AppDialog>
    <AppDialog v-if="creating" class="app-form-dialog" :title="createAccountLabel" :busy="busy" @close="closeCreate">
      <template #title-extra>
        <ElTooltip :trigger-keys="[]" :content="rules" placement="bottom-start" popper-class="account-rules-tooltip" :show-after="0">
          <AppButton native-type="button" class="icon-button" aria-label="账号规则"><AppIcon name="help" /></AppButton>
        </ElTooltip>
      </template>
      <template #content>
        <ElForm id="doctor-create-form" label-position="top" novalidate :aria-busy="busy" :disabled="busy" @submit.prevent="create">
          <ElFormItem label="账号" for="doctor-name" required :validate-status="error ? 'error' : ''" :show-message="false">
            <AppInput id="doctor-name" aria-label="账号" v-model="username" placeholder="请输入账号" maxlength="64" required
              autocomplete="off" aria-describedby="doctor-create-hint" :aria-invalid="!!error" @input="clearUsernameError" />
          </ElFormItem>
          <p id="doctor-create-hint" class="account-initial-password-note">初始密码为账号名，首次登录时需修改。</p>
        </ElForm>
      </template>
      <template #footer>
        <AppButton class="client-button" native-type="button" :disabled="busy" @click="closeCreate">取消</AppButton>
        <AppButton class="client-button accent" native-type="submit" form="doctor-create-form" :disabled="busy">新建</AppButton>
      </template>
    </AppDialog>
    <AppDialog v-if="confirmationCopy" class="admin-action-surface" :title="confirmationCopy.title" :message="confirmationCopy.message"
      :width="400" :height="200" :busy="busy" @close="confirmation = null">
      <template #footer>
        <AppButton native-type="button" class="client-button" :disabled="busy" @click="confirmation = null">取消</AppButton>
        <AppButton native-type="button" class="client-button" :class="confirmationCopy.danger ? 'danger' : 'accent'"
          :type="confirmationCopy.danger ? 'danger' : 'primary'" :disabled="busy" @click="confirmAccountAction">
          {{ confirmationCopy.button }}
        </AppButton>
      </template>
    </AppDialog>
  </AdminPageLayout>
</template>
<style scoped>
.account-initial-password-note { margin-top: var(--eeg-space-8); color: var(--eeg-color-secondary); }
.account-create label { display: flex; flex-direction: column; gap: var(--eeg-space-8); overflow-wrap: anywhere; }
.account-list { display: flex; flex: 1; flex-direction: column; min-height: 0; min-width: 0; }
.account-toolbar { display: flex; flex-wrap: wrap; flex-shrink: 0; align-items: center; gap: var(--eeg-space-8); padding-bottom: var(--eeg-space-section); }
.account-toolbar .app-button--primary { margin-inline-start: auto; }
.account-search { width: var(--eeg-layout-mastergo-search); max-width: 100%; }
.account-search :deep(.el-input__wrapper:not(:hover, .is-focus)) { box-shadow: none; }
.account-search :deep(.app-icon) { width: var(--eeg-icon-small); height: var(--eeg-icon-small); color: var(--eeg-color-text-strong); }
.account-search :deep(input::-webkit-search-cancel-button) { display: none; }
.account-status.el-tag {
  width: 54px;
  height: var(--eeg-space-24);
  border: 0;
  border-radius: var(--eeg-radius-icon);
  padding: calc(var(--eeg-space-4) / 2) calc(var(--eeg-space-12) / 2);
  font-family: "Microsoft YaHei UI", var(--eeg-font-family);
  font-size: var(--eeg-font-body-size);
  line-height: var(--eeg-font-caption-line);
}
.account-status.el-tag--success { --el-tag-bg-color: var(--eeg-color-success-bg); --el-tag-text-color: var(--eeg-color-success); }
.account-status.el-tag--info { --el-tag-bg-color: var(--eeg-color-info-bg); --el-tag-text-color: var(--eeg-color-secondary); }
.account-status :deep(.el-tag__content) { font-weight: 400; }
.account-create { display: flex; flex-direction: column; gap: var(--eeg-space-8); }
</style>
