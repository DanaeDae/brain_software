<script setup lang="ts">
import { computed } from 'vue'
import AppInput from '../../common/AppInput.vue'
import AppTable from '../../common/AppTable.vue'
import type { ReportFields, SpectralReport } from '../../../api/spectralReports'

const props = defineProps<{ report: SpectralReport; disabled: boolean }>()
const fields = defineModel<ReportFields>({ required: true })
const bands = ['δ', 'θ', 'α', 'β', 'γ']
const regionEnglishNames = new Map([
  ['前额区', 'Frontal'],
  ['颞区', 'Temporal'],
  ['中央区', 'Central'],
  ['顶枕区', 'Parietal-Occipital'],
])
const algorithmLabels = ['高通滤波', '低通滤波', '工频陷波', '基线校正', '伪迹阈值', '平坦阈值', '阈值校准', '有效 / 剔除窗口', '剔除窗比例', '伪迹比例', '分析频段', '指标口径']
const parameterColumns = computed(() => {
  const parameters = new Map(props.report.parameters)
  const acquisition = props.report.parameters.filter(([label]) => !algorithmLabels.includes(label))
  const algorithm = algorithmLabels.flatMap(label => {
    const value = parameters.get(label)
    return value === undefined ? [] : [[label, value]]
  })
  return [acquisition, algorithm].filter(column => column.length > 0)
})
const reportTime = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
})
const formatNumber = new Intl.NumberFormat('zh-CN', { maximumSignificantDigits: 4 })
const regionNumberFormat = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 4, maximumFractionDigits: 4 })

function dateTime(value: number) {
  return reportTime.format(value * 1000).replaceAll('/', '-')
}

function metric(value: number | null, formatter = formatNumber) {
  return value === null ? '—' : formatter.format(value)
}

function regionName(label: string) {
  const english = regionEnglishNames.get(label)
  return english ? `${label}(${english})` : label
}

function characters(value: string) {
  return Array.from(value).length
}
</script>

