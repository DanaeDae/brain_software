<script setup lang="ts">
import AppButton from '../../common/AppButton.vue'
import AppInput from '../../common/AppInput.vue'
import AppSelect from '../../common/AppSelect.vue'
import { randomUUID } from '../../../platform/uuid.js'
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError } from '../../../api/client'
import { showRequestFailure } from '../../../app/requestFeedback'
import { patientsApi } from '../../../api/patients'
import type { PatientDetail, PatientInput } from '../../../types/patients'
import AppDialog from '../../common/AppDialog.vue'
import AppDateInput from '../../common/AppDateInput.vue'
import { today } from './format'

const props = defineProps<{ patient?: PatientDetail }>()
const emit = defineEmits<{ close: []; created: [patient: PatientDetail]; updated: [patient: PatientDetail] }>()
const router = useRouter()
const values = reactive<Omit<PatientInput, 'sex'> & { sex: '' | 'male' | 'female' | 'unknown' }>({
  name: props.patient?.name || '', birth_date: props.patient?.birth_date || '', sex: props.patient?.sex || '',
  disease_type: props.patient?.disease_type || '', onset_date: props.patient?.onset_date || null,
  clinical_notes: props.patient?.clinical_notes || '',
})
const busy = ref(false)
const error = ref('')
const duplicate = ref(false)
const submitted = ref(false)
const idPreview = ref('正在获取…')
const idRequest = new AbortController()
const sexOptions = [{ label: '男', value: 'male' }, { label: '女', value: 'female' }]
let requestKey = '', lastPayload = ''
const maximumDate = today()
const dateValidity = reactive({ birth: true, onset: true })
const characterCount = (value: string) => [...value.trim()].length

onMounted(async () => {
  if (props.patient) return
  try {
    const preview = await patientsApi.nextId(idRequest.signal)
    if (!idRequest.signal.aborted) idPreview.value = preview?.id || '保存后生成'
  } catch {
    if (!idRequest.signal.aborted) idPreview.value = '保存后生成'
  }
})
onBeforeUnmount(() => idRequest.abort())

const fieldErrors = computed(() => ({
  name: !values.name.trim() ? '请输入姓名' : characterCount(values.name) > 64 ? '姓名不能超过64个字符' : '',
  birth: !values.birth_date ? '请选择出生日期' : '',
  sex: !['male', 'female'].includes(values.sex) ? '请选择性别' : '',
  disease: !values.disease_type.trim() ? '请输入疾病类型' : characterCount(values.disease_type) > 20 ? '疾病类型不能超过20个字符' : '',
  onset: !values.onset_date ? '请选择首次发病日期' : '',
  notes: characterCount(values.clinical_notes) > 150 ? '临床诊断意见不能超过150个字符' : '',
}))
function fieldError(key: keyof typeof fieldErrors.value) {
  if (key === 'disease' && characterCount(values.disease_type) > 20) return fieldErrors.value.disease
  if (key === 'notes') return fieldErrors.value.notes
  return submitted.value ? fieldErrors.value[key] : ''
}
function futureDate(date: Date) {
  const value = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
  return value > maximumDate
}

async function save(confirmDuplicate = false) {
  if (busy.value) return
  submitted.value = true
  error.value = ''
  if (!dateValidity.birth || !dateValidity.onset || Object.values(fieldErrors.value).some(Boolean)) return
  if (values.birth_date > maximumDate || (values.onset_date && (values.onset_date < values.birth_date || values.onset_date > maximumDate))) {
    error.value = '请检查日期：出生日期不能晚于今天，首次发病时间应在出生日期至今天之间'; return
  }
  busy.value = true
  try {
    const payload: PatientInput = { ...values, sex: values.sex as 'male' | 'female', name: values.name.trim(),
      disease_type: values.disease_type.trim(), clinical_notes: values.clinical_notes.trim(), onset_date: values.onset_date || null }
    if (props.patient) {
      emit('updated', await patientsApi.update(props.patient.id, payload))
    } else {
      const fingerprint = JSON.stringify(payload)
      if (fingerprint !== lastPayload) { requestKey = randomUUID(); lastPayload = fingerprint }
      emit('created', await patientsApi.create(payload, { requestKey, confirmDuplicate }))
    }
  } catch (reason) {
    if (reason instanceof ApiError && reason.status === 401) { await router.replace('/login'); return }
    if (!props.patient && reason instanceof ApiError && reason.status === 409 && reason.message.includes('同名患者')) { duplicate.value = true; return }
    showRequestFailure(reason, reason instanceof Error ? reason.message : '保存失败，请重试')
  } finally { busy.value = false }
}
</script>

