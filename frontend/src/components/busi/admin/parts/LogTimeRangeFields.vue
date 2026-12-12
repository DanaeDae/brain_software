<script setup lang="ts">
import { useId } from 'vue'
import AppInput from '../../../common/AppInput.vue'
import AppSelect from '../../../common/AppSelect.vue'
import type { LogTimeRange, useLogTimeRange } from './useLogTimeRange'

const props = defineProps<{ range: ReturnType<typeof useLogTimeRange>; applied: LogTimeRange }>()
const { preset, minutes, start, end, error, selectPreset } = props.range
const minutesId = `log-minutes-${useId()}`
</script>

<template>
  <ElFormItem label="时间范围">
    <AppSelect v-model="preset" aria-label="时间范围" @change="selectPreset(applied)">
      <ElOption label="最近 24 小时" value="day" />
      <ElOption label="最近 7 天" value="week" />
      <ElOption label="前 N 分钟" value="minutes" />
      <ElOption label="自定义时间" value="custom" />
    </AppSelect>
  </ElFormItem>
  <ElFormItem v-if="preset === 'minutes'" label="分钟数" :for="minutesId">
    <AppInput :id="minutesId" v-model="minutes" class="log-minutes-input" kind="number"
      :controls="false" align="left" size="large" inputmode="numeric" placeholder="例如 15"
      @input="error = ''" />
  </ElFormItem>
  <template v-else-if="preset === 'custom'">
    <ElFormItem label="开始时间"><ElDatePicker v-model="start" class="app-input app-field-focus" type="datetime" size="large" aria-label="开始时间" /></ElFormItem>
    <ElFormItem label="结束时间"><ElDatePicker v-model="end" class="app-input app-field-focus" type="datetime" size="large" aria-label="结束时间" /></ElFormItem>
  </template>
</template>

<style scoped>
.log-minutes-input { width: var(--eeg-space-112); max-width: 100%; }
</style>
