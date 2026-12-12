<script setup lang="ts">
import '../../../assets/tokens.css'
import { ElEmpty } from 'element-plus'
import 'element-plus/es/components/empty/style/css'
import emptyImage from '../../../assets/icons/table-empty.svg'
import noResultsImage from '../../../assets/icons/table-no-results.png'

defineProps<{ filtered?: boolean }>()
</script>

<template>
  <ElEmpty class="app-table-empty" :description="filtered ? '暂无搜索结果' : '暂无数据'" :image-size="146" role="status">
    <template #image>
      <img class="app-table-empty__image" :src="filtered ? noResultsImage : emptyImage" alt="" width="146" height="107" />
    </template>
  </ElEmpty>
</template>

<style scoped>
.app-table-empty {
  --el-empty-padding: var(--eeg-space-8);
  --el-empty-description-margin-top: var(--eeg-space-16);
  width: 100%;
  min-height: 0;
}
.app-table-empty :deep(.el-empty__image) { flex: 0 1 107px; min-height: 0; max-width: 100%; }
.app-table-empty .app-table-empty__image { display: block; width: 100%; height: 100%; object-fit: contain; }
.app-table-empty :deep(.el-empty__description) { flex: none; }
.app-table-empty :deep(.el-empty__description p) {
  color: var(--eeg-color-text-strong);
  font-size: var(--eeg-font-section-size);
  line-height: var(--eeg-font-section-line);
}
:global(.el-table__empty-text:has(> .app-table-empty)) { display: flex; align-self: stretch; width: 100%; }
</style>