<template>
  <AppDialog :title="patient ? '编辑患者' : '新建患者'" class="app-form-dialog patient-form-dialog" wide :busy="busy" @close="emit('close')">
    <template #content>
      <ElForm id="patient-archive-form" hide-required-asterisk label-position="top" class="patient-form" novalidate
        :aria-busy="busy" :disabled="busy" @submit.prevent="save(false)">
        <div v-if="!patient" class="patient-id-preview">
          <span>ID</span>
          <output aria-label="患者 ID 预览" title="最终 ID 以保存结果为准">{{ idPreview }}</output>
        </div>
        <fieldset class="patient-form-grid" :disabled="busy">
          <ElFormItem v-if="patient" class="full-width" label="ID" for="patient-id">
            <AppInput id="patient-id" :model-value="patient.patient_code || patient.id" readonly />
          </ElFormItem>
          <ElFormItem label="姓名" for="patient-name" required :error="fieldError('name')">
            <template #label><span aria-hidden="true">*</span>姓名</template>
            <AppInput id="patient-name" aria-label="姓名" v-model="values.name" autocomplete="off" placeholder="请输入姓名" required autofocus />
          </ElFormItem>
          <ElFormItem label="出生日期" for="patient-birth" required :error="dateValidity.birth ? fieldError('birth') : ''">
            <template #label><span aria-hidden="true">*</span>出生日期</template>
            <AppDateInput id="patient-birth" aria-label="出生日期" v-model="values.birth_date"
              :disabled-date="futureDate" @validity-change="dateValidity.birth = $event" />
          </ElFormItem>
          <ElFormItem label="性别" for="patient-sex" required :error="fieldError('sex')">
            <template #label><span aria-hidden="true">*</span>性别</template>
            <AppSelect id="patient-sex" v-model="values.sex" :options="sexOptions" aria-label="性别" placeholder="请选择性别" />
          </ElFormItem>
          <ElFormItem label="疾病类型" for="patient-disease" required :error="fieldError('disease')">
            <template #label><span aria-hidden="true">*</span>疾病类型</template>
            <AppInput id="patient-disease" aria-label="疾病类型" v-model="values.disease_type" placeholder="请输入疾病类型, 最多20个字符">
              <template #suffix><span class="patient-field-count">{{ [...values.disease_type].length }}/20</span></template>
            </AppInput>
          </ElFormItem>
          <ElFormItem label="首次发病日期" for="patient-onset" required :error="dateValidity.onset ? fieldError('onset') : ''">
            <template #label><span aria-hidden="true">*</span>首次发病日期</template>
            <AppDateInput id="patient-onset" aria-label="首次发病日期" v-model="values.onset_date"
              :disabled-date="futureDate" @validity-change="dateValidity.onset = $event" />
          </ElFormItem>
          <ElFormItem class="full-width patient-notes-field" label="临床诊断意见" for="patient-notes" :error="fieldError('notes')">
            <AppInput id="patient-notes" v-model="values.clinical_notes" type="textarea" :rows="4"
              placeholder="请输入临床诊断意见, 最多150个字符 (选填)" />
            <span class="patient-field-count patient-notes-count" aria-live="polite">{{ [...values.clinical_notes].length }}/150</span>
          </ElFormItem>
        </fieldset>
        <p v-if="error" class="form-error" role="alert">{{ error }}</p>
      </ElForm>
    </template>
    <template #footer>
      <AppButton class="client-button" native-type="button" :disabled="busy" @click="emit('close')">取消</AppButton>
      <AppButton class="client-button accent" native-type="submit" form="patient-archive-form" :disabled="busy">
        {{ busy ? '正在保存…' : patient ? '保存修改' : '保存建档' }}
      </AppButton>
    </template>
  </AppDialog>
  <AppDialog v-if="duplicate" title="发现同名患者" class="duplicate-dialog" :busy="busy" @close="duplicate = false">
    <template #content><p>已有同名患者，请核对姓名、出生日期等信息。确认是不同患者后，可继续建档。</p></template>
    <template #footer><ElButton native-type="button" class="client-button" :disabled="busy" @click="duplicate = false">返回核对</ElButton><ElButton native-type="button" class="client-button accent" :disabled="busy" @click="duplicate = false; save(true)">确认继续建档</ElButton></template>
  </AppDialog>
</template>

<style scoped>
.patient-id-preview {
  display: flex;
  align-items: center;
  gap: var(--eeg-space-16);
  margin-block-end: var(--eeg-space-24);
  color: var(--eeg-color-text-muted);
  font-size: var(--eeg-font-body-size);
  line-height: var(--eeg-font-body-line);
}
.patient-id-preview output { color: var(--eeg-color-text-strong); font-weight: bold; }
.patient-form :deep(.el-form-item__content) { flex-direction: column; align-items: stretch; }
.patient-form :deep(.el-date-editor.el-input) { height: var(--eeg-control-large); }
.patient-form :deep(.el-form-item__error) { align-self: stretch; width: 100%; }
.patient-field-count { color: var(--eeg-color-text-placeholder); font-size: var(--eeg-font-caption-size); line-height: var(--eeg-font-size-12); }
.patient-form .patient-notes-field :deep(.el-form-item__content) { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: start; }
.patient-notes-field :deep(.el-textarea) { grid-column: 1 / -1; grid-row: 1; }
.patient-notes-field :deep(.el-textarea__inner) { padding-bottom: var(--eeg-space-20); }
.patient-form .patient-notes-field :deep(.el-form-item__error) { grid-column: 1; grid-row: 2; width: auto; }
.patient-notes-count {
  grid-column: 1 / -1;
  grid-row: 1;
  align-self: end;
  justify-self: end;
  margin: 0 var(--eeg-space-24) var(--eeg-space-4) 0;
  z-index: 1;
  pointer-events: none;
}
.patient-notes-field.is-error .patient-notes-count {
  grid-column: 2;
  grid-row: 2;
  align-self: start;
  margin: var(--eeg-space-4) 0 0 var(--eeg-space-8);
  color: var(--eeg-color-secondary);
  line-height: var(--eeg-font-body-line);
}
</style>
