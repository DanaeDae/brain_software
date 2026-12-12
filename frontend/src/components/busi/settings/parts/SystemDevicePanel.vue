<script setup lang="ts">
import AppInput from '../../../common/AppInput.vue'
import type { InstitutionInput } from '../../../../types/settings'

defineProps<{
  draft: InstitutionInput
  institutionLoading: boolean
  institutionReady: boolean
  validation: string
  saving: boolean
  readonly?: boolean
}>()
const emit = defineEmits<{
  change: [field: keyof InstitutionInput, value: string]
  blur: []
}>()
</script>

<template>
  <section class="settings-section" aria-labelledby="settings-institution-title">
    <h3 id="settings-institution-title" class="app-section-title">机构信息</h3>
    <div v-if="institutionLoading" v-loading="institutionLoading" class="settings-loading" role="status"><span class="settings-hint">正在读取机构信息…</span></div>
    <ElForm label-position="top" class="settings-institution-grid" @submit.prevent>
      <ElFormItem label="医院或机构名称" for="settings-institution">
        <AppInput id="settings-institution" :model-value="draft.institution_name" :readonly="readonly" :disabled="!institutionReady || saving" placeholder="请输入医院或机构名称" @update:model-value="emit('change', 'institution_name', $event)" @blur="emit('blur')" />
      </ElFormItem>
      <ElFormItem label="科室名称" for="settings-department">
        <AppInput id="settings-department" :model-value="draft.department_name" :readonly="readonly" :disabled="!institutionReady || saving" placeholder="请输入科室名称" @update:model-value="emit('change', 'department_name', $event)" @blur="emit('blur')" />
      </ElFormItem>
    </ElForm>
    <p v-if="validation" class="settings-error" role="alert">{{ validation }}</p>
  </section>
</template>
