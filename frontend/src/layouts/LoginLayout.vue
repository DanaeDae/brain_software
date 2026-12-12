<script setup lang="ts">
import AppIcon from '../components/common/AppIcon.vue'
import { AppMessage } from '../components/common/AppMessage'
import { onUnmounted, ref } from 'vue'
import { windows } from '../platform/windows.js'
import { useWindowDrag } from '../platform/useWindowDrag'
defineProps<{ withBack?: boolean }>()
const windowState = ref(windows.getState())
const { prepareDrag } = useWindowDrag(() => { AppMessage('error', '窗口拖动失败，请重试') })
onUnmounted(windows.subscribe(state => { windowState.value = state }))
async function closeClient() {
  try { await windows.hide() } catch { AppMessage('error', '窗口操作失败，请重试') }
}
const productVersion = __PRODUCT_VERSION__
</script>

<template>
  <main class="login-layout mastergo-login-layout" :class="{ 'has-back': withBack }">
    <div class="login-drag-region" aria-hidden="true" @mousedown="prepareDrag" />
    <slot name="top-left" />
    <section class="intro-panel" aria-label="脑电工作站介绍">
      <div class="login-brand" aria-label="数字化脑电图机控制软件">
        <img src="/mastergo/login-brand.png" width="44" height="28" alt="" />
        <span>数字化脑电图机控制软件</span>
      </div>
      <div class="intro-copy">
        <div class="eyebrow"><span /> DIGITAL EEG WORKSTATION</div>
        <h2>专注每一次<br />脑电记录<span>。</span></h2>
        <p>数字化脑电图仪上位机<br />连接采集设备，开启检查工作流程。</p>
      </div>
      <div class="signal-art" aria-hidden="true">
        <div class="signal-art-label"><span class="live-dot" /> EEG SIGNAL <span>01 — 32</span></div>
        <svg viewBox="0 0 560 185" preserveAspectRatio="none" fill="none">
          <defs>
            <pattern id="grid" width="28" height="24" patternUnits="userSpaceOnUse">
              <path d="M28 0H0V24" stroke="currentColor" stroke-opacity=".1" />
            </pattern>
          </defs>
          <rect width="560" height="185" fill="url(#grid)" />
          <g stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
            <path d="M0 43h26l7-3 7 6 9-5 12 3 9-12 8 25 8-17 13 5h22l9-4 8 9 8-9h18l8-24 8 52 10-29 8 5h32l8-6 9 7 10-4h31l7-12 8 24 9-16h20l10 3 9-7 9 4h21l8-5 8 10 8-5h25l8-16 8 34 9-20 9 4h25l9-7 8 8 9-4h30l10 4 10-6h35" />
            <path opacity=".65" d="M0 93h20l8-5 9 9 9-5h25l7-7 8 14 8-8 12 3h24l8-4 9 7 8-4h30l8-14 9 28 8-17h18l9-7 8 14 8-9h30l7 4 8-8 8 6h24l9-26 9 52 9-30 7 5h23l8-6 9 10 8-8h24l9 5 9-6h22l8-11 8 22 9-12h30l9 3 10-6 9 5h33" />
            <path opacity=".4" d="M0 143h31l8 4 10-8 8 5h32l8-8 8 13 8-8h28l8 4 8-5h19l9-19 8 40 8-24 8 5h30l9-5 8 9 8-5h28l9 4 9-8 8 4h32l8-10 9 22 9-13h23l8-7 9 14 8-10h23l8-23 9 48 9-27 8 6h31l9-5 9 6h31" />
          </g>
        </svg>
        <div class="signal-art-footer">数字化采集 · 有序记录<span>EEG / DEMO</span></div>
      </div>
      <div class="intro-footer"><span>安徽爱博智能科技有限公司</span><span>V{{ productVersion }}</span></div>
    </section>
    <section class="login-panel">
      <div class="login-window-toolbar">
        <ElTooltip :content="windowState.available ? '隐藏到托盘' : '桌面端接入后可用'"
          :trigger="['hover', 'focus']" :trigger-keys="[]" placement="bottom" popper-class="button-tooltip" :show-after="0">
          <span class="button-tooltip-trigger" :tabindex="!windowState.available || windowState.busy ? 0 : undefined">
            <ElButton class="login-window-close" native-type="button" aria-label="关闭窗口"
              :disabled="!windowState.available || windowState.busy" @click="closeClient"><AppIcon name="close" /></ElButton>
          </span>
        </ElTooltip>
      </div>
      <slot />
      <footer class="login-footer">仅限授权人员使用<span>Digital EEG Host Software</span></footer>
    </section>
  </main>
</template>
