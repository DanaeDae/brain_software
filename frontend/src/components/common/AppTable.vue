<script setup lang="ts" generic="T extends object">
import '../../assets/tokens.css'

import { ElLoading, ElPagination, ElTable } from 'element-plus'
import type { TableProps } from 'element-plus'
import type { StyleValue } from 'vue'
import 'element-plus/es/components/table/style/css'
import 'element-plus/es/components/pagination/style/css'
import 'element-plus/es/components/loading/style/css'
import AppTableEmpty from './parts/AppTableEmpty.vue'
const vLoading = ElLoading.directive

defineOptions({ inheritAttrs: false })
withDefaults(defineProps<{
  data: T[]
  rowKey?: TableProps<T>['rowKey']
  rowClassName?: TableProps<T>['rowClassName']
  loading?: boolean
  loadingText?: string
  error?: string
  filtered?: boolean
  pagination?: boolean
  paginationLayout?: string
  page?: number
  pageSize?: number
  total?: number
  disabled?: boolean
  appearance?: 'default' | 'workstation' | 'mastergo'
}>(), { loading: false, loadingText: '正在加载…', error: '', pagination: false, paginationLayout: 'total, sizes, prev, pager, next, jumper', page: 1, pageSize: 20, total: 0, disabled: false })
const emit = defineEmits<{ 'update:page': [page: number]; 'update:pageSize': [size: number] }>()
</script>

<template>
  <div class="app-table" :class="[$attrs.class, {
    'app-table--workstation': appearance === 'workstation',
    'app-table--mastergo': appearance === 'mastergo' || appearance === 'workstation',
  }]" :style="$attrs.style as StyleValue" :aria-busy="loading">
    <span v-if="loading" class="app-table__loading-status" role="status">{{ loadingText }}</span>
    <div class="app-table__body" v-loading="loading" :element-loading-text="loadingText">
      <ElTable v-bind="{ ...$attrs, class: undefined, style: undefined }" :data="data" :row-key="rowKey" :row-class-name="rowClassName" stripe size="small" height="100%">
        <slot />
        <template #empty>
          <span v-if="loading" />
          <div v-else-if="error" class="app-table__status app-table__error" role="alert">{{ error }}</div>
          <slot v-else name="empty"><AppTableEmpty :filtered="filtered" /></slot>
        </template>
      </ElTable>
      <div v-if="data.length && !loading && error" class="app-table__status app-table__overlay" :class="{ 'app-table__error': !loading && error }" role="status">
        {{ error }}
      </div>
    </div>
    <footer v-if="pagination || $slots.footer" class="app-table__footer">
      <div class="app-table__footer-info"><slot name="footer" /></div>
      <ElPagination v-if="pagination" :current-page="page" :page-size="pageSize" :total="total"
        :disabled="loading || disabled" :pager-count="5" :page-sizes="[10, 20, 50, 100]" size="small" :layout="paginationLayout"
        :popper-class="appearance === 'workstation' ? 'app-table-workstation-pagination' : undefined"
        @update:current-page="emit('update:page', $event)" @update:page-size="emit('update:pageSize', $event)" />
    </footer>
  </div>
</template>

