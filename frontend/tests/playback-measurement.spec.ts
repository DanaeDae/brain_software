import { expect, test, type Page } from '@playwright/test'
import { PLAYBACK_LABEL_WIDTH, PLAYBACK_RIGHT_PADDING, playbackScale } from '../src/waveform/playback'
import { enableDebugMode } from './fixtures/debugMode'

test.use({ deviceScaleFactor: 2 })

test('周期测量按实测频率计算完整周期，短选区只测框内峰峰值', async ({ page }) => {
  await page.goto('/#/login')
  const results = await page.evaluate(async () => {
    // @ts-expect-error Vite 模块。
    const { measureSelection } = await import('/src/waveform/measurement.ts')
    const square = Array.from({ length: 200 }, (_, index) => {
      const cycle = Math.floor((index + 20) / 40)
      const amplitude = [20, 40, 60, 80, 80, 80][cycle]!
      return 110 + ((index + 20) % 40 < 20 ? amplitude : -amplitude)
    })
    const sine = Array.from({ length: 200 }, (_, index) => 22 + 30 * Math.sin(2 * Math.PI * index / 50))
    const offsetFrequency = Array.from({ length: 500 }, (_, index) =>
      Math.sin(2 * Math.PI * 10.15 * index / 250 + 0.3) >= 0 ? 50 : -50)
    const ramp = Array.from({ length: 200 }, (_, index) => index)
    const measure = (values: number[], startSample: number, endSample: number, breakSamples: number[] = [], position = values.length, rate = 500) => {
      const chunks = [values.slice(0, 67), values.slice(67)].map((eeg, index) => ({
        first_sample_index: index ? 67 : 0, sample_count: eeg.length, eeg: [eeg],
      }))
      return measureSelection({ startSample, endSample, channels: [0] }, chunks, ['CH1'], rate, undefined,
        { position, breakSamples })
    }
    return {
      square: measure(square, 15, 114),
      aligned: measure(square, 20, 180),
      offsetFrequency: measure(offsetFrequency, 5, 495, [], 500, 250),
      sine: measure(sine, 10, 160),
      short: measure(square, 37, 43),
      partial: measure(square, 15, 74),
      unknown: measure(ramp, 10, 110),
      future: measure(sine, 0, 21, [], 21),
      gap: measure(sine, 10, 160, [67]),
    }
  })
  expect(results.square).toMatchObject({ amplitude: 100, periodic: { cycles: 2 } })
  expect(results.square.periodic.frequencyHz).toBeCloseTo(12.5, 1)
  expect(results.aligned).toMatchObject({ amplitude: 130, periodic: { cycles: 4 } })
  expect(results.offsetFrequency.periodic.frequencyHz).toBeCloseTo(10.15, 1)
  expect(results.sine.periodic.cycles).toBe(2)
  expect(results.sine.periodic.frequencyHz).toBeCloseTo(10, 1)
  expect(results.sine.amplitude).toBeCloseTo(59.88, 1)
  expect(results.short).toMatchObject({ amplitude: 80, periodic: { cycles: 0 } })
  expect(results.short.periodic.frequencyHz).toBeCloseTo(12.5, 1)
  expect(results.partial).toMatchObject({ amplitude: 80, periodic: { cycles: 1 } })
  expect(results.unknown).toMatchObject({ amplitude: 99, periodic: { cycles: 0 } })
  expect(results.unknown.periodic.frequencyHz).toBeUndefined()
  expect(results.future.periodic.frequencyHz).toBeUndefined()
  expect(results.gap).toBeNull()
})

