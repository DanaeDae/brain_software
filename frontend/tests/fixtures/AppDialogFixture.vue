<script setup lang="ts">
import { ref } from 'vue'
import { ElButton, ElForm, ElInput } from 'element-plus'
import 'element-plus/es/components/form/style/css'
import 'element-plus/es/components/input/style/css'
import AppDialog from '../../src/components/common/AppDialog.vue'
const open = ref(true), busy = ref(false), value = ref('')
const params = new URLSearchParams(location.search)
const longContent = params.has('long')
const sized = params.has('sized')
</script>
<template>
  <button @click="open = true">打开弹窗</button>
  <button @click="busy = !busy">切换忙碌</button>
  <AppDialog v-if="open" title="独立通用弹窗" :busy="busy" :fullscreen="params.has('fullscreen')" :width="sized ? 400 : undefined"
    :height="sized ? '200px' : undefined" @close="open = false">
    <template #title-extra><button type="button" aria-label="说明">?</button></template>
    <template #content><ElForm id="fixture-form" @submit.prevent="open = false"><label>测试字段<ElInput v-model="value" /></label><p v-for="i in (longContent ? 30 : 0)" :key="i">测试长内容 {{ i }}</p></ElForm></template>
    <template #footer><ElButton @click="open = false">取消</ElButton><ElButton native-type="submit" form="fixture-form">保存</ElButton></template>
  </AppDialog>
</template>
<style>
/* Verify that an unrelated global form rule cannot inject space into the dialog. */
form { margin-top: var(--eeg-space-36); }
</style>
