import { expect, test } from '@playwright/test'
import { PLAYBACK_LABEL_WIDTH } from '../src/waveform/playback'

test('标记采样点与名称带共享坐标', async ({ page }) => {
  await page.goto('/#/login')
  const result = await page.evaluate(async () => {
    // @ts-expect-error Vite模块
    const p = await import('/src/waveform/playback.ts')
    // @ts-expect-error Vite模块
    const m = await import('/src/waveform/eventMarkers.ts')
    const display = { eeg: [], first_sample_index: 0, sample_count: 5000, visibleChannels: [0,1,2,3,4,5,6,7], position: 5000, sensitivity: 50, seconds: 10, layout: p.playbackLayout(800,8,16,28,24), viewport: { width: p.PLAYBACK_LABEL_WIDTH + 1008, height: 800, top: 0, left: 0 } }
    const x = m.markerXAt(display,250,3084)
    return { top: p.playbackPlotBounds(display).top, sample: m.markerSampleAt(display,250,5000,x), x,
      unplayed: m.markerXAt(display,250,5000), empty: m.markerSampleAt({...display,position:0},250,5000,500),
      height: display.layout.height, large: p.playbackLayout(800,32,16,28,24).height }
  })
  expect(result.top).toBe(40)
  expect(result.sample).toBe(3084)
  expect(result.x).toBeCloseTo(PLAYBACK_LABEL_WIDTH + 233.6)
  expect(result.unplayed).toBeNull(); expect(result.empty).toBeNull()
  expect(result.height).toBe(800); expect(result.large).toBeGreaterThan(800)
})
