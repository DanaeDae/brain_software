<script setup lang="ts">
import { ElCheckboxButton, ElRadioButton } from 'element-plus'
import 'element-plus/es/components/checkbox-button/style/css'
import 'element-plus/es/components/radio-button/style/css'
import AppInput from '../../src/components/common/AppInput.vue'

const sizes = [undefined, 'small', 'default', 'large'] as const
</script>

<template>
  <ElForm v-for="size in sizes" :key="size ?? 'inherited'" :size="size" :aria-label="size ?? 'inherited'">
    <ElFormItem label="字段标签">
      <AppInput model-value="已输入" aria-label="输入框" />
      <ElSelect model-value="a" aria-label="下拉框"><ElOption label="已选择" value="a" /></ElSelect>
    </ElFormItem>
    <ElButton native-type="button">操作按钮</ElButton>
    <ElRadioGroup model-value="a">
      <ElRadio value="a">普通单选</ElRadio>
      <ElRadio value="b" border>带边框单选</ElRadio>
      <ElRadioButton value="c">按钮式单选</ElRadioButton>
    </ElRadioGroup>
    <ElCheckbox>普通复选</ElCheckbox>
    <ElCheckbox border>带边框复选</ElCheckbox>
    <ElCheckboxButton>按钮式复选</ElCheckboxButton>
    <ElTag :size="size">状态标签</ElTag>
  </ElForm>
</template>
