<script setup lang="ts">
import { computed } from 'vue'
import type { PatientSummary } from '../../types/patients'
import AppButton from '../../components/common/AppButton.vue'
import AppIcon from '../../components/common/AppIcon.vue'
import AppTable from '../../components/common/AppTable.vue'
import { formatDateTime, sexLabels } from '../../components/busi/patients/format'

const props = withDefaults(defineProps<{ patients: PatientSummary[]; selected: string[]; total: number; page: number; busy: boolean; deleting: boolean; searching?: boolean; hasLoadError?: boolean; pageSize?: number }>(), { pageSize: 20, searching: false })
const emit = defineEmits<{ select: [id: string]; toggle: [id: string]; all: []; page: [page: number]; create: []; remove: []; edit: [id: string]; removeOne: [id: string]; pageSize: [size: number] }>()
const all = computed(() => props.patients.length > 0 && props.patients.every(patient => props.selected.includes(patient.id)))
const partiallySelected = computed(() => !all.value && props.patients.some(patient => props.selected.includes(patient.id)))
const rowClassName = ({ row }: { row: PatientSummary }) => props.selected.includes(row.id) ? 'selected' : ''
const selectPatient = (patient: PatientSummary) => emit('select', patient.id)
const labelPatient = (patient: PatientSummary) => patient.display_name || patient.name
</script>

<template>
  <section class="patient-list client-pane" role="region" aria-label="患者列表" :aria-busy="busy">
    <div class="pane-heading patient-toolbar">
      <slot name="search" />
      <div class="pane-tools">
        <AppButton appearance="outline" native-type="button" class="patient-delete" aria-label="删除患者"
          :aria-description="selected.length ? `已选 ${selected.length} 位患者` : undefined"
          :disabled="!selected.length || busy || deleting" @click="emit('remove')">
          <span class="patient-delete-label">删除患者{{ selected.length ? `（${selected.length}）` : '' }}</span>
        </AppButton>
        <AppButton appearance="primary" native-type="button" :disabled="busy || deleting" @click="emit('create')">
          <template #icon><AppIcon name="plus" /></template>
          新建患者
        </AppButton>
        <slot name="action" />
      </div>
    </div>
    <AppTable class="patient-table" appearance="workstation" :data="patients" row-key="id" :row-class-name="rowClassName" :loading="busy" loading-text="正在加载患者档案…" :filtered="searching"
      pagination pagination-layout="sizes, prev, pager, next, jumper" :page="page" :page-size="pageSize" :total="total" :disabled="deleting"
      @update:page="emit('page', $event)" @update:page-size="emit('pageSize', $event)" @row-click="selectPatient">
        <ElTableColumn :width="48" class-name="checkbox-cell">
          <template #header><ElCheckbox aria-label="选择本页全部患者" :model-value="all" :indeterminate="partiallySelected" :disabled="busy || deleting || !patients.length" @change="emit('all')" /></template>
          <template #default="{ row }"><span class="table-checkbox-control" @click.stop @keydown.stop><ElCheckbox :aria-label="`选择患者 ${labelPatient(row as PatientSummary)}`" :model-value="selected.includes(row.id)" :disabled="busy || deleting" @change="emit('toggle', row.id)" /></span></template>
        </ElTableColumn>
        <ElTableColumn type="index" label="序号" :width="40" class-name="table-index" :index="(index: number) => (page - 1) * pageSize + index + 1" />
        <ElTableColumn prop="name" label="姓名" :min-width="136" class-name="patient-name">
          <template #default="{ row }"><ElTooltip :trigger-keys="[]" :content="labelPatient(row as PatientSummary)" placement="bottom" popper-class="button-tooltip" :show-after="0"><ElButton native-type="button" text class="patient-name-button" :aria-label="`查看患者 ${labelPatient(row as PatientSummary)}`" :aria-pressed="selected.includes(row.id)" @click.stop="emit('select', row.id)">{{ labelPatient(row as PatientSummary) }}</ElButton></ElTooltip></template>
        </ElTableColumn>
        <ElTableColumn label="ID" :min-width="132" class-name="mono patient-id" show-overflow-tooltip><template #default="{ row }">{{ row.patient_code || row.id }}</template></ElTableColumn>
        <ElTableColumn prop="birth_date" label="出生日期" :width="116" class-name="patient-birth-date" />
        <ElTableColumn label="性别" :width="80"><template #default="{ row }">{{ sexLabels[row.sex as PatientSummary['sex']] }}</template></ElTableColumn>
        <ElTableColumn label="疾病类型" :min-width="108" show-overflow-tooltip><template #default="{ row }">{{ row.disease_type || '—' }}</template></ElTableColumn>
        <ElTableColumn label="建档时间" :min-width="176"><template #default="{ row }">{{ formatDateTime(row.created_at) }}</template></ElTableColumn>
        <ElTableColumn label="操作" class-name="table-actions" fixed="right" :width="152">
          <template #default="{ row }">
            <span class="table-row-actions" @click.stop @keydown.stop>
              <AppButton native-type="button" link type="primary" :disabled="busy || deleting" @click.stop="emit('edit', row.id)"><AppIcon name="patient-edit" />编辑</AppButton>
              <AppButton native-type="button" link type="primary" :disabled="busy || deleting" @click.stop="emit('removeOne', row.id)"><AppIcon name="patient-remove" />删除</AppButton>
            </span>
          </template>
        </ElTableColumn>
        <template v-if="hasLoadError" #empty><span /></template>
        <template #footer>共 {{ total }} 项数据</template>
    </AppTable>
  </section>
</template>

<style scoped>
.patient-list { border-radius: var(--eeg-radius-dialog); }
.patient-list .patient-toolbar { padding: 0 0 var(--eeg-space-24); gap: var(--eeg-space-8); }
.patient-list :deep(.patient-search input) { height: var(--eeg-control-large); min-height: var(--eeg-control-large); border-radius: var(--eeg-radius-control); }
.patient-delete-label { padding-inline-start: var(--eeg-space-4); opacity: .88; }
.patient-table :deep(.patient-id .cell),
.patient-table :deep(.patient-birth-date .cell) { padding-inline-end: var(--eeg-space-4); }
.patient-table :deep(.patient-name-button) { display: inline-flex; justify-content: flex-start; max-width: 100%; height: 28px; padding: 0; border: 0; color: inherit; background: transparent; font: inherit; vertical-align: middle; }
.patient-table :deep(.patient-name-button > span) { display: block; overflow: hidden; text-overflow: ellipsis; }
.patient-table :deep(.patient-name-button:focus-visible) { outline: 2px solid var(--eeg-color-primary); outline-offset: var(--eeg-space-4); }
</style>