test('计算：多通道峰峰值与84采样间隔时长，部分行重叠和反向拖动', async ({ page }) => {
  await page.goto('/#/login')
  const result = await page.evaluate(async (plotStart) => {
    // @ts-expect-error Vite 在浏览器测试中提供 TypeScript 模块。
    const { selectMeasurement, measureSelection, formatMeasurement } = await import('/src/waveform/measurement.ts')
    // @ts-expect-error Vite 在浏览器测试中提供 TypeScript 模块。
    const { montageChannelOrder, montageElectrodeNames, createDefaultMontage } = await import('/src/waveform/montage.ts')
    const chunk = { first_sample_index: 0, sample_count: 2500, eeg: [[35, -25], [52, -34], [20, -18]].map(pair => Array.from({ length: 2500 }, (_, i) => pair[i % 2]!)) }
    const display = { ...chunk, position: 2500, visibleChannels: [0, 1, 2], sensitivity: 50, seconds: 10,
      layout: { rowHeight: 100, padding: 16 }, viewport: { width: plotStart + 1008, height: 400, top: 0, left: 0 } }
    const anchor = { x: plotStart, y: 115 }; const cursor = { x: plotStart + 33.6, y: 217 }
    const selection = selectMeasurement(display, 250, anchor, cursor)!
    const measured = measureSelection(selection, [chunk], ['Fp1', 'Fp2', 'F3'], 250)!
    const order = montageChannelOrder({
      id: 'swap', version: 1, name: 'swap', channel_count: 32, reference_mode: 'ears', custom_reference: null,
      electrodes: ['Cz', 'CPz', 'Fz', 'AFz', 'C3', 'C4', 'CP3', 'CP4', 'FC3', 'FC4', 'Fpz', 'FCz', 'T7', 'T8', 'Pz', 'Oz', 'Fp1', 'Fp2', 'F3', 'F4', 'F7', 'F8', 'FT7', 'FT8', 'TP7', 'TP8', 'P3', 'P4', 'O1', 'O2', 'P7', 'P8'],
    }, 3)
    const swapped = measureSelection(selection, [chunk], ['CH1', 'CH2', 'CH3'], 250, order)!
    const scheme = createDefaultMontage()
    // A scheme for a larger device can refer to rows unavailable in this recording.
    ;[scheme.electrodes[0], scheme.electrodes[16]] = [scheme.electrodes[16]!, scheme.electrodes[0]!]
    const fallbackNames = montageElectrodeNames(montageChannelOrder(scheme, 8))
    return { electrodeNames: montageElectrodeNames(order), fallbackNames, selection, reversed: selectMeasurement(display, 250, cursor, anchor), measured, swapped, text: formatMeasurement(measured) }
  }, PLAYBACK_LABEL_WIDTH)
  expect(result.electrodeNames).toEqual(['Cz', 'CPz', 'Fz'])
  expect(result.fallbackNames[0]).toBe('CPz')
  expect(result.selection.channels).toEqual([0, 1, 2])
  expect(result.reversed).toEqual(result.selection)
  expect(result.measured).toEqual({ channel: 1, name: 'Fp2', amplitude: 86, durationMs: 336 })
  expect(result.swapped).toEqual({ channel: 0, name: 'CH1', amplitude: 86, durationMs: 336 })
  expect(result.text).toEqual({ amplitude: '最大幅值(Fp2)：86 µV', duration: '时长：336 ms' })
})

test('计算：跨块、重复块、缺失数据、未播放样本和并列通道', async ({ page }) => {
  await page.goto('/#/login')
  const results = await page.evaluate(async (plotStart) => {
    // @ts-expect-error Vite 模块。
    const { selectMeasurement, measureSelection } = await import('/src/waveform/measurement.ts')
    const a = { first_sample_index: 0, sample_count: 2, eeg: [[35, -25], [52, -34]] }
    const b = { first_sample_index: 2, sample_count: 2, eeg: [[10, -10], [0, 1e9]] }
    const display = { ...a, position: 3.8, visibleChannels: [1, 0], sensitivity: 1, seconds: 1,
      layout: { rowHeight: 50, padding: 16 }, viewport: { width: plotStart + 1008, height: 200, top: 0, left: 0 } }
    const s = selectMeasurement(display, 250, { x: plotStart, y: 16 }, { x: plotStart + 1000, y: 116 })!
    const names = ['Fp1', 'Fp2']
    const measure = (chunks: typeof a[]) => measureSelection(s, chunks, names, 250)
    return { start: s.startSample, end: s.endSample, correct: measure([a, b]), duplicate: measure([a, a, b]),
      gap: measure([b]), invalid: measure([a, { ...b, eeg: [[NaN, 0], [0, 0]] }]),
      tie: measure([{ ...a, eeg: [[52, -34], [52, -34]] }, { ...b, eeg: [[0, 0], [0, 0]] }]) }
  }, PLAYBACK_LABEL_WIDTH)
  expect(results.start).toBe(0); expect(results.end).toBe(3)
  expect(results.correct?.amplitude).toBe(86)
  expect(results.duplicate).toEqual(results.correct)
  expect(results.gap).toBeNull(); expect(results.invalid).toBeNull()
  expect(results.tie?.channel).toBe(0)
})

test('计算：排除留白、时间轴、零面积和不足两样本，滚动命中原通道', async ({ page }) => {
  await page.goto('/#/login')
  const results = await page.evaluate(async () => {
    // @ts-expect-error Vite 模块。
    const { selectMeasurement } = await import('/src/waveform/measurement.ts')
    const display = { first_sample_index: 0, sample_count: 2500, eeg: [], position: 2500,
      visibleChannels: [1, 7, 31], sensitivity: 50, seconds: 10, layout: { rowHeight: 50, padding: 16 },
      viewport: { width: 1168, height: 200, top: 50, left: 0 } }
    const s = (x: number, y: number, endX: number, endY: number) => selectMeasurement(display, 250, { x, y }, { x: endX, y: endY })
    return { label: s(100, 20, 300, 40), padding: s(200, 0, 300, 12), footer: s(200, 170, 300, 190),
      zero: s(200, 20, 200, 70), tiny: s(200, 20, 200.1, 70), row: s(200, 16, 300, 66),
      outside: s(200, 16, 5000, 5000) }
  })
  for (const key of ['label', 'padding', 'footer', 'zero', 'tiny'] as const) expect(results[key]).toBeNull()
  expect(results.row?.channels).toEqual([7])
  expect(results.outside?.channels).toEqual([7, 31])
  expect(results.outside!.left + results.outside!.width).toBe(1160)
  expect(results.outside!.top + results.outside!.height).toBe(116)
})

