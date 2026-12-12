<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElConfigProvider, ElTableColumn } from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import AppTable from '../../src/components/common/AppTable.vue'

const rows = ref(Array.from({ length: Number(new URLSearchParams(location.search).get("rows") || 23) }, (_, index) => ({ id: String(index + 1), name: `测试记录${index + 1}` })))
const page = ref(1)
const loading = ref(false)
const filtered = ref(false)
const error = ref('')
const selected = ref('')
const visibleRows = computed(() => rows.value.slice((page.value - 1) * 20, page.value * 20))
const rowClassName = ({ row }: { row: { id: string } }) => row.id === selected.value ? 'selected' : ''
</script>

<template>
  <ElConfigProvider :locale="zhCn">
    <div class="fixture-tools">
      <button @click="loading = !loading">切换加载</button>
      <button @click="error = error ? '' : '测试加载失败'">切换错误</button>
      <button @click="rows = []; page = 1">清空数据</button>
      <button @click="filtered = !filtered">切换筛选</button>
    </div>
    <section aria-label="独立分页表格" class="fixture-pane">
      <AppTable :data="visibleRows" row-key="id" :row-class-name="rowClassName" :loading="loading" :error="error" :filtered="filtered"
        pagination v-model:page="page" :total="rows.length" @row-click="selected = $event.id">
        <ElTableColumn prop="id" label="编号" :width="100" />
        <ElTableColumn prop="name" label="名称" :min-width="160" />
        <template #footer>测试状态</template>
      </AppTable>
    </section>
    <section aria-label="无分页表格" class="fixture-pane">
      <AppTable :data="[{ id: 'record', name: '检查记录' }]" row-key="id">
        <ElTableColumn prop="name" label="检查名称" :width="720" />
      </AppTable>
    </section>
  </ElConfigProvider>
</template>

<style scoped>
.fixture-pane { display: flex; width: 600px; height: 260px; margin: 10px; border: 1px solid var(--eeg-color-divider); }
.fixture-tools { margin: 10px; }
</style>
