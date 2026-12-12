<script setup lang="ts">
import AdminPageLayout from '../layouts/AdminPageLayout.vue'
import AppInput from '../components/common/AppInput.vue'
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { ElSwitch } from 'element-plus'
import 'element-plus/es/components/switch/style/css'
import { ApiError, getSessionGeneration, isSessionGenerationCurrent } from '../api/client'
import { showRequestFailure } from '../app/requestFeedback'
import { integrationApi, type IntegrationClient, type IntegrationConfig, type IntegrationDocumentation } from '../api/integration'
import AppDialog from '../components/common/AppDialog.vue'
import AppIcon from '../components/common/AppIcon.vue'
import AppButton from '../components/common/AppButton.vue'
import AppTable from '../components/common/AppTable.vue'
import { AppMessage } from '../components/common/AppMessage'

const helpOpen = ref(false)
const helpDocument = ref<IntegrationDocumentation | null>(null)
const helpLoading = ref(false), exportFormat = ref('')
async function openHelp() {
  helpOpen.value = true
  helpLoading.value = true
  helpDocument.value = null
  try { const result = await integrationApi.documentation(); if (alive) helpDocument.value = result }
  catch (cause) {
    if (alive && helpOpen.value) {
      showRequestFailure(cause, '接口说明暂时无法读取，请重新打开帮助。')
      helpOpen.value = false
    }
  }
  finally { helpLoading.value = false }
}
async function exportHelp(format: 'docx' | 'pdf') {
  if (exportFormat.value) return
  exportFormat.value = format
  const requestSession = getSessionGeneration()
  try {
    const response = await fetch(`/api/admin/integration/documentation/file?format=${format}`, {
      credentials: 'same-origin', cache: 'no-store', signal: AbortSignal.timeout(30000),
    })
    if (response.status === 401) {
      if (alive && helpOpen.value && isSessionGenerationCurrent(requestSession)) window.dispatchEvent(new Event('eeg:session-expired'))
      return
    }
    if (!response.ok) throw new Error('download failed')
    const blob = await response.blob()
    if (!alive || !helpOpen.value || !isSessionGenerationCurrent(requestSession)) return
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url; link.download = `eeg-integration-v1.${format}`
    document.body.appendChild(link); link.click(); link.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
    if (alive && helpOpen.value) AppMessage('info', '已发起下载，请查看浏览器下载列表')
  } catch {
    if (alive && helpOpen.value && isSessionGenerationCurrent(requestSession)) AppMessage('error', '文档导出失败，请重试。')
  }
  finally { exportFormat.value = '' }
}

