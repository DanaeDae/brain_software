<script setup lang="ts">
import { onMounted, onUnmounted, ref, shallowRef } from 'vue'
import { ApiError } from '../../../api/client'
import { showRequestFailure } from '../../../app/requestFeedback'
import { getAcquisitionBox, readAcquisitionBoxDiagnostic, type AcquisitionBoxDiagnostic } from '../../../api/settings'
import { AppMessage } from '../../common/AppMessage'
import AppTable from '../../common/AppTable.vue'

const props = defineProps<{ disabled: boolean }>()
const hasDevice = ref<boolean | null>(null)
const pairingRequest = new AbortController()
const running = ref<AcquisitionBoxDiagnostic | null>(null)
const pending = shallowRef<AbortController | null>(null)
type Method = 'GET' | 'POST'
interface Endpoint {
  method: Method
  path: string
  label: string
  usage: string
  operation: AcquisitionBoxDiagnostic
  command?: 'V' | 'K'
}

const reads = ([
  ['overview', 'GET', '/all', '读取设备概况', '设备概况（版本、通道数、采样率、增益）'],
  ['battery', 'GET', '/battery', '读取电量', '电池电压、电量、充电状态和温度'],
  ['board', 'GET', '/board', '读取板卡和增益', '板型与增益'],
  ['version', 'POST', '/command', '读取固件版本', '读取固件版本（命令 V）', 'V'],
  ['registers', 'POST', '/command', '回读寄存器', '停流时回读各芯片寄存器（命令 K）', 'K'],
  ['device_log', 'GET', '/log', '读取设备日志', '读取设备日志尾部'],
  ['tcp_status', 'GET', '/tcp', '读取 TCP 状态', '查看数据通道连接与配置'],
  ['firmware', 'GET', '/', '读取固件标识', '存活探测和固件标识'],
  ['description', 'GET', '/description.xml', '读取设备描述', '读取 SSDP 设备描述'],
  ['wifi', 'GET', '/wifi', '读取 Wi-Fi 状态', '设备概况兼容接口'],
] satisfies [AcquisitionBoxDiagnostic, Method, string, string, string, Endpoint['command']?][])
  .map(([operation, method, path, label, usage, command]) => ({ operation, method, path, label, usage, command }))

function describeEndpoint(row: Endpoint) {
  return row.command ? `${row.method} ${row.path} (${row.command})` : `${row.method} ${row.path}`
}

async function runRead(row: Endpoint) {
  const { operation, label, method, path, command } = row
  if (!hasDevice.value || props.disabled || pending.value) return
  const request = { endpoint: describeEndpoint(row), method, path, command }
  const controller = new AbortController()
  pending.value = controller
  running.value = operation
  try {
    const result = await readAcquisitionBoxDiagnostic(operation, controller.signal)
    if (controller.signal.aborted) return
    console.info(`[采集盒调试] ${label}`, { ...request, ...result })
    AppMessage('success', '诊断结果已输出到 Console')
  } catch (error) {
    if (controller.signal.aborted || error instanceof ApiError && error.status === 401) return
    const message = error instanceof Error ? error.message : '采集盒诊断失败。'
    console.error(`[采集盒调试] ${label}`, { ...request, error: message, status: error instanceof ApiError ? error.status : null })
    showRequestFailure(error, message)
  } finally {
    if (pending.value === controller) { pending.value = null; running.value = null }
  }
}

onMounted(async () => {
  try {
    const settings = await getAcquisitionBox({ signal: pairingRequest.signal })
    if (!pairingRequest.signal.aborted) hasDevice.value = settings.paired_device_id !== null
  } catch (error) {
    if (pairingRequest.signal.aborted || error instanceof ApiError && error.status === 401) return
    showRequestFailure(error, '采集盒配对信息读取失败。')
  }
})
onUnmounted(() => {
  pairingRequest.abort()
  pending.value?.abort()
})
</script>

<template>
  <section class="diagnostic-tables" aria-label="采集盒调试">
    <section aria-label="只读诊断">
      <h3>只读诊断</h3>
      <p v-if="hasDevice === false" class="diagnostic-hint">请先连接采集盒。</p>
      <AppTable :data="reads" row-key="label" border>
        <ElTableColumn prop="method" label="方法" width="76" />
        <ElTableColumn label="路径" width="180">
          <template #default="{ row }"><code class="diagnostic-path">{{ row.path }}</code></template>
        </ElTableColumn>
        <ElTableColumn prop="usage" label="用途" min-width="260" show-overflow-tooltip />
        <ElTableColumn label="操作" width="92" fixed="right" align="center">
          <template #default="{ row }">
            <ElButton native-type="button" text type="primary"
              :aria-label="row.label" :loading="running === row.operation"
              :disabled="disabled || !hasDevice || running !== null" @click="runRead(row as Endpoint)">执行</ElButton>
          </template>
        </ElTableColumn>
      </AppTable>
    </section>
  </section>
</template>

<style scoped>
.diagnostic-tables { display: grid; gap: var(--eeg-space-16); }
.diagnostic-tables > section { min-width: 0; }
.diagnostic-tables h3 { margin: 0 0 var(--eeg-space-8); font-size: var(--eeg-font-section-size); }
.diagnostic-hint { color: var(--eeg-color-secondary); margin: 0 0 var(--eeg-space-12); }
.diagnostic-path { font-size: var(--eeg-font-body-size); color: var(--eeg-color-text); }
</style>