<style scoped>
.app-table {
  --el-color-primary: var(--eeg-color-primary);
  display: flex; flex-direction: column; flex: 1; min-width: 0; min-height: 0;
  font-family: var(--eeg-font-family); --app-table-font-size: var(--eeg-font-body-size); --app-table-header-height: var(--eeg-table-header); --app-table-row-height: var(--eeg-table-row); --app-table-cell-padding: var(--eeg-space-12); --app-table-footer-height: var(--eeg-table-footer); --app-table-page-size: var(--eeg-table-page); font-size: var(--eeg-font-body-size); line-height: var(--eeg-font-body-line); color: var(--eeg-color-text); background: var(--eeg-color-surface);
}
.app-table__body { flex: 1; min-height: 0; min-width: 0; overflow: hidden; position: relative; }
.app-table__loading-status { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.app-table :deep(.el-table) {
  min-width: 0; width: 100%; font-size: var(--eeg-font-body-size);
  --el-table-border-color: var(--eeg-color-divider);
  --el-table-header-text-color: var(--eeg-color-secondary);
  color: var(--eeg-color-text);
  --el-table-current-row-bg-color: var(--eeg-color-selected);
  --el-table-row-hover-bg-color: var(--eeg-color-selected);
  --el-table-header-bg-color: var(--eeg-color-subtle);
  --el-fill-color-lighter: var(--eeg-color-surface);
}
.app-table :deep(th.el-table__cell) { width: auto; height: var(--app-table-header-height); padding: 0; font-weight: 500; border-bottom: 1px solid var(--eeg-color-divider); }
.app-table :deep(td.el-table__cell) { height: var(--app-table-row-height); padding: 0; }
.app-table :deep(.el-table .cell) { padding: 0 var(--app-table-cell-padding); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; line-height: var(--eeg-font-body-line); }
.app-table :deep(.el-table .checkbox-cell) { width: auto; padding: 0; }
.app-table :deep(.el-table .checkbox-cell .cell) { padding: 0; }
.app-table :deep(.el-table__body tr.selected > td.el-table__cell),
.app-table :deep(.el-table__body tr.selected:hover > td.el-table__cell) { background: var(--eeg-color-selected); color: var(--eeg-color-primary-text); }
.app-table :deep(.table-checkbox-control) { display: flex; align-items: center; justify-content: center; height: calc(var(--app-table-row-height) - 1px); }
.app-table :deep(.el-checkbox) {
  height: 24px; margin: 0; vertical-align: middle;
  --el-checkbox-checked-bg-color: var(--eeg-color-primary);
  --el-checkbox-checked-input-border-color: var(--eeg-color-primary);
  --el-checkbox-input-border-color-hover: var(--eeg-color-primary);
}
.app-table :deep(.el-checkbox__inner) { width: 16px; height: 16px; }
.app-table :deep(.el-button + .el-button) { margin-left: 0; }
.app-table :deep(.el-button.table-action) { border: 0; background: none; color: var(--eeg-color-primary-text); font-size: var(--eeg-font-body-size); border-radius: var(--eeg-radius-small); height: var(--eeg-control-height); padding: 0 var(--eeg-space-8); }
.app-table :deep(.table-actions .el-button:first-of-type) { border-inline-start-width: 0; padding-inline-start: 0; }
.app-table :deep(.el-button.table-action:hover:not(:disabled)) { background: var(--eeg-color-selected); }
.app-table :deep(.el-button.table-action.danger-subtle) { color: var(--eeg-color-error); }
.app-table :deep(.el-button.table-action:disabled) { color: var(--eeg-color-disabled); }
.app-table :deep(.table-action .app-icon) { width: var(--eeg-icon-small); height: var(--eeg-icon-small); }
.app-table :deep(.el-button.table-action > span) { gap: var(--eeg-space-4); }
.app-table :deep(.table-row-actions) {
  --el-color-primary: var(--eeg-color-brand-500);
  --el-color-primary-dark-2: var(--eeg-color-brand-600);
  --el-color-success: var(--eeg-color-success);
  --el-color-danger: var(--eeg-color-error);
  display: inline-flex;
  align-items: center;
  gap: var(--eeg-space-12);
}
.app-table :deep(.table-row-actions .el-button--primary.is-link) { --el-button-hover-link-text-color: var(--eeg-color-brand-700); }
.app-table :deep(.table-row-actions .el-button--success.is-link) {
  --el-button-hover-link-text-color: color-mix(in srgb, var(--eeg-color-success), var(--eeg-color-text-strong) 24%);
  --el-button-active-color: var(--eeg-color-success);
}
.app-table :deep(.table-row-actions .el-button--danger.is-link) {
  --el-button-hover-link-text-color: var(--eeg-color-error-hover);
  --el-button-active-color: var(--eeg-color-error-active);
}
.app-table :deep(.table-row-actions .el-button.is-link.is-disabled) { color: var(--eeg-color-disabled); }
.app-table :deep(.table-row-actions .el-button > span) { gap: var(--eeg-space-4); }
.app-table :deep(.el-table__empty-text) { width: 100%; line-height: var(--eeg-font-body-line); }
.app-table :deep(.pane-empty) { min-height: 0; }
.app-table__status { padding: var(--eeg-space-28) var(--eeg-space-16); display: flex; align-items: center; justify-content: center; flex-direction: column; gap: var(--eeg-space-12); color: var(--eeg-color-secondary); font-size: var(--eeg-font-body-size); line-height: var(--eeg-font-body-line); text-align: center; }
.app-table__error { color: var(--eeg-color-error); }
.app-table__overlay { position: absolute; inset: var(--app-table-header-height) 0 0; z-index: 3; background: var(--eeg-color-loading); }
.app-table__footer { box-sizing: border-box; flex-shrink: 0; display: flex; justify-content: space-between; align-items: center; font-size: var(--eeg-font-body-size); border-top: 1px solid var(--eeg-color-divider); background: var(--eeg-color-subtle); height: auto; min-height: var(--app-table-footer-height); gap: var(--eeg-space-8); padding: var(--eeg-space-4) var(--eeg-space-12); flex-wrap: wrap; color: var(--eeg-color-secondary); }
.app-table__footer-info { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.app-table :deep(.el-pagination) {
  padding: 0; flex-shrink: 1; max-width: 100%; flex-wrap: wrap; font-size: var(--eeg-font-body-size); font-weight: 400;
  --el-pagination-button-height: var(--app-table-page-size);
  --el-pagination-button-width: var(--app-table-page-size);
  --el-pagination-font-size: var(--eeg-font-body-size);
  --el-pagination-font-size-small: var(--eeg-font-body-size);
  --el-font-size-small: var(--eeg-font-body-size);
  --el-pagination-hover-color: var(--eeg-color-primary);
  gap: var(--eeg-space-4);
}
.app-table :deep(.el-pagination .el-pagination__total) { font-size: var(--eeg-font-body-size); margin-right: var(--eeg-space-4); }
.app-table :deep(.el-pagination .el-select__wrapper),
.app-table :deep(.el-pagination .el-input) { font-size: var(--eeg-font-body-size); }
.app-table :deep(.el-pagination button), .app-table :deep(.el-pager li) { box-sizing: border-box; min-width: var(--app-table-page-size); height: var(--app-table-page-size); line-height: var(--app-table-page-size); padding: 0 var(--eeg-space-4); font-size: var(--eeg-font-body-size); border: 1px solid var(--eeg-color-divider); border-radius: var(--eeg-radius-small); background: var(--eeg-color-surface); color: var(--eeg-color-secondary); }
.app-table :deep(.el-pager) { display: flex; gap: var(--eeg-space-4); }
.app-table :deep(.el-pager li.is-active) { background: var(--eeg-color-selected); border-color: var(--eeg-color-divider); color: var(--eeg-color-primary-text); }
.app-table :deep(.el-pagination button:disabled), .app-table :deep(.el-pager li.is-disabled) { opacity: .4; }

.app-table--mastergo { --app-table-header-height: var(--eeg-table-header-mastergo); --app-table-row-height: var(--eeg-table-row-mastergo); --app-table-cell-padding: var(--eeg-space-16); --app-table-page-size: var(--eeg-control-height); }
.app-table--mastergo :deep(.el-table) { --el-table-header-bg-color: var(--eeg-color-surface-mastergo); --el-table-header-text-color: var(--eeg-color-text-muted); --el-table-border-color: var(--eeg-color-border-light); }
.app-table--mastergo :deep(th.el-table__cell) { font-weight: 400; }
.app-table--mastergo :deep(td.el-table__cell) { color: var(--eeg-color-text-strong); }
.app-table--mastergo :deep(.el-table .cell) { line-height: var(--eeg-font-control-line); }
.app-table--mastergo .app-table__footer { min-height: var(--eeg-control-tall); background: var(--eeg-color-surface); }

.app-table--workstation { font-weight: bold; }
.app-table--workstation :deep(.el-table) {
  --el-table-header-bg-color: var(--eeg-color-dialog-message);
  --el-table-border-color: #f0f0f0;
}
.app-table--workstation :deep(.el-table__header-wrapper) { border-radius: var(--eeg-radius-control); }
.app-table--workstation :deep(th.el-table__cell) { border-bottom: 0; }
.app-table--workstation :deep(.el-table__inner-wrapper::before) { height: 0; }
.app-table--workstation :deep(.el-table .cell) { padding-inline: var(--eeg-space-20) var(--eeg-space-12); }
.app-table--workstation :deep(th.el-table__cell .cell) { line-height: var(--eeg-font-page-line); }
.app-table--workstation :deep(.el-table .checkbox-cell .cell) { padding-inline: var(--eeg-space-20) 0; }
.app-table--workstation :deep(.el-table .table-index .cell) { padding-inline: 0; }
.app-table--workstation :deep(.table-checkbox-control) { justify-content: start; }
.app-table--workstation :deep(.el-checkbox) {
  --el-checkbox-checked-bg-color: var(--eeg-color-brand-500);
  --el-checkbox-checked-input-border-color: var(--eeg-color-brand-500);
}
.app-table--workstation :deep(.el-checkbox__inner) { border-radius: var(--eeg-radius-small); }
.app-table--workstation :deep(.el-table__body tr) { cursor: pointer; }
.app-table--workstation :deep(.el-table__body tr.selected:not(:hover) > td.el-table__cell) {
  background: var(--eeg-color-surface);
  color: var(--eeg-color-text-strong);
}
.app-table--workstation .app-table__footer { border: 0; padding: 0; min-height: var(--eeg-control-height); color: var(--eeg-color-text-muted); }
.app-table--workstation .app-table__footer-info:empty { display: none; }
.app-table--workstation :deep(.el-pagination) { margin-inline-start: auto; }
.app-table--workstation :deep(.el-pagination:has(.el-pagination__total)) { flex-grow: 1; }
.app-table--workstation :deep(.el-pagination .el-pagination__total) { margin-inline: 0 auto; color: var(--eeg-color-text-muted); }
.app-table--workstation :deep(.el-pagination :is(.el-select__wrapper, .el-input__wrapper)) { min-height: var(--eeg-control-height); }
.app-table--workstation :deep(.el-pager li.is-active) { background: var(--eeg-color-brand-500); border-color: var(--eeg-color-brand-500); color: var(--eeg-color-inverse); }
.app-table--workstation :deep(:is(th, td).el-table__cell),
.app-table--workstation :deep(.el-table__cell :is(.el-button, .el-checkbox__label, .el-tag)),
.app-table--workstation :deep(.el-loading-text),
.app-table--workstation :deep(.el-pagination),
.app-table--workstation :deep(.el-pagination :is(button, input, .el-select__selected-item, .el-pagination__total, .el-pagination__jump)),
.app-table--workstation .app-table__footer :deep(.el-button),
:global(.app-table-workstation-pagination .el-select-dropdown__item) { font-weight: bold; }
</style>