const config = ref<IntegrationConfig | null>(null), clients = ref<IntegrationClient[]>([])
const listenerError = computed(() => {
  if (config.value?.error === 'tls_unavailable') return '接口启动失败，请联系管理员检查 HTTPS 证书和私钥。'
  if (config.value?.error === 'listener_address_invalid') return '接口启动失败，请联系管理员检查对接地址。'
  return '接口启动失败，请检查端口占用后重试。'
})
const loading = ref(false), busy = ref(false), configFailed = ref(false), listFailed = ref(false)
const page = ref(1), pageSize = ref(20)
const visibleClients = computed(() => clients.value.slice((page.value - 1) * pageSize.value, page.value * pageSize.value))
const editing = ref(false), editId = ref<number | null>(null), name = ref(''), expiresAt = ref<Date | null>(null)
const uncertain = ref(false), secret = ref('')
type Confirmation = { kind: 'stop' } | { kind: 'active' | 'rotate'; client: IntegrationClient }
const confirmation = ref<Confirmation | null>(null)
const confirmationTitle = computed(() => confirmation.value?.kind === 'stop' ? '关闭三方接口' : confirmation.value?.kind === 'rotate' ? '重新生成 Token' : '停用应用')
const confirmationAction = computed(() => confirmation.value?.kind === 'stop' ? '确认关闭' : confirmation.value?.kind === 'rotate' ? '确认重新生成' : '确认停用')
const narrowQuery = window.matchMedia('(max-width: 640px)')
const narrow = ref(narrowQuery.matches)
function updateNarrow(event: MediaQueryListEvent) { narrow.value = event.matches }
narrowQuery.addEventListener('change', updateNarrow)
let alive = true
onUnmounted(() => { alive = false; secret.value = ''; narrowQuery.removeEventListener('change', updateNarrow) })
function formatTime(value: number | null, empty = '—') { return value === null ? empty : new Date(value * 1000).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai', hour12: false }) }
async function loadConfig() {
  configFailed.value = false
  try {
    const result = await integrationApi.config()
    if (!alive) return
    config.value = result
    if (result.status === 'error') AppMessage('error', listenerError.value)
  } catch (cause) {
    if (alive) {
      configFailed.value = true
      showRequestFailure(cause, '接口状态暂时无法读取，请重新打开三方对接管理。')
    }
  }
}
async function loadClients(completedAction?: string): Promise<boolean> {
  listFailed.value = false
  try {
    const result = await integrationApi.clients()
    if (!alive) return false
    clients.value = result; page.value = Math.min(page.value, Math.max(1, Math.ceil(result.length / pageSize.value)))
    return true
  } catch (cause) {
    if (alive) {
      listFailed.value = true
      const message = completedAction
        ? `${completedAction}，列表未能刷新，请重新打开三方对接管理。`
        : '应用列表暂时无法读取，请重新打开三方对接管理。'
      showRequestFailure(cause, message, completedAction ? 'warning' : 'error')
    }
    return false
  }
}
async function reload() {
  if (loading.value || busy.value) return
  loading.value = true
  await Promise.all([loadConfig(), loadClients()])
  loading.value = false
}
onMounted(reload)
function mutationError(error: unknown, action: string) {
  if (error instanceof ApiError && error.status === 401) return
  uncertain.value = error instanceof ApiError && (error.status === 0 || error.status >= 500)
  const message = uncertain.value ? `${action}结果未确认，请重新打开三方对接管理后检查，勿重复提交。` : `${action}失败，请检查输入后再操作。`
  showRequestFailure(error, message, uncertain.value ? 'warning' : 'error')
}
async function changeEnabled(enabled: boolean) {
  if (busy.value || loading.value) return
  if (!enabled) { confirmation.value = { kind: 'stop' }; uncertain.value = false; return }
  await saveEnabled(true)
}
async function saveEnabled(enabled: boolean) {
  busy.value = true
  try {
    const result = await integrationApi.setEnabled(enabled)
    if (!alive) return
    config.value = result; confirmation.value = null; configFailed.value = false
    AppMessage(result.status === 'error' ? 'error' : 'success', result.status === 'error' ? listenerError.value : enabled ? '三方接口已开启' : '三方接口已关闭')
  } catch (error) { if (alive) { mutationError(error, enabled ? '开启接口' : '关闭接口'); configFailed.value = true } }
  finally { busy.value = false }
}
function openEditor(client?: IntegrationClient) {
  editing.value = true; editId.value = client?.id ?? null; name.value = client?.name ?? ''
  expiresAt.value = client?.expires_at ? new Date(client.expires_at * 1000) : null
  uncertain.value = false
}
function closeEditor() { if (busy.value) return; editing.value = false; editId.value = null; name.value = ''; expiresAt.value = null; uncertain.value = false }
async function saveClient() {
  if (busy.value || uncertain.value) return
  if (!name.value.trim()) { AppMessage('error', '请输入应用名称。'); return }
  if (expiresAt.value && (!Number.isFinite(expiresAt.value.getTime()) || expiresAt.value.getTime() <= Date.now())) { AppMessage('error', '过期时间须晚于当前时间。'); return }
  const input = { name: name.value.trim(), expires_at: expiresAt.value ? Math.floor(expiresAt.value.getTime() / 1000) : null }
  busy.value = true
  try {
    if (editId.value === null) {
      const result = await integrationApi.create(input)
      if (!alive) return
      secret.value = result.token
    } else { await integrationApi.edit(editId.value, input); if (!alive) return }
    editing.value = false; name.value = ''; expiresAt.value = null
    const updated = editId.value !== null
    const refreshed = await loadClients(updated ? '应用信息已更新' : '应用已创建')
    if (alive && refreshed && updated) AppMessage('success', '应用信息已更新')
  } catch (error) { if (alive) mutationError(error, editId.value === null ? '创建应用' : '修改应用') }
  finally { busy.value = false }
}
function ask(kind: 'active' | 'rotate', client: IntegrationClient) { confirmation.value = { kind, client }; uncertain.value = false }
function closeConfirmation() { if (busy.value) return; confirmation.value = null; uncertain.value = false }
async function setActive(client: IntegrationClient) {
  if (busy.value) return
  busy.value = true
  try {
    await integrationApi.setActive(client.id, !client.active)
    if (!alive) return
    confirmation.value = null
    const action = client.active ? '应用已停用' : '应用已启用'
    const refreshed = await loadClients(action)
    if (alive && refreshed) AppMessage('success', action)
  }
  catch (error) { if (alive) mutationError(error, client.active ? '停用应用' : '启用应用') }
  finally { busy.value = false }
}
async function confirm() {
  if (busy.value || uncertain.value || !confirmation.value) return
  const action = confirmation.value
  if (action.kind === 'stop') return saveEnabled(false)
  if (action.kind === 'active') return setActive(action.client)
  busy.value = true
  try {
    const result = await integrationApi.rotate(action.client.id)
    if (!alive) return
    confirmation.value = null; secret.value = result.token
    await loadClients('Token 已重新生成')
  } catch (error) { if (alive) mutationError(error, '重新生成 Token') }
  finally { busy.value = false }
}
async function copy(value: string) {
  try { await navigator.clipboard.writeText(value); if (alive) AppMessage('success', '已复制') }
  catch { if (alive) AppMessage('error', '复制失败，请选择内容后手动复制。') }
}
</script>

<template>
  <AdminPageLayout title="三方对接管理">
    <section class="client-pane integration-service" aria-labelledby="integration-service-title" :aria-busy="loading">
      <div class="admin-records-heading integration-section-heading">
        <h2 id="integration-service-title" class="app-section-title">
          三方接口
          <ElTooltip :trigger-keys="[]" content="三方接口调用帮助" placement="bottom" popper-class="button-tooltip" :show-after="0">
            <AppButton native-type="button" text class="integration-help-button" aria-label="三方接口调用帮助" @click="openHelp">
              <AppIcon name="help" />
            </AppButton>
          </ElTooltip>
        </h2>
        <ElSwitch :model-value="config?.enabled ?? false" aria-label="开启三方接口"
          :disabled="loading || busy || !config || configFailed" @change="changeEnabled($event as boolean)" />
      </div>
      <div class="integration-service-body">
        <template v-if="config && !configFailed">
          <div class="integration-status"><span>接口状态</span><ElTag :type="config.status === 'running' ? 'success' : config.status === 'error' ? 'danger' : 'info'">{{ config.status === 'running' ? '运行中' : config.status === 'error' ? '启动失败' : '已停止' }}</ElTag></div>
          <div class="integration-addresses"><span>接口地址</span><div class="integration-address-list"><div v-for="address in config.addresses" :key="address" class="integration-address"><span class="integration-address-value">{{ address }}</span><AppButton text native-type="button" aria-label="复制地址" @click="copy(address)">复制</AppButton></div><span v-if="!config.addresses.length" class="integration-muted">{{ config.status === 'stopped' ? '开启后显示可用地址' : '暂无可用地址' }}</span></div></div>
        </template><p v-else-if="loading" class="integration-muted">正在读取接口状态…</p>
      </div>
    </section>
    <section class="client-pane integration-clients" aria-labelledby="integration-client-title">
      <div class="admin-records-heading integration-section-heading">
        <h2 id="integration-client-title" class="app-section-title">应用 Token</h2>
        <div class="admin-records-actions">
          <AppButton appearance="primary" native-type="button" :disabled="loading || busy" @click="openEditor()">
            <template #icon><AppIcon name="plus" /></template>新建应用
          </AppButton>
        </div>
      </div>
      <AppTable appearance="workstation" :data="visibleClients" row-key="id" :loading="loading" pagination :page="page" :page-size="pageSize" :total="clients.length" :disabled="busy" @update:page="page = $event" @update:page-size="pageSize = $event; page = 1">
        <template v-if="listFailed" #empty><span /></template>
        <ElTableColumn label="应用名称" min-width="144" prop="name" show-overflow-tooltip />
        <ElTableColumn label="Token 标识" min-width="136" prop="token_hint" />
        <ElTableColumn label="状态" width="88"><template #default="{ row }">{{ row.active ? '启用' : '停用' }}</template></ElTableColumn>
        <ElTableColumn label="创建时间" min-width="180"><template #default="{ row }">{{ formatTime(row.created_at) }}</template></ElTableColumn>
        <ElTableColumn label="最后使用" min-width="180"><template #default="{ row }">{{ formatTime(row.last_used_at, '尚未使用') }}</template></ElTableColumn>
        <ElTableColumn label="过期时间" min-width="180"><template #default="{ row }">{{ formatTime(row.expires_at, '不过期') }}</template></ElTableColumn>
        <ElTableColumn label="操作" class-name="table-actions" width="252" :fixed="narrow ? false : 'right'"><template #default="{ row }"><AppButton text native-type="button" class="table-action" :disabled="busy" @click="openEditor(row as IntegrationClient)">编辑</AppButton><AppButton text native-type="button" class="table-action" :class="row.active ? 'danger-subtle' : 'integration-enable'" :disabled="busy" @click="row.active ? ask('active', row as IntegrationClient) : setActive(row as IntegrationClient)">{{ row.active ? '停用' : '启用' }}</AppButton><AppButton text native-type="button" class="table-action" :disabled="busy" @click="ask('rotate', row as IntegrationClient)">重新生成 Token</AppButton></template></ElTableColumn>
      </AppTable>
    </section>
    <AppDialog v-if="helpOpen" class="admin-action-surface" title="三方接口调用帮助" wide @close="helpOpen = false">
      <template #content><div class="integration-help" :aria-busy="helpLoading">
        <p v-if="helpLoading">正在读取接口说明…</p>
        <template v-else-if="helpDocument">
          <section><h3>{{ helpDocument.title }}</h3><p>{{ helpDocument.summary }}</p>
            <p class="integration-muted">接口版本：{{ helpDocument.version }} · 文档日期：{{ helpDocument.date }}</p>
            <p>接口地址：<code>{{ helpDocument.method }} {{ helpDocument.base_url }}{{ helpDocument.path }}</code></p>
            <p v-for="note in helpDocument.notes" :key="note">{{ note }}</p>
          </section>
          <section><h3>请求参数</h3><ElDescriptions :column="1" border>
            <ElDescriptionsItem v-for="parameter in helpDocument.parameters" :key="parameter.name" :label="parameter.name">
              {{ parameter.location }}，必填：{{ parameter.required }}。{{ parameter.description }}
            </ElDescriptionsItem>
          </ElDescriptions></section>
          <section><h3>成功响应</h3><ElDescriptions :column="1" border>
            <ElDescriptionsItem v-for="item in helpDocument.response" :key="item.name" :label="item.name">{{ item.description }}</ElDescriptionsItem>
          </ElDescriptions></section>
          <section v-for="example in helpDocument.examples" :key="example.language">
            <div class="integration-help-example-heading"><h3>{{ example.language }} 调用示例</h3><AppButton native-type="button" class="client-button" @click="copy(example.code)">复制 {{ example.language }} 示例</AppButton></div>
            <p>{{ example.instructions }}</p><pre tabindex="0" :aria-label="`${example.language} 调用示例`"><code>{{ example.code }}</code></pre>
          </section>
          <section><h3>常见情况</h3><ElDescriptions :column="1" border>
            <ElDescriptionsItem v-for="item in helpDocument.errors" :key="item.name" :label="item.name">{{ item.description }}</ElDescriptionsItem>
          </ElDescriptions><p>失败响应示例：</p><pre><code>{{ helpDocument.error_example }}</code></pre></section>
        </template>
      </div></template>
      <template #footer>
        <AppButton native-type="button" class="client-button" :disabled="helpLoading || !helpDocument || !!exportFormat" @click="exportHelp('docx')">{{ exportFormat === 'docx' ? '正在导出…' : '导出 Word' }}</AppButton>
        <AppButton native-type="button" class="client-button" :disabled="helpLoading || !helpDocument || !!exportFormat" @click="exportHelp('pdf')">{{ exportFormat === 'pdf' ? '正在导出…' : '导出 PDF' }}</AppButton>
        <AppButton native-type="button" class="client-button accent" @click="helpOpen = false">关闭帮助</AppButton>
      </template>
    </AppDialog>
    <AppDialog v-if="editing" class="admin-action-surface" :title="editId === null ? '新建应用' : '编辑应用'" :busy="busy" @close="closeEditor">
      <template #content><ElForm id="integration-client-form" label-position="top" :disabled="busy || uncertain" @submit.prevent="saveClient">
        <ElFormItem label="应用名称" for="integration-name"><AppInput id="integration-name" v-model="name" maxlength="128" /></ElFormItem>
        <ElFormItem label="过期时间（可选）" for="integration-expiry"><ElDatePicker id="integration-expiry" v-model="expiresAt" class="app-input app-field-focus" type="datetime" size="large" placeholder="留空表示不过期" format="YYYY-MM-DD HH:mm:ss" /></ElFormItem>

      </ElForm></template>
      <template #footer><AppButton native-type="button" class="client-button" :disabled="busy" @click="closeEditor">取消</AppButton><AppButton native-type="submit" form="integration-client-form" class="client-button accent" :disabled="busy || uncertain">{{ editId === null ? '创建应用' : '保存修改' }}</AppButton></template>
    </AppDialog>
    <AppDialog v-if="confirmation" class="admin-action-surface" :title="confirmationTitle" :busy="busy" @close="closeConfirmation">
      <template #content><div class="integration-confirm-body"><p v-if="confirmation.kind === 'stop'">关闭后，所有应用将无法继续访问检查或下载文件。</p><p v-else-if="confirmation.kind === 'rotate'">重新生成“{{ confirmation.client.name }}”的 Token 后，旧 Token 和已有导出任务立即失效。请同步更新对接应用。</p><p v-else>停用“{{ confirmation.client.name }}”后，该应用将无法继续访问，已有导出任务立即失效。</p></div></template>
      <template #footer><AppButton native-type="button" class="client-button" :disabled="busy" @click="closeConfirmation">取消</AppButton><AppButton native-type="button" type="danger" class="client-button danger" :disabled="busy || uncertain" @click="confirm">{{ confirmationAction }}</AppButton></template>
    </AppDialog>
    <AppDialog v-if="secret" class="admin-action-surface" title="保存应用 Token" @close="secret = ''">
      <template #content><div class="integration-secret-body"><p>Token 仅显示一次，请立即复制并妥善保存。关闭后无法再次查看。</p><AppInput :model-value="secret" type="textarea" :rows="4" readonly aria-label="应用 Token" /><AppButton native-type="button" class="client-button" @click="copy(secret)">复制 Token</AppButton></div></template>
      <template #footer><AppButton native-type="button" class="client-button accent" @click="secret = ''">已妥善保存</AppButton></template>
    </AppDialog>
  </AdminPageLayout>
</template>

<style scoped>
.integration-section-heading { flex-shrink: 0; min-height: var(--eeg-panel-header); padding: var(--eeg-space-8) var(--eeg-space-panel); }
.integration-service { flex: none; }
.integration-service > .integration-section-heading { justify-content: flex-start; }
.integration-service-body { padding: var(--eeg-space-panel); display: flex; flex-direction: column; gap: var(--eeg-space-16); }
.integration-status, .integration-addresses { display: flex; align-items: center; gap: var(--eeg-space-16); }
.integration-addresses, .integration-address { align-items: baseline; }
.integration-status > span:first-child, .integration-addresses > span:first-child { flex-shrink: 0; }
.integration-address-list { min-width: 0; display: flex; flex-direction: column; gap: var(--eeg-space-8); }
.integration-address { display: flex; gap: var(--eeg-space-8); }
.integration-address-value { overflow-wrap: anywhere; user-select: text; }
.integration-muted { color: var(--eeg-color-secondary); }
.integration-clients { flex: 1; min-height: 360px; }
.integration-clients :deep(.integration-enable:not(:disabled)) { color: var(--eeg-color-success); }
.integration-confirm-body, .integration-secret-body { display: flex; flex-direction: column; gap: var(--eeg-space-16); }
.integration-secret-body > .el-button { align-self: flex-start; }
:deep(.el-date-editor.el-input) { width: 100%; }
:deep(.el-tag) { font-size: var(--eeg-font-body-size); }
.integration-help-button.el-button { padding: 0; width: var(--eeg-control-height); height: var(--eeg-control-height); min-height: 0; color: var(--eeg-color-secondary); }
.integration-help, .integration-help section { display: flex; flex-direction: column; gap: var(--eeg-space-16); min-width: 0; }
.integration-help { gap: var(--eeg-space-section); }
.integration-help h3 { margin: 0; font-size: var(--eeg-font-section-size); line-height: var(--eeg-font-section-line); }
.integration-help ol { margin: 0; padding-left: var(--eeg-space-24); display: flex; flex-direction: column; gap: var(--eeg-space-12); }
.integration-help p, .integration-help li, .integration-help code { overflow-wrap: anywhere; }
.integration-help pre { margin: 0; padding: var(--eeg-space-panel); border-radius: var(--eeg-radius-panel); background: var(--eeg-color-subtle); font-size: var(--eeg-font-body-size); line-height: var(--eeg-font-body-line); white-space: pre; overflow: auto; max-width: 100%; }
.integration-help-example-heading { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: var(--eeg-space-8); }
@media (max-width: 640px) {
  .integration-status { align-items: flex-start; }
  .integration-status, .integration-addresses { flex-wrap: wrap; gap: var(--eeg-space-8); }
  .integration-address { flex-wrap: wrap; }
}
</style>