<template>
  <article class="spectral-report-preview" aria-label="频谱分析报告预览">
    <ElDescriptions class="report-information" border :column="2" size="default" aria-label="基础信息">
      <ElDescriptionsItem label="医院">
        <AppInput v-model="fields.institution" class="report-input" aria-label="设备装机单位" placeholder="请输入医院"
          :maxlength="128" :count-graphemes="characters" :disabled="disabled" />
      </ElDescriptionsItem>
      <ElDescriptionsItem label="报告生成时间">{{ dateTime(report.generated_at) }}</ElDescriptionsItem>
      <ElDescriptionsItem label="患者姓名">{{ report.patient_name }}</ElDescriptionsItem>
      <ElDescriptionsItem label="性别 / 年龄">{{ report.sex_age }}</ElDescriptionsItem>
      <ElDescriptionsItem label="检查号">{{ report.examination_number }}</ElDescriptionsItem>
      <ElDescriptionsItem label="采集时间">{{ dateTime(report.recorded_at) }}</ElDescriptionsItem>
    </ElDescriptions>

    <section>
      <h3>一、采集与算法参数</h3>
      <div class="report-parameters">
        <dl v-for="column in parameterColumns" :key="column[0]?.[0]">
          <div v-for="[label, value] in column" :key="label">
            <dt>{{ label }}</dt><dd>{{ value }}</dd>
          </div>
        </dl>
      </div>
    </section>

    <section>
      <h3>二、多通道 PSD 功率谱曲线（0–80 Hz）</h3>
      <div class="report-chart report-chart--psd">
        <img :src="report.charts.psd" alt="多通道 PSD 功率谱曲线（0–80 Hz）" />
      </div>
    </section>

    <section>
      <h3>三、频段功率与比值指标汇总（选中通道算术平均；比值为逐通道后均值）</h3>
      <AppTable :data="report.summary" appearance="mastergo" class="report-data-table" aria-label="频段功率与比值指标汇总">
        <ElTableColumn prop="label" label="频段" :min-width="124" />
        <ElTableColumn prop="range" label="频率范围（Hz）" :min-width="136" />
        <ElTableColumn label="绝对功率（µV²）/ 比值" :min-width="172">
          <template #default="{ row }">{{ metric(row.absolute) }}</template>
        </ElTableColumn>
        <ElTableColumn label="相对功率（%）" :min-width="132">
          <template #default="{ row }">{{ metric(row.relative) }}</template>
        </ElTableColumn>
      </AppTable>
    </section>

    <section>
      <h3>四、脑区分组统计（绝对功率 µV² / 组内均值）</h3>
      <AppTable :data="report.regions" appearance="mastergo" class="report-data-table" aria-label="脑区分组统计">
        <ElTableColumn prop="label" label="脑区" :min-width="224">
          <template #default="{ row }">{{ regionName(row.label) }}</template>
        </ElTableColumn>
        <ElTableColumn v-for="(band, index) in bands" :key="band" :label="band" :min-width="100" class-name="report-region-metric">
          <template #default="{ row }">{{ metric(row.powers[index] ?? null, regionNumberFormat) }}</template>
        </ElTableColumn>
        <ElTableColumn label="θ/β" :min-width="104" class-name="report-region-metric">
          <template #default="{ row }">{{ metric(row.theta_beta, regionNumberFormat) }}</template>
        </ElTableColumn>
        <ElTableColumn label="α/β" :min-width="104" class-name="report-region-metric">
          <template #default="{ row }">{{ metric(row.alpha_beta, regionNumberFormat) }}</template>
        </ElTableColumn>
      </AppTable>
    </section>

    <section>
      <h3>五、频段相对功率柱状图（%）</h3>
      <div class="report-chart">
        <img :src="report.charts.relative" alt="频段相对功率柱状图（%）" />
      </div>
    </section>

    <section>
      <h3>六、10-10 导联脑电地形图（相对功率 %，各频段独立色标）</h3>
      <div class="report-chart report-chart--topography">
        <img :src="report.charts.topography" alt="10-10 导联脑电地形图（相对功率 %）" />
      </div>
    </section>

    <section>
      <h3>七、报告批注与签名</h3>
      <ElForm class="report-signature" label-position="top" :disabled="disabled" @submit.prevent>
        <ElFormItem>
          <AppInput id="spectral-report-comment" v-model="fields.comment" class="report-comment" type="textarea"
            aria-label="批注" aria-required="true" placeholder="请输入批注内容" :maxlength="300" :count-graphemes="characters" show-word-limit />
        </ElFormItem>
        <div class="report-signature-meta">
          <ElFormItem label="报告医师" for="spectral-report-doctor" label-position="left" class="report-physician">
            <AppInput id="spectral-report-doctor" v-model="fields.doctor" class="report-input" aria-required="true"
              placeholder="请签名" :maxlength="64" :count-graphemes="characters" />
          </ElFormItem>
          <span>生成日期：{{ dateTime(report.generated_at) }}</span>
        </div>
      </ElForm>
    </section>
  </article>
</template>

