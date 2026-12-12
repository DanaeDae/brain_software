import { expect, test } from '@playwright/test'
import { enableDebugMode } from './fixtures/debugMode'

test('授权后的回放可打开 FFT，在当前播放位置切换信号并清空', async ({ page }) => {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('admin')
  await page.getByLabel('密码', { exact: true }).fill('Admin123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await enableDebugMode(page)
  await page.getByRole('menuitem', { name: '数据管理', exact: true }).click()
  await page.getByRole('row').filter({ hasText: 'SIMPLAY-' }).first().getByRole('button', { name: '回放', exact: true }).click()
  const view = page.getByRole('main', { name: '数据回放' })
  const title = view.getByRole('heading', { name: '显示参数' })
  const entry = view.getByRole('combobox', { name: '扩展图表' })
  const plot = view.getByRole('complementary', { name: 'FFT Plot' })
  await expect(entry).toBeVisible()
  await expect(plot).toHaveCount(0)
  await entry.press('ArrowDown')
  await page.getByRole('option', { name: 'FFT Plot', exact: true }).click()
  await expect(plot.getByText('等待连续样本')).toBeVisible()
  await expect(plot.getByText('滤波', { exact: true })).toBeVisible()

  const selector = view.getByRole('slider', { name: '回放位置' })
  const filtered = page.waitForResponse(response => /\/playback\/fft\?.*source=filtered/.test(response.url())
    && !response.url().includes('end_sample=0&'))
  await selector.press('End')
  const filteredFrame = await (await filtered).json()
  expect(filteredFrame.amplitudes.length).toBeGreaterThan(0)
  await expect(plot.getByText('等待连续样本')).toBeHidden()

  const raw = page.waitForResponse(response => /\/playback\/fft\?.*source=raw/.test(response.url()))
  await plot.getByRole('combobox', { name: '信号来源' }).press('ArrowDown')
  await page.getByRole('option', { name: '原始', exact: true }).click()
  expect((await (await raw).json()).end_sample).toBe(filteredFrame.end_sample)

  const beforeEnd = page.waitForResponse(response => response.url().includes(
    `/playback/fft?end_sample=${filteredFrame.end_sample - 1}&source=raw`,
  ))
  await selector.press('ArrowLeft')
  await beforeEnd
  const nextSpectrum = page.waitForRequest('**/playback/fft?*')
  await view.getByRole('button', { name: '播放', exact: true }).click()
  expect(new URL((await nextSpectrum).url()).searchParams.get('end_sample')).toBe(String(filteredFrame.end_sample))

  await page.setViewportSize({ width: 850, height: 950 })
  const [plotBox, titleBox] = await Promise.all([plot.boundingBox(), title.boundingBox()])
  expect(plotBox!.y).toBeLessThan(titleBox!.y)
  await view.locator('.fft-plot-selector .el-select__wrapper').hover()
  await view.locator('.fft-plot-selector .el-select__clear').click()
  await expect(plot).toHaveCount(0)
  await page.reload()
  await expect(title).toBeVisible()
  await expect(entry).toBeVisible()
})

test('暗门切换三种分析图，固定纵坐标立即生效并可恢复默认', async ({ page }, info) => {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('admin')
  await page.getByLabel('密码', { exact: true }).fill('Admin123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await enableDebugMode(page)
  await page.getByRole('menuitem', { name: '数据管理', exact: true }).click()
  await page.getByRole('row').filter({ hasText: 'SIMPLAY-' }).first().getByRole('button', { name: '回放', exact: true }).click()
  const view = page.getByRole('main', { name: '数据回放' })
  const settings = view.getByRole('complementary', { name: '显示参数' })
  const entry = settings.getByRole('combobox', { name: '扩展图表' })
  const axis = settings.getByRole('combobox', { name: '纵坐标模式' })
  await expect(axis).toBeVisible()
  await expect(settings.getByText('默认', { exact: true })).toBeVisible()
  const choose = async (name: string, value: string) => {
    await view.getByRole('combobox', { name, exact: true }).press('ArrowDown')
    await page.getByRole('option', { name: value, exact: true }).click()
  }
  await choose('纵坐标模式', '固定坐标')
  const scale = settings.getByRole('combobox', { name: 'Vert Scale' })
  await expect(scale).toBeVisible()
  await choose('Vert Scale', '50 µV')
  const waveform = view.locator('canvas.eeg-waveform')
  await waveform.evaluate((canvas: HTMLCanvasElement) => {
    const context = canvas.getContext('2d')!
    const fill = context.fillText.bind(context)
    const labels: string[] = []
    Object.assign(canvas, { labels })
    context.fillText = (label, ...args) => { labels.push(label); fill(label, ...args) }
  })
  await choose('Vert Scale', '400 µV')
  await expect.poll(() => waveform.evaluate(el => (el as unknown as { labels: string[] }).labels)).toEqual(expect.arrayContaining(['+400 µV', '−400 µV']))
  await choose('Vert Scale', 'Auto')
  const cursor = view.getByRole('slider', { name: '回放位置' })
  await cursor.press('End')
  await expect(view.locator('.playback-wave-scroll')).toHaveAttribute('aria-busy', 'false')
  for (const [title, graphic] of [['Band Power', '频带功率图'], ['Head Plot', '头皮活动图'], ['Spectrogram', '双通道组时频图']]) {
    await choose('扩展图表', title!)
    const plot = view.getByRole('complementary', { name: title!, exact: true })
    await expect(plot.getByRole('img', { name: graphic! })).toBeVisible()
    await expect(plot.getByText('等待连续样本')).toBeHidden()
    if (title === 'Spectrogram') {
      await expect.poll(() => plot.getByRole('img', { name: graphic! }).evaluate((canvas: HTMLCanvasElement) => {
        const x = Math.floor((canvas.clientWidth - 17) * canvas.width / canvas.clientWidth)
        const y = Math.floor(25 * canvas.height / canvas.clientHeight)
        const [red, green, blue, alpha] = canvas.getContext('2d')!.getImageData(x, y, 1, 1).data
        return alpha === 255 && (red !== 21 || green !== 25 || blue !== 35)
      })).toBe(true)
    }
    await view.screenshot({ path: info.outputPath(`${title}.png`) })
  }
  await settings.getByRole('button', { name: '恢复默认' }).click()
  await expect(scale).toHaveCount(0)
  await expect(entry).toBeVisible()
})

test('OpenBCI 频带积分、头图极性和 Auto 坐标采用真实样本范围', async ({ page }) => {
  await page.goto('/#/login')
  const output = await page.evaluate(async () => {
    // @ts-expect-error Vite serves TypeScript modules to browser tests.
    const { bandPowers, headActivity, averageSpectrum } = await import('/src/waveform/analysis.ts')
    // @ts-expect-error Vite serves TypeScript modules to browser tests.
    const { autoVerticalBounds } = await import('/src/waveform/verticalScale.ts')
    const first = new Array(129).fill(0), second = new Array(129).fill(0)
    first[10] = 4; second[10] = 8; first[60] = 100
    const frame = { end_sample: 256, window_size: 256, amplitudes: [first, second] }
    const block = { first_sample_index: 0, sample_count: 5, eeg: [[-4, 8, -4, 8, 500], [2, -4, 2, -4, -500]] }
    const display = { ...block, position: 4, seconds: 1, visibleChannels: [0, 1], channelOrder: [1, 0] }
    return {
      power: bandPowers(frame, 256, [0, 1]),
      amplitude: averageSpectrum(frame, [0, 1])?.[10],
      activity: headActivity(display, 4, [0, 1]),
      offsetActivity: headActivity({ ...display, eeg: block.eeg.map(channel => channel.map(value => value + 100)) }, 4, [0, 1]),
      acrossGap: headActivity({ ...display, breakSamples: [2] }, 4, [0, 1]),
      auto: autoVerticalBounds(display, 4),
    }
  })
  expect(output.power).toEqual([0, 0, 10, 0, 0])
  expect(output.amplitude).toBe(6)
  expect(output.activity).toEqual([{ value: 6, polarity: 1 }, { value: 3, polarity: -1 }])
  expect(output.offsetActivity).toEqual(output.activity)
  expect(output.acrossGap).toBeUndefined()
  expect(output.auto).toEqual({ 0: { min: -4, max: 2 }, 1: { min: -4, max: 8 } })
})
