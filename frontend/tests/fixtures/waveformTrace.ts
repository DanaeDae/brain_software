import type { Locator } from '@playwright/test'
import { PLAYBACK_LABEL_WIDTH } from '../../src/waveform/playback'

export async function observeFirstWaveformTrace(waveform: Locator) {
  await waveform.evaluate((canvas: HTMLCanvasElement, plotStart) => {
    const context = canvas.getContext('2d')!
    const { fillRect, arc, moveTo, lineTo } = context
    let middle: number | undefined
    let color: string | CanvasGradient | CanvasPattern
    let lo = Infinity
    let hi = -Infinity
    context.fillRect = (...args) => {
      if (args[0] === 0 && args[1] === 0) {
        middle = undefined
        lo = Infinity
        hi = -Infinity
        delete canvas.dataset.traceOffset
      }
      fillRect.apply(context, args)
    }
    context.arc = (...args) => {
      if (args[0] === 20 && middle === undefined) {
        middle = args[1]
        color = context.fillStyle
      }
      arc.apply(context, args)
    }
    function record(x: number, y: number) {
      if (x < plotStart || middle === undefined || context.strokeStyle !== color) return
      lo = Math.min(lo, y)
      hi = Math.max(hi, y)
      canvas.dataset.traceOffset = String((lo + hi) / 2 - middle)
    }
    context.moveTo = (x, y) => { record(x, y); moveTo.call(context, x, y) }
    context.lineTo = (x, y) => { record(x, y); lineTo.call(context, x, y) }
  }, PLAYBACK_LABEL_WIDTH)
  return async () => {
    const offset = await waveform.getAttribute('data-trace-offset')
    return offset === null ? Infinity : Math.abs(Number(offset))
  }
}