<style scoped>
.spectral-report-preview {
  display: grid;
  gap: var(--eeg-space-section);
  min-width: 0;
  color: var(--eeg-color-text-strong);
  font-size: var(--eeg-font-body-size);
  line-height: var(--eeg-font-section-line);
  font-variant-numeric: tabular-nums;
}
.report-information { border-radius: var(--eeg-radius-control); }
.report-information :deep(.el-descriptions__table) { table-layout: fixed; }
.report-information :deep(.el-descriptions__table.is-bordered .el-descriptions__cell) {
  height: var(--eeg-space-48);
  padding: var(--eeg-space-8) var(--eeg-space-16);
  border: 0;
  border-bottom: 1px solid var(--spectral-report-rule);
  font-size: var(--eeg-font-body-size);
  line-height: var(--eeg-font-section-line);
  overflow-wrap: anywhere;
}
.report-information :deep(.el-descriptions__label) {
  width: calc(100% * 144 / 992);
  color: var(--eeg-color-dialog-close);
  background: var(--eeg-color-dialog-message);
  font-weight: 400;
}
.report-information :deep(tr:first-child > :first-child) { border-start-start-radius: var(--eeg-radius-control); }
.report-information :deep(tr:last-child > :first-child) { border-end-start-radius: var(--eeg-radius-control); }
.report-information :deep(tr > :nth-child(2)) { width: calc(100% * 270 / 992); }
.report-information :deep(.el-descriptions__content) {
  color: var(--eeg-color-text-strong);
  background: var(--eeg-color-surface);
}
.spectral-report-preview section { min-width: 0; }
.spectral-report-preview h3 {
  color: var(--spectral-report-accent);
  font-size: var(--eeg-font-body-size);
  line-height: var(--eeg-font-section-line);
  font-weight: bold;
  margin: 0 0 var(--eeg-space-12);
}
.report-parameters {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  align-items: start;
  gap: var(--eeg-space-32);
}
.report-parameters dl {
  display: grid;
  gap: var(--eeg-space-8);
  margin: 0;
}
.report-parameters dl > div {
  display: grid;
  grid-template-columns: minmax(0, 120px) minmax(0, 1fr);
  gap: var(--eeg-space-12);
  overflow-wrap: anywhere;
}
.report-parameters dt { color: var(--eeg-color-dialog-close); }
.report-parameters dd { margin: 0; }
.report-data-table.app-table {
  --app-table-row-height: var(--eeg-space-52);
  border-radius: var(--eeg-radius-control);
  overflow: hidden;
}
.report-data-table :deep(.el-table) {
  --el-table-header-bg-color: var(--eeg-color-dialog-message);
  --el-table-border-color: var(--spectral-report-rule);
  --el-table-row-hover-bg-color: var(--eeg-color-surface);
}
.report-data-table :deep(.el-table th.el-table__cell) { border-bottom: 0; }
.report-data-table :deep(.el-table .el-table__cell) { font-weight: bold; }
.report-data-table :deep(.el-table .report-region-metric .cell) {
  padding: var(--eeg-space-4) var(--eeg-space-8);
  white-space: normal;
  overflow-wrap: anywhere;
  text-overflow: clip;
}
.report-chart { overflow-x: auto; }
.report-chart img {
  display: block;
  width: 100%;
  min-width: var(--eeg-dialog-small);
  margin-inline: auto;
}
.report-chart--psd img { max-width: 942px; }
.report-chart--topography img { max-width: 851px; }
.report-signature { display: grid; gap: var(--eeg-space-12); }
.report-signature :deep(.el-form-item) { margin-bottom: 0; }
.report-signature-meta {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  align-items: center;
  gap: var(--eeg-space-section);
}
.report-signature-meta > span {
  text-align: end;
  color: var(--eeg-color-dialog-close);
  font-size: var(--eeg-font-caption-size);
  line-height: 18px;
}
.report-physician { align-items: center; }
.report-physician :deep(.el-form-item__label) {
  min-width: 82px;
  margin-bottom: 0;
}
.report-input {
  --el-input-border-color: var(--spectral-report-field-border);
  --el-input-text-color: var(--eeg-color-text-strong);
}
.report-input :deep(.el-input__wrapper) {
  min-height: var(--eeg-control-height);
  padding-inline: var(--eeg-space-12);
  border-radius: var(--eeg-radius-icon);
}
.report-physician .report-input :deep(.el-input__wrapper) { min-height: var(--eeg-space-36); }
.report-comment { --el-input-border-color: var(--spectral-report-rule); }
.report-comment :deep(.el-textarea__inner) {
  height: 200px;
  max-height: none;
  padding: var(--eeg-space-16);
  background: var(--eeg-color-surface);
}
.report-comment :deep(.el-textarea__inner::placeholder) {
  font-size: var(--eeg-font-caption-size);
}
@media (max-width: 639px) {
  .report-information :deep(.el-descriptions__table),
  .report-information :deep(tbody) { display: block; }
  .report-information :deep(tr) {
    display: grid;
    grid-template-columns: minmax(0, 2fr) minmax(0, 3fr);
  }
  .report-information :deep(.el-descriptions__table.is-bordered tr > .el-descriptions__cell) {
    display: grid;
    align-items: center;
    width: auto;
    height: auto;
    min-height: var(--eeg-space-48);
    padding-inline: var(--eeg-space-12);
  }
  .report-parameters, .report-signature-meta { grid-template-columns: 1fr; gap: var(--eeg-space-12); }
  .report-signature-meta > span { text-align: start; }
}
</style>
