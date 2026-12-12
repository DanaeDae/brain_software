<script setup lang="ts">
import { computed, onMounted, onScopeDispose, ref, shallowRef } from 'vue'
import { ElSkeleton } from 'element-plus'
import { acquisitionApi } from '../../../../api/acquisition'
import { showRequestFailure } from '../../../../app/requestFeedback'
import type { ChannelInputState, ChannelInputType } from '../../../../types/acquisition'
import AppButton from '../../../common/AppButton.vue'
import AppDialog from '../../../common/AppDialog.vue'
import { AppMessage } from '../../../common/AppMessage'
import AppSelect from '../../../common/AppSelect.vue'

const props = defineProps<{ sessionId: string }>()
const emit = defineEmits<{ close: [] }>()

const options = [{ value: 'normal', label: 'Normal' }, { value: 'test', label: 'Test' }]
const controller = new AbortController()
const applied = shallowRef<ChannelInputState>()
const draft = ref<ChannelInputType[]>([])
const loading = ref(true)
const sending = ref(false)
const canSend = computed(() => {
  const state = applied.value
  return !!state && !sending.value && (!state.confirmed
    || draft.value.some((value, index) => value !== state.input_types[index]))
})

async function load() {
  loading.value = true
  try {
    const state = await acquisitionApi.readChannelInputs(props.sessionId, controller.signal)
    applied.value = state
    draft.value = [...state.input_types]
    if (!state.confirmed) AppMessage('warning', '上次发送结果未确认，请核对设置后重新发送。')
  } catch (cause) {
    if (!controller.signal.aborted) showRequestFailure(cause, cause instanceof Error ? cause.message : '无法读取硬件设置，请重新打开设置。')
  } finally {
    loading.value = false
  }
}

async function send() {
  if (!canSend.value) return
  sending.value = true
  try {
    await acquisitionApi.sendChannelInputs(props.sessionId, draft.value, controller.signal)
    if (!controller.signal.aborted) {
      AppMessage('success', '硬件设置已发送')
      emit('close')
    }
  } catch (cause) {
    if (applied.value) applied.value = { ...applied.value, confirmed: false }
    if (!controller.signal.aborted) showRequestFailure(cause, cause instanceof Error ? cause.message : '硬件设置未确认，请核对后再发送。')
  } finally {
    sending.value = false
  }
}

onMounted(load)
onScopeDispose(() => controller.abort())
</script>

<template>
  <AppDialog title="硬件设置" width="var(--eeg-dialog-large)" :busy="sending" @close="emit('close')">
    <template #content>
      <div class="channel-input-settings" :aria-busy="loading || sending">
        <p v-if="applied" class="channel-input-help">继续采集后，设为 Test 的通道会记录硬件测试信号。</p>
        <ElSkeleton v-if="loading" :rows="3" />
        <fieldset v-else-if="applied" class="channel-input-group">
          <legend>Input Type</legend>
          <div class="channel-input-grid">
            <div v-for="(_, index) in draft" :key="index" class="channel-input-row">
              <label :for="`channel-input-${index}`">通道 {{ index + 1 }}</label>
              <AppSelect :id="`channel-input-${index}`" v-model="draft[index]"
                :aria-label="`通道 ${index + 1} Input Type`" :options="options" :disabled="sending" />
            </div>
          </div>
        </fieldset>
      </div>
    </template>
    <template #footer>
      <AppButton :disabled="sending" @click="emit('close')">取消</AppButton>
      <AppButton v-if="applied || loading" class="accent" type="primary" :loading="sending" :disabled="!canSend" @click="send">发送</AppButton>
    </template>
  </AppDialog>
</template>

<style scoped>
.channel-input-settings {
  display: grid;
  gap: var(--eeg-space-16);
  padding-inline: var(--eeg-space-4);
}
.channel-input-help {
  margin: 0;
  color: var(--eeg-color-text-muted);
  font-size: var(--eeg-font-body-size);
  line-height: var(--eeg-font-body-line);
}
.channel-input-group { border: 0; margin: 0; padding: 0; min-width: 0; }
.channel-input-group legend { padding: 0; margin-bottom: var(--eeg-space-12); font-weight: 600; }
.channel-input-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, calc(var(--eeg-space-112) * 2)), 1fr));
  gap: var(--eeg-space-12) var(--eeg-space-24);
}
.channel-input-row {
  display: grid;
  grid-template-columns: var(--eeg-space-64) minmax(0, 1fr);
  align-items: center;
  gap: var(--eeg-space-8);
}
</style>