async function openPlayback(page: Page, channels = 8, longName = false, debug = false) {
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill(debug ? 'admin' : 'demo')
  await page.getByLabel('密码', { exact: true }).fill(debug ? 'Admin123456' : 'Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/workstation/)
  if (debug) await enableDebugMode(page)
  const record = { id: 999, patient_id: 'measure', patient_name: '测量测试', eeg_number: 'MEASURE-TEST', sample_rate: 250, channel_count: channels, source_type: 'synthetic', available: true, recorded_at: 1793750400, duration_seconds: 20, filename: 'test.eegrecord.zip' }
  await page.route('**/api/patients/records?*', route => route.fulfill({ json: { items: [record], total: 1, page: 1, page_size: 20 } }))
  await page.route('**/api/patients/measure/records/999/markers**', route => route.request().method() === 'GET' ? route.fulfill({ json: { items: [], next_cursor: null } }) : route.fallback())
  await page.route('**/api/patients/measure/records/999/playback', route => route.fulfill({ json: { patient_name: '测量测试', eeg_number: record.eeg_number, gain: 8, sample_count: 5000, duration_seconds: 20, first_timestamp: record.recorded_at, descriptor: { sample_rate_hz: 250, channels: Array.from({ length: channels }, (_, i) => ({ id: `CH${i + 1}`, name: longName ? `长通道名称${i + 1}重复文字用于边界测试` : ['Fp1', 'Fp2', 'F3'][i] || `CH${i + 1}`, unit: 'µV' })), capabilities: {} } } }))
  await page.route('**/api/patients/measure/records/999/playback/samples?*', route => {
    const query = new URL(route.request().url()).searchParams
    const start = Number(query.get('start_sample')); const count = Math.min(Number(query.get('count')), 5000 - start)
    return route.fulfill({ json: { first_sample_index: start, sample_count: count, eeg: Array.from({ length: channels }, (_, c) => Array.from({ length: count }, (_, i) => c === 1 ? 9 + 43 * Math.cos((start + i + c) * Math.PI / 10) : 5 + 30 * Math.cos((start + i + c) * Math.PI / 10))) } })
  })
  await page.getByRole('menuitem', { name: '数据管理', exact: true }).click()
  await page.getByRole('row').filter({ hasText: 'MEASURE-TEST' }).getByRole('button', { name: '回放', exact: true }).click()
  const dialog = page.getByRole('main', { name: '数据回放', exact: true })
  await expect(dialog.locator('.playback-wave-scroll')).toHaveAttribute('aria-busy', 'false')
  await expect(dialog.locator('.el-loading-mask')).toHaveCount(0)
  return dialog
}

async function seekEnd(page: Page) {
  const dialog = page.getByRole('main', { name: '数据回放', exact: true })
  const slider = dialog.getByRole('slider', { name: '回放位置' })
  await slider.focus(); await slider.press('End')
  await expect(dialog.getByTestId('playback-time')).toHaveText('00:20 / 00:20')
  await expect(dialog.locator('.playback-wave-scroll')).toHaveAttribute('aria-busy', 'false')
  await expect(dialog.locator('.el-loading-mask')).toHaveCount(0)
}

test('回放校准读取失败使用顶部提示，同步恢复后收起', async ({ page }, info) => {
  const calibrations = '**/api/settings/screen-calibrations'
  await page.route(calibrations, route => route.fulfill({ status: 503, json: {} }))
  const playback = await openPlayback(page)
  const alert = page.locator('.el-message--warning').filter({ hasText: '当前尺寸未确认' })
  await expect(alert).toBeVisible()
  await expect(playback.getByRole('alert').filter({ hasText: '当前尺寸未确认' })).toHaveCount(0)
  const events = (await playback.getByRole('group', { name: '事件标记', exact: true }).boundingBox())!
  const plot = (await playback.locator('.playback-wave-scroll').boundingBox())!
  expect(plot.y - (events.y + events.height)).toBe(16)
  await alert.screenshot({ path: info.outputPath('playback-calibration-warning.png'), animations: 'disabled' })

  await page.setViewportSize({ width: 390, height: 900 })
  await expect(page.getByRole('button', { name: '重试屏幕校准', exact: true })).toHaveCount(0)
  await expect(alert).toBeInViewport({ ratio: 1 })
  await expect.poll(() => alert.evaluate(el => el.scrollWidth - el.clientWidth)).toBe(0)
  await alert.screenshot({ path: info.outputPath('narrow-calibration-warning.png'), animations: 'disabled' })
  await page.unroute(calibrations)
  const recovered = page.waitForResponse(response => response.url().endsWith('/api/settings/screen-calibrations') && response.ok())
  await page.evaluate(() => window.dispatchEvent(new Event('focus')))
  await recovered
  await expect(alert).toHaveCount(0)
  await expect(playback.locator('canvas')).toBeVisible()
})

test('点测量显示波形坐标，双击圆点跟随采样点且关闭回放后清除', async ({ page }, info) => {
  const dialog = await openPlayback(page)
  const markerWrites: string[] = []
  page.on('request', request => {
    if (request.method() !== 'GET' && new URL(request.url()).pathname.includes('/records/999/markers')) markerWrites.push(request.method())
  })
  const canvas = dialog.getByLabel('脑电回放波形', { exact: true })
  await dialog.getByRole('combobox', { name: '显示时间窗' }).press('ArrowDown')
  await page.getByRole('option', { name: '0.1 秒', exact: true }).click()
  await seekEnd(page)
  await dialog.getByRole('slider', { name: '回放位置' }).blur()
  await dialog.getByRole('button', { name: '框选测量', exact: true }).hover()
  const tooltip = page.getByRole('tooltip', { name: '框选测量', exact: true })
  await expect(tooltip).toBeVisible()
  const tooltipColor = await tooltip.evaluate(element => getComputedStyle(element).backgroundColor)
  const box = (await canvas.boundingBox())!
  const rowHeight = Math.max(28, (box.height - 104) / 8)
  const x = box.x + PLAYBACK_LABEL_WIDTH + playbackScale(box.width, 10).plotWidth * 0.2 + 3
  const y = box.y + 40 + rowHeight / 2 - (35 * 8 / 12) / 50 * 96 / 25.4
  await page.mouse.move(x, y + 20)
  await expect(dialog.locator('.waveform-point-time')).toHaveCount(0)
  await page.mouse.move(x, y)
  const coordinates = dialog.locator('.waveform-point-label')
  await expect(coordinates.locator('span')).toHaveText(['纵坐标：23.3uV', '横坐标：-0.080s'])
  await expect(dialog.locator('.waveform-point-guide')).toHaveCount(2)
  await expect(coordinates).toBeVisible()
  await expect(coordinates).toHaveCSS('background-color', tooltipColor)
  await expect(dialog.locator('.waveform-point-guide.horizontal')).toHaveCSS('border-top-color', tooltipColor)
  await expect(dialog.locator('.waveform-point-guide.vertical')).toHaveCSS('border-left-color', tooltipColor)
  await expect.poll(async () => (await coordinates.boundingBox())!.x - x).toBeCloseTo(8, 0)
  const nearRight = box.x + PLAYBACK_LABEL_WIDTH + playbackScale(box.width, 10).plotWidth * 0.96 + 3
  await page.mouse.move(nearRight, y)
  await expect(dialog.locator('.waveform-point-time')).toHaveText('横坐标：-0.004s')
  await expect.poll(async () => {
    const popup = (await coordinates.boundingBox())!
    return nearRight - popup.x - popup.width
  }).toBeCloseTo(8, 0)
  await page.mouse.move(x, y)
  await page.screenshot({ path: info.outputPath('playback-point-coordinates.png'), animations: 'disabled' })
  const point = dialog.getByRole('img', { name: '临时测量点' })
  await page.mouse.dblclick(x, y)
  await expect(point).toHaveCount(1)
  await expect(point).toHaveCSS('background-color', tooltipColor)
  await expect(coordinates).toHaveCount(0)
  await expect(dialog.locator('.waveform-point-guide')).toHaveCount(0)
  await page.screenshot({ path: info.outputPath('playback-point-measurement.png'), animations: 'disabled' })
  await page.mouse.move(x, y + rowHeight)
  await expect(dialog.locator('.waveform-point-amplitude')).toHaveText('纵坐标：33.3uV')
  await expect(point).toHaveCount(1)
  await page.mouse.move(x, box.y - 5)
  await expect(dialog.locator('.waveform-point-guide')).toHaveCount(0)
  const original = (await point.boundingBox())!.x
  await dialog.getByRole('slider', { name: '回放位置' }).press('ArrowLeft')
  await expect.poll(async () => (await point.boundingBox())?.x ?? 0).toBeGreaterThan(original + 8)
  await page.getByRole('button', { name: '返回数据管理', exact: true }).click()
  await page.getByRole('row').filter({ hasText: 'MEASURE-TEST' }).getByRole('button', { name: '回放', exact: true }).click()
  await seekEnd(page)
  await expect(point).toHaveCount(0)
  expect(markerWrites).toEqual([])
})

async function drawSelection(page: Page, reverse = false, channelCount = 8) {
  const dialog = page.getByRole('main', { name: '数据回放', exact: true })
  await expect(dialog.locator('.el-loading-mask')).toHaveCount(0)
  const canvas = (await dialog.locator('canvas').boundingBox())!
  const row = Math.max(28, (canvas.height - 104) / Math.min(16, channelCount))
  const a = { x: canvas.x + PLAYBACK_LABEL_WIDTH + playbackScale(canvas.width, 10).plotWidth * 0.2, y: canvas.y + 40 + row - 1 }
  const b = { x: a.x + playbackScale(canvas.width, 10).plotWidth * 0.0336, y: canvas.y + 40 + row * 2 + 1 }
  await page.mouse.move(reverse ? b.x : a.x, reverse ? b.y : a.y)
  await page.mouse.down()
  await page.mouse.move(reverse ? a.x : b.x, reverse ? a.y : b.y, { steps: 5 })
  await page.mouse.up()
}

test('暗门回放标题切换周期测量并显示实测频率', async ({ page }, info) => {
  const playback = await openPlayback(page, 8, false, true)
  const title = playback.getByRole('button', { name: '显示参数', exact: true })
  await expect(title).toHaveAttribute('aria-pressed', 'false')
  await expect(title).toHaveCSS('font-weight', '700')
  const originalColor = await title.evaluate(element => getComputedStyle(element).color)
  await title.press('Enter')
  await expect(title).toHaveAttribute('aria-pressed', 'true')
  await expect(title).not.toHaveCSS('color', originalColor)
  await expect(title).toHaveCSS('font-weight', '400')
  await seekEnd(page)
  await playback.getByRole('button', { name: '框选测量', exact: true }).click()
  await drawSelection(page)
  const result = playback.getByRole('status', { name: '测量结果', exact: true })
  await expect(result).toContainText('峰峰值均值(CH2)：86 µV')
  await expect(result).toContainText('实测频率：12.5 Hz')
  await expect(result).toContainText(/完整周期：[234]/)
  await page.screenshot({ path: info.outputPath('playback-periodic-measurement.png'), animations: 'disabled' })
  await title.press('Enter')
  await expect(title).toHaveAttribute('aria-pressed', 'false')
  await expect(title).toHaveCSS('color', originalColor)
  await expect(title).toHaveCSS('font-weight', '700')
  await expect(result).toHaveCount(0)
  await drawSelection(page)
  await expect(result).toContainText('最大幅值(CH2)：86 µV')
})

test('交互：开启自动暂停、峰峰值结果、反向框选、框外清除及退出', async ({ page }, info) => {
  const dialog = await openPlayback(page)
  const ruler = dialog.getByRole('button', { name: '框选测量', exact: true })
  await dialog.getByRole('button', { name: '播放', exact: true }).click()
  await ruler.click()
  await expect(dialog.getByRole('button', { name: '播放', exact: true })).toBeVisible()
  await expect(ruler).toHaveAttribute('aria-pressed', 'true')
  await expect(ruler).toHaveCSS('background-color', 'rgb(235, 240, 255)')
  await seekEnd(page)
  await drawSelection(page)
  const result = dialog.getByRole('status', { name: '测量结果', exact: true })
  await expect(result).toContainText('最大幅值(CH2)：86 µV')
  await expect(result).toContainText('时长：336 ms')
  await page.screenshot({ path: info.outputPath('measurement-result.png') })
  const timeFormat = dialog.getByRole('switch', { name: '显示时间形式' })
  await timeFormat.press('Space')
  await expect(timeFormat).toHaveAttribute('aria-checked', 'true')
  await expect(result).toContainText('时长：336 ms')
  await drawSelection(page, true)
  await expect(result).toContainText('时长：336 ms')
  await page.getByLabel('面包屑').getByText('数据回放', { exact: true }).click()
  await expect(result).toHaveCount(0)
  await expect(ruler).toHaveAttribute('aria-pressed', 'true')
  await drawSelection(page)
  await ruler.click()
  await expect(ruler).toHaveAttribute('aria-pressed', 'false')
  await expect(result).toHaveCount(0)
  await drawSelection(page)
  await expect(result).toHaveCount(0)
  await page.screenshot({ path: info.outputPath('measurement-disabled.png') })
  await ruler.click(); await drawSelection(page)
  await page.keyboard.press('Escape')
  await expect(dialog).toBeVisible()
  await expect(ruler).toHaveAttribute('aria-pressed', 'false')
  await ruler.click(); await drawSelection(page)
  await dialog.getByRole('button', { name: '播放', exact: true }).click()
  await expect(dialog.getByRole('button', { name: '暂停', exact: true })).toBeVisible()
  await expect(ruler).toHaveAttribute('aria-pressed', 'false')
})

test('交互：参数、定位、滚动和窗口变化清除，未播放与取消不产生结果', async ({ page }) => {
  const dialog = await openPlayback(page)
  const ruler = dialog.getByRole('button', { name: '框选测量', exact: true })
  const result = dialog.getByRole('status', { name: '测量结果', exact: true })
  await ruler.click(); await drawSelection(page)
  await expect(result).toHaveCount(0)
  await seekEnd(page)
  for (const action of ['sensitivity', 'window', 'resize', 'seek', 'cancel']) {
    await drawSelection(page)
    await expect(result).toBeVisible()
    if (action === 'sensitivity') { const input = dialog.getByRole('spinbutton', { name: '灵敏度' }); await input.fill('25'); await input.blur() }
    if (action === 'window') { await dialog.getByRole('combobox', { name: '显示时间窗', exact: true }).press('ArrowDown'); await page.getByRole('option', { name: '15 秒', exact: true }).click() }
    if (action === 'resize') await page.setViewportSize({ width: 1400, height: 1000 })
    if (action === 'seek') { const slider = dialog.getByRole('slider', { name: '回放位置' }); await slider.focus(); await slider.press('ArrowLeft') }
    if (action === 'cancel') {
      const canvas = (await dialog.locator('canvas').boundingBox())!
      await page.mouse.move(canvas.x + 300, canvas.y + 200); await page.mouse.down()
      await page.mouse.move(canvas.x + 350, canvas.y + 300)
      const layer = dialog.locator('.playback-measure-layer')
      expect(await layer.evaluate(el => el.hasPointerCapture(1))).toBe(true)
      await layer.dispatchEvent('pointercancel', { pointerId: 1 })
      expect(await layer.evaluate(el => el.hasPointerCapture(1))).toBe(false)
      await page.mouse.up()
    }
    await expect(result).toHaveCount(0)
    await expect(ruler).toHaveAttribute('aria-pressed', 'true')
  }
})

test('几何：32通道滚动后命中原通道、拖出边界及窄屏长名称', async ({ page }, info) => {
  const dialog = await openPlayback(page, 32, true)
  await seekEnd(page)
  await dialog.getByRole('button', { name: '框选测量', exact: true }).click()
  await dialog.locator('.playback-wave-scroll').evaluate(async el => { el.scrollTop = el.scrollHeight; await new Promise<void>(resolve => requestAnimationFrame(() => resolve())) })
  const canvas = (await dialog.locator('canvas').boundingBox())!
  await page.mouse.move(canvas.x + canvas.width - 100, canvas.y + canvas.height - 100)
  await page.mouse.down()
  await page.mouse.move(canvas.x + canvas.width + 20, canvas.y + canvas.height + 20, { steps: 5 })
  await page.mouse.up()
  const result = dialog.getByRole('status', { name: '测量结果', exact: true })
  await expect(result).toContainText('最大幅值(CH32)：60 µV')
  await page.screenshot({ path: info.outputPath('measurement-32-scrolled.png') })
  await page.setViewportSize({ width: 720, height: 900 })
  // 等待 ResizeObserver 更新画布尺寸，再取窄屏坐标。
  await expect.poll(() => dialog.locator('canvas').evaluate(el => el.clientWidth)).toBeLessThan(720)
  await dialog.locator('.playback-wave-scroll').evaluate(async el => { el.scrollTop = el.scrollHeight; await new Promise<void>(resolve => requestAnimationFrame(() => resolve())) })
  const narrow = (await dialog.locator('canvas').boundingBox())!
  await page.mouse.move(narrow.x + narrow.width - 100, narrow.y + narrow.height - 90)
  await page.mouse.down()
  await page.mouse.move(narrow.x + narrow.width - 10, narrow.y + narrow.height - 66, { steps: 5 })
  await page.mouse.up()
  await expect(result).toBeVisible()
  const label = (await result.boundingBox())!
  expect(label.x).toBeGreaterThanOrEqual(narrow.x + PLAYBACK_LABEL_WIDTH)
  expect(label.x + label.width).toBeLessThanOrEqual(narrow.x + narrow.width - PLAYBACK_RIGHT_PADDING + 1)
  expect(label.y + label.height).toBeLessThanOrEqual(narrow.y + narrow.height - 64 + 1)
  await page.screenshot({ path: info.outputPath('measurement-narrow.png'), fullPage: true })
})


test('交互：校准和通道应用清理测量，隐藏后保留通道身份', async ({ page }) => {
  const dialog = await openPlayback(page)
  await seekEnd(page)
  const ruler = dialog.getByRole('button', { name: '框选测量', exact: true })
  const result = dialog.getByRole('status', { name: '测量结果', exact: true })
  await ruler.click(); await drawSelection(page)
  await expect(result).toContainText('最大幅值(CH2)：86 µV')
  await page.evaluate(async () => {
    // @ts-expect-error Vite 模块。
    const { saveScreenCalibration, screenCalibrationContext } = await import('/src/waveform/screenCalibration.ts')
    await saveScreenCalibration(screenCalibrationContext(), { horizontal: 5, vertical: 5 })
  })
  await expect(result).toHaveCount(0)
  await expect(ruler).toHaveAttribute('aria-pressed', 'true')
  const channelPicker = dialog.getByRole('combobox', { name: '显示通道', exact: true })
  await channelPicker.press('ArrowDown')
  const selectAll = page.getByText('全选', { exact: true })
  await selectAll.click()
  for (const name of ['01 CH1', '02 CH2', '08 CH8']) await page.getByRole('option', { name, exact: true }).click()
  await channelPicker.press('Escape')
  await dialog.getByRole('button', { name: '应用', exact: true }).click()
  await drawSelection(page, false, 3)
  await expect(result).toContainText('最大幅值(CH2)：86 µV')
  // 通过键盘触发提交，避免框外指针点击掩盖实际参数变化的清理逻辑。
  for (const key of ['ArrowDown', 'Home', 'ArrowDown', 'Enter', 'Escape']) await channelPicker.press(key)
  await expect(result).toHaveCount(0)
  await dialog.getByRole('button', { name: '应用', exact: true }).focus()
  await page.keyboard.press('Enter')
  await expect(result).toHaveCount(0)
  await drawSelection(page, false, 2)
  await expect(result).toContainText('最大幅值(CH1)：60 µV')
  await channelPicker.press('ArrowDown')
  await selectAll.click()
  await selectAll.click()
  await channelPicker.press('Escape')
  await dialog.getByRole('button', { name: '应用', exact: true }).click()
  await expect(ruler).toBeDisabled()
  await expect(result).toHaveCount(0)
  await page.getByRole('button', { name: '返回数据管理', exact: true }).click()
  await expect(dialog).toHaveCount(0)
})

test('几何：第一通道的结果放在框外，不遮挡选中的波形', async ({ page }, info) => {
  const dialog = await openPlayback(page)
  await seekEnd(page)
  await dialog.getByRole('button', { name: '框选测量', exact: true }).click()
  const canvas = (await dialog.locator('canvas').boundingBox())!
  const row = (canvas.height - 104) / 8
  await page.mouse.move(canvas.x + PLAYBACK_LABEL_WIDTH + playbackScale(canvas.width, 10).plotWidth * 0.2, canvas.y + 42)
  await page.mouse.down()
  await page.mouse.move(canvas.x + PLAYBACK_LABEL_WIDTH + playbackScale(canvas.width, 10).plotWidth * 0.5, canvas.y + 40 + row - 2, { steps: 5 })
  await page.mouse.up()
  const result = dialog.getByRole('status', { name: '测量结果', exact: true })
  await expect(result).toContainText('最大幅值(CH1)：60 µV')
  const box = (await dialog.locator('.playback-measure-box').boundingBox())!
  const label = (await result.boundingBox())!
  expect(label.y, '首通道上方不足时应将文字放到框下方').toBeGreaterThanOrEqual(box.y + box.height + 8)
  expect(label.x).toBeGreaterThanOrEqual(canvas.x + PLAYBACK_LABEL_WIDTH)
  expect(label.x + label.width).toBeLessThanOrEqual(canvas.x + canvas.width - PLAYBACK_RIGHT_PADDING + 1)
  await page.screenshot({ path: info.outputPath('measurement-first-channel.png') })
})

test('几何：选框保留淡蓝半透明填充，不显示描边', async ({ page }) => {
  const dialog = await openPlayback(page)
  await seekEnd(page)
  await dialog.getByRole('button', { name: '框选测量', exact: true }).click()
  await drawSelection(page)
  const style = await dialog.locator('.playback-measure-box').evaluate(el => {
    const styles = getComputedStyle(el)
    const canvas = document.createElement('canvas'); canvas.width = 1; canvas.height = 1
    const ctx = canvas.getContext('2d')!
    ctx.fillStyle = styles.backgroundColor; ctx.fillRect(0, 0, 1, 1)
    return { rgba: Array.from(ctx.getImageData(0, 0, 1, 1).data), opacity: styles.opacity, border: styles.borderTopWidth }
  })
  expect(style.rgba[3]).toBeGreaterThan(0)
  expect(style.rgba[3]).toBeLessThan(80)
  expect(style.rgba[2]).toBeGreaterThan(style.rgba[0]!)
  expect(style.opacity).toBe('1')
  expect(style.border).toBe('0px')
})

test('布局：患者信息位于右栏，尺子位于波形上方，窄屏仍可操作', async ({ page }, info) => {
  const dialog = await openPlayback(page)
  const main = dialog.getByRole('region', { name: '脑电回放', exact: true })
  const settings = dialog.getByRole('complementary', { name: '显示参数', exact: true })
  const ruler = main.getByRole('button', { name: '框选测量', exact: true })
  await expect(ruler).toBeVisible()
  await expect(ruler).toHaveCSS('background-color', 'rgb(242, 245, 255)')
  await expect(ruler).toHaveCSS('border-radius', '6px')
  await expect(ruler).toHaveCSS('width', '32px')
  await expect(ruler.locator('img')).toHaveCSS('width', '24px')
  await expect(settings.getByText('MEASURE-TEST', { exact: true })).toBeVisible()
  await expect(settings.getByText('测量测试', { exact: true })).toBeVisible()
  await expect(settings.getByRole('heading', { name: '显示参数' })).toHaveCSS('font-size', '20px')
  await expect(settings).toHaveCSS('width', '360px')
  await expect(settings.getByRole('combobox', { name: '显示通道' })).toBeVisible()
  await expect(settings.getByRole('spinbutton', { name: '扫描速度' })).toBeVisible()
  await expect(settings.getByRole('button', { name: '应用', exact: true })).toHaveCSS('background-color', 'rgb(42, 110, 233)')
  await ruler.click({ trial: true }) // 等待弹窗入场结束，再比较同一布局的几何位置。
  const left = (await main.boundingBox())!
  const right = (await settings.boundingBox())!
  const tool = (await ruler.boundingBox())!
  const wave = (await main.locator('.playback-wave-scroll').boundingBox())!
  const events = (await main.getByRole('group', { name: '事件标记', exact: true }).boundingBox())!
  const header = (await page.getByLabel('顶部操作栏').boundingBox())!
  expect(events.y - (header.y + header.height)).toBe(16)
  expect(wave.y - (events.y + events.height)).toBe(16)
  expect(Math.abs(tool.x + tool.width - left.x - left.width)).toBeLessThanOrEqual(1)
  expect(right.x).toBeGreaterThanOrEqual(left.x + left.width + 24)
  expect(Math.abs(right.y - left.y)).toBeLessThanOrEqual(1)
  expect(tool.y + tool.height).toBeLessThanOrEqual(wave.y - 16 + 1)
  await seekEnd(page)
  await ruler.click(); await drawSelection(page)
  await expect(dialog.getByRole('status', { name: '测量结果', exact: true })).toBeVisible()
  await page.screenshot({ path: info.outputPath('measurement-left-right-layout.png') })
  await page.setViewportSize({ width: 720, height: 900 })
  const narrowMain = (await main.boundingBox())!
  const narrowTool = (await ruler.boundingBox())!
  const narrowSettings = (await settings.boundingBox())!
  expect(Math.abs(narrowTool.x + narrowTool.width - narrowMain.x - narrowMain.width)).toBeLessThanOrEqual(1)
  expect(narrowSettings.y).toBeGreaterThanOrEqual(narrowMain.y + narrowMain.height)
  await expect(dialog.getByRole('button', { name: '应用', exact: true })).toBeVisible()
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.screenshot({ path: info.outputPath('measurement-left-right-narrow.png'), fullPage: true })
  const channels = settings.getByRole('combobox', { name: '显示通道' })
  await channels.scrollIntoViewIfNeeded()
  await channels.press('ArrowDown')
  await page.getByRole('option', { name: '01 CH1', exact: true }).click()
  await expect(dialog.locator('canvas')).toHaveAttribute('data-channel-count', '7')
  await channels.press('Escape')
})


test('显示通道点选、全选和清空立即生效，恢复默认按钮靠右', async ({ page }, info) => {
  const dialog = await openPlayback(page)
  const canvas = dialog.locator('canvas')
  const channelPicker = dialog.getByRole('combobox', { name: '显示通道', exact: true })
  const selectAll = page.getByRole('checkbox', { name: '全选', exact: true })
  const selectAllLabel = page.getByText('全选', { exact: true })
  const actionRightGap = () => dialog.locator('.playback-apply').evaluate(el =>
    Math.abs(el.getBoundingClientRect().right - el.lastElementChild!.getBoundingClientRect().right))
  await expect(canvas).toHaveAttribute('data-channel-count', '8')
  await channelPicker.press('ArrowDown')
  await page.getByRole('option', { name: '01 CH1', exact: true }).click()
  await expect(canvas).toHaveAttribute('data-channel-count', '7')
  await expect(selectAll).toHaveJSProperty('indeterminate', true)
  await expect(page.locator('.el-select-dropdown__header', { has: selectAll })).toHaveCSS('background-color', 'rgb(245, 246, 247)')
  await expect(page.getByRole('listbox', { name: '显示通道', exact: true })).toBeVisible()
  await expect.poll(actionRightGap).toBeLessThanOrEqual(1)
  await page.screenshot({ animations: 'disabled', path: info.outputPath('playback-immediate-channels.png') })
  await page.getByRole('option', { name: '01 CH1', exact: true }).click()
  await expect(canvas).toHaveAttribute('data-channel-count', '8')
  await expect(selectAll).toBeChecked()
  await channelPicker.press('Tab')
  await expect(selectAll).toBeFocused()
  await page.keyboard.press('Space')
  await expect(canvas).toHaveCount(0)
  await expect(selectAll).not.toBeChecked()
  await expect(selectAll).toHaveJSProperty('indeterminate', false)
  await expect(dialog.getByText('请选择需要显示的通道')).toBeVisible()
  await page.getByRole('option', { name: '02 CH2', exact: true }).click()
  await expect(canvas).toHaveAttribute('data-channel-count', '1')
  await selectAllLabel.click()
  await expect(canvas).toHaveAttribute('data-channel-count', '8')
  await page.keyboard.press('Escape')
  await expect(channelPicker).toBeFocused()
  await expect(channelPicker).toHaveAttribute('aria-expanded', 'false')
  await expect.poll(actionRightGap).toBeLessThanOrEqual(1)
  await dialog.getByRole('button', { name: '框选测量', exact: true }).hover()
  await expect(page.getByRole('tooltip', { name: '框选测量', exact: true })).toBeVisible()
  await expect(page.getByRole('tooltip', { name: '框选测量', exact: true })).toHaveCSS('opacity', '1')
  await page.screenshot({ animations: 'disabled', path: info.outputPath('playback-button-tooltip.png') })
})
