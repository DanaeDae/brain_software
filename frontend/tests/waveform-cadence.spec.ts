import { expect, test, type Page } from '@playwright/test'
import { enableDebugMode } from './fixtures/debugMode'

async function openFixturePlayback(page: Page, advancedAccess = false) {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill(advancedAccess ? 'admin' : 'demo')
  await page.getByLabel('密码', { exact: true }).fill(advancedAccess ? 'Admin123456' : 'Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  if (advancedAccess) await enableDebugMode(page)
  await page.getByRole('menuitem', { name: '数据管理', exact: true }).click()
  await page.getByRole('row').filter({ hasText: 'SIMPLAY-' }).first().getByRole('button', { name: '回放', exact: true }).click()
  const view = page.getByRole('main', { name: '数据回放' })
  await expect(view.getByRole('button', { name: '播放', exact: true })).toBeEnabled()
  return view
}

test('回放跨到预读中的下一块时沿用原请求，继续播放时不跳过等待期间的样本', async ({ page }) => {
  let unblock!: () => void
  const gate = new Promise<void>(resolve => { unblock = resolve })
  let nextBlockRequests = 0
  await page.route('**/playback/samples?*', async route => {
    const query = new URL(route.request().url()).searchParams
    if (query.get('start_sample') === query.get('count')) {
      nextBlockRequests++
      await gate
    }
    await route.continue().catch(() => { /* A canceled request may no longer exist. */ })
  })
  try {
    const view = await openFixturePlayback(page)
    await expect.poll(() => nextBlockRequests).toBe(1)
    await page.clock.install()
    await view.getByRole('button', { name: '播放', exact: true }).click()
    await page.clock.runFor(10_240)
    const slider = view.getByRole('slider', { name: '回放位置' })
    await expect(slider).toHaveAttribute('aria-valuenow', '10')
    await expect(view.locator('.playback-wave-scroll')).toHaveAttribute('aria-busy', 'true')
    await page.clock.runFor(500)
    expect(nextBlockRequests).toBe(1)
    unblock()
    await expect(view.locator('.playback-wave-scroll')).toHaveAttribute('aria-busy', 'false')
    await page.clock.runFor(80)
    const position = Number(await slider.getAttribute('aria-valuenow'))
    expect(position).toBeGreaterThan(10)
    expect(position).toBeLessThan(10.36)
  } finally {
    unblock()
  }
})

test('回放连续定位时忽略旧窗口的失败响应', async ({ page }) => {
  await page.addInitScript(() => {
    const fetch = window.fetch.bind(window)
    window.fetch = (input, options) => {
      const url = new URL(input instanceof Request ? input.url : input, location.href)
      const { pathname, searchParams } = url
      if (pathname.endsWith('/playback/samples') &&
          Number(searchParams.get('start_sample')) > Number(searchParams.get('count'))) {
        // Let the HTTP response finish even after the caller cancels this request.
        return fetch(input, { ...options, signal: undefined }).then(response => {
          const read = response.json.bind(response)
          response.json = async () => {
            const data = await read()
            const count = Number(document.documentElement.dataset.delayedPlaybackResponses ?? 0)
            document.documentElement.dataset.delayedPlaybackResponses = String(count + 1)
            return data
          }
          return response
        })
      }
      return fetch(input, options)
    }
  })
  let unblock!: () => void
  const gate = new Promise<void>(resolve => { unblock = resolve })
  let delayed = 0
  await page.route('**/playback/samples?*', async route => {
    const query = new URL(route.request().url()).searchParams
    if (Number(query.get('start_sample')) <= Number(query.get('count'))) return route.continue()
    delayed++
    await gate
    await route.fulfill({ status: 409, json: { detail: '旧窗口读取失败' } })
  })
  try {
    const view = await openFixturePlayback(page)
    const slider = view.getByRole('slider', { name: '回放位置' })
    await slider.press('End')
    await expect.poll(() => delayed).toBeGreaterThan(0)
    await expect(view.locator('.playback-wave-scroll')).toHaveAttribute('aria-busy', 'true')
    await slider.press('Home')
    await expect(slider).toHaveAttribute('aria-valuenow', '0')
    await expect(view.locator('.playback-wave-scroll')).toHaveAttribute('aria-busy', 'false')
    unblock()
    await expect.poll(() => page.evaluate(() =>
      Number(document.documentElement.dataset.delayedPlaybackResponses ?? 0),
    )).toBe(delayed)
    await expect(view.getByText('旧窗口读取失败')).toHaveCount(0)
    await expect(view.getByRole('button', { name: '播放', exact: true })).toBeEnabled()
  } finally {
    unblock()
  }
})

test('频谱在两帧样本结果之间画出中间位置，暂停后停止过渡', async ({ page }) => {
  let served = 0
  await page.route('**/playback/fft?*', async route => {
    const endSample = Number(new URL(route.request().url()).searchParams.get('end_sample'))
    served++
    if (served > 2) return
    await route.fulfill({ json: {
      end_sample: endSample, window_size: 256,
      amplitudes: Array.from({ length: 32 }, () => Array.from({ length: 129 }, () => served % 2 ? 1 : 80)),
    } })
  })
  const view = await openFixturePlayback(page, true)
  await view.getByRole('combobox', { name: '扩展图表' }).press('ArrowDown')
  await page.getByRole('option', { name: 'FFT Plot', exact: true }).click()
  const canvas = view.getByRole('img', { name: '频率与幅值图' })
  await canvas.evaluate((element: HTMLCanvasElement) => {
    const points: number[] = []
    Object.assign(element, { points })
    const context = element.getContext('2d')!
    const lineTo = context.lineTo.bind(context)
    context.lineTo = (x, y) => {
      const left = 48, right = element.clientWidth - 18, top = 14, bottom = element.clientHeight - 42
      if (x > left && x < right && y > top && y < bottom) points.push(Math.round(y))
      lineTo(x, y)
    }
  })
  const distinctHeights = () => canvas.evaluate(element => new Set((element as unknown as { points: number[] }).points).size)
  await view.getByRole('button', { name: '播放', exact: true }).click()
  // A request has a constant amplitude across all bins, so extra heights must be visual intermediates.
  await expect.poll(distinctHeights).toBeGreaterThanOrEqual(6)
  await view.getByRole('button', { name: '暂停', exact: true }).click()
  const finalPaintCount = await canvas.evaluate(element => (element as unknown as { points: number[] }).points.length)
  await page.clock.install()
  await page.clock.runFor(220)
  // Pause may draw one final exact spectrum, but it must stop scheduling intermediate paints.
  const pausedPaintCount = await canvas.evaluate(element => (element as unknown as { points: number[] }).points.length)
  expect(pausedPaintCount - finalPaintCount).toBeLessThanOrEqual(32 * 128)
})

test('回放只在首窗就绪和实际画出波形时记录各自的性能摘要', async ({ page }) => {
  const observations: Record<string, unknown>[] = []
  await page.route('**/api/diagnostics/performance', async route => {
    observations.push(route.request().postDataJSON())
    await route.fulfill({ status: 204 })
  })
  const view = await openFixturePlayback(page)
  await expect.poll(() => observations.map(row => row.operation)).toEqual(['playback_window'])
  await view.getByRole('button', { name: '播放', exact: true }).click()
  await expect.poll(() => observations.map(row => row.operation))
    .toEqual(['playback_window', 'playback_first_frame'])
  await view.getByRole('slider', { name: '回放位置' }).press('End')
  await expect.poll(() => observations.map(row => row.operation))
    .toEqual(['playback_window', 'playback_first_frame', 'playback_seek_frame'])
  expect(observations).toEqual(observations.map(row => ({
    operation: row.operation, elapsed_ms: expect.any(Number),
  })))
})
