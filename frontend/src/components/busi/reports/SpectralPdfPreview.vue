<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import type { PDFDocumentLoadingTask, RenderTask } from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { AppMessage } from '../../common/AppMessage'

const props = defineProps<{ bytes: Uint8Array }>()
const region = ref<HTMLElement>()
const pageCount = ref(0)
const loading = ref(true)
const failed = ref(false)
let stopped = false
let documentTask: PDFDocumentLoadingTask | undefined
let renderTask: RenderTask | undefined

onMounted(async () => {
  region.value?.closest('.app-dialog-content')?.scrollTo({ top: 0 })
  try {
    const { getDocument, GlobalWorkerOptions } = await import('pdfjs-dist')
    if (stopped) return
    GlobalWorkerOptions.workerSrc = workerUrl
    documentTask = getDocument({ data: props.bytes, isEvalSupported: false, useWasm: false })
    const pdf = await documentTask.promise
    if (stopped) return
    pageCount.value = pdf.numPages
    await nextTick()
    const canvases = region.value?.querySelectorAll('canvas')
    if (stopped || !canvases) return
    for (const [index, canvas] of canvases.entries()) {
      const page = await pdf.getPage(index + 1)
      if (stopped) return
      const viewport = page.getViewport({ scale: 2 })
      canvas.width = Math.ceil(viewport.width)
      canvas.height = Math.ceil(viewport.height)
      renderTask = page.render({ canvas, viewport })
      await renderTask.promise
      page.cleanup()
    }
  } catch {
    if (!stopped) {
      failed.value = true
      AppMessage('error', '无法显示报告 PDF，请返回报告后重试。')
    }
  } finally {
    if (!stopped) {
      loading.value = false
      const task = documentTask
      documentTask = undefined
      await task?.destroy().catch(() => {})
    }
  }
})

onBeforeUnmount(() => {
  stopped = true
  renderTask?.cancel()
  void documentTask?.destroy().catch(() => {})
})
</script>

<template>
  <section ref="region" class="report-pdf-preview" aria-label="报告 PDF 预览" :aria-busy="loading">
    <p v-if="loading" role="status">正在载入 PDF 预览…</p>
    <div v-show="!loading && !failed" class="report-pdf-pages">
      <canvas v-for="number in pageCount" :key="number" role="img" :aria-label="`PDF 第 ${number} 页`" />
    </div>
  </section>
</template>

<style scoped>
.report-pdf-preview {
  width: min(100%, var(--eeg-dialog-settings));
  margin-inline: auto;
}
.report-pdf-pages {
  display: grid;
  justify-items: center;
  gap: var(--eeg-space-section);
}
.report-pdf-pages canvas {
  display: block;
  width: min(100%, var(--eeg-dialog-medium));
  height: auto;
  border: 1px solid var(--eeg-color-divider);
  background: var(--eeg-color-surface);
}
</style>
