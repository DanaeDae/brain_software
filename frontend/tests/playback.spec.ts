import { expect, test } from '@playwright/test'
import { PLAYBACK_LABEL_WIDTH, PLAYBACK_RIGHT_PADDING } from '../src/waveform/playback'
import { observeFirstWaveformTrace } from './fixtures/waveformTrace'
test.use({ deviceScaleFactor: 2 })

test('历史回放在初次加载时切换短窗仍使用开头10秒作为基线，启用滤波时显示滤波结果', async ({ page }, info) => {
  const record = { id: 999, patient_id: 'test', patient_name: '回放测试', eeg_number: 'SIMPLAY-CENTER', sample_rate: 500, channel_count: 8, source_type: 'synthetic', available: true, recorded_at: 1793750400, duration_seconds: 15, filename: 'test.eegrecord.zip' }
  let filtered = false
  let holdOpening = true
  const sampleRequestSizes: number[] = []
  await page.route('**/api/patients/records?*', route => route.fulfill({ json: { items: [record], total: 1, page: 1, page_size: 20 } }))
  await page.route('**/api/patients/test/records/999/markers**', route => route.fulfill({ json: { items: [], next_cursor: null } }))
  await page.route('**/api/patients/test/records/999/playback', route => route.fulfill({ json: {
    patient_name: record.patient_name, eeg_number: record.eeg_number, gain: 12,
    preview_filters_active: filtered, sample_count: 7500, duration_seconds: 15,
    descriptor: { sample_rate_hz: 500, source_type: record.source_type, channels: Array.from({ length: 8 }, (_, i) => ({ id: `CH${i+1}`, name: `CH${i+1}`, unit: 'µV' })), capabilities: {} },
  } }))
  await page.route('**/api/patients/test/records/999/playback/samples?*', route => {
    const query = new URL(route.request().url()).searchParams
    const start = Number(query.get('start_sample'))
    const requested = Number(query.get('count'))
    sampleRequestSizes.push(requested)
    const count = Math.min(requested, 7500 - start)
    if (holdOpening && start === 0 && count === 5000) {
      // Let the window change cancel this first request before any samples arrive.
      holdOpening = false
      return
    }
    return route.fulfill({ json: { first_sample_index: start, sample_count: count, eeg: Array.from({ length: 8 }, (_, channel) =>
      Array.from({ length: count }, (_, i) => {
        const sample = i + start
        const low = i % 10 < 5
        if (sample < 500) return channel * 15 + (low ? -145 : -65)
        return channel * 15 + (sample < 5000 ? -120 : -60) + (low ? -25 : 25)
      })) } })
  })
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await page.getByRole('menuitem', { name: '数据管理', exact: true }).click()
  const open = page.getByRole('row').filter({ hasText: 'SIMPLAY-CENTER' }).getByRole('button', { name: '回放', exact: true })
  const dialog = page.getByRole('main', { name: '数据回放' })
  const timeWindow = dialog.getByRole('combobox', { name: '显示时间窗' })
  const play = dialog.getByRole('button', { name: '播放', exact: true })
  const position = dialog.getByRole('slider', { name: '回放位置' })
  const selectWindow = async (seconds: number) => {
    await timeWindow.press('ArrowDown')
    await page.getByRole('option', { name: `${seconds} 秒`, exact: true }).click()
    await expect(play).toBeEnabled()
  }
  await page.route('**/api/patients/test/records/999/playback', route => route.fulfill({ status: 503, json: {} }), { times: 1 })
  await open.click()
  const failure = page.locator('.el-message--error').filter({ hasText: '本地服务暂不可用' })
  await expect(failure).toHaveCount(1)
  await expect(page.getByRole('status', { name: '应用服务连接状态' })).toHaveCount(0)
  await expect(play).toBeDisabled()
  await expect(dialog.getByRole('alert')).toHaveCount(0)
  await expect(dialog.getByRole('button', { name: /重试|重新连接/ })).toHaveCount(0)
  await page.screenshot({ path: info.outputPath('playback-error-message.png'), animations: 'disabled' })
  await failure.locator('.el-message__closeBtn').click()
  await page.getByRole('button', { name: '返回数据管理', exact: true }).click()
  for (filtered of [false, true]) {
    const opening = filtered ? undefined : page.waitForRequest(request => {
      const url = new URL(request.url())
      return url.pathname.endsWith('/playback/samples') &&
        url.searchParams.get('start_sample') === '0' &&
        url.searchParams.get('count') === '5000' &&
        url.searchParams.get('format') === 'binary'
    })
    await open.click()
    if (opening) {
      await opening
      await expect(play).toBeDisabled()
      await selectWindow(0.1)
      await play.click()
      await expect.poll(async () => Number(await position.getAttribute('aria-valuenow'))).toBeGreaterThanOrEqual(2)
      expect(sampleRequestSizes).toContain(500)
      expect(Math.min(...sampleRequestSizes)).toBe(500)
    }
    const traceOffset = await observeFirstWaveformTrace(dialog.locator('canvas'))
    await position.press('End')
    if (filtered) await expect.poll(async () => { const offset = await traceOffset(); return Number.isFinite(offset) && offset > 5 }).toBe(true)
    else {
      await expect.poll(traceOffset).toBeCloseTo(4.54, 0)
      await dialog.screenshot({ path: info.outputPath('playback-100-ms-window.png'), animations: 'disabled' })
      for (const seconds of [0.5, 1, 2, 5]) {
        await selectWindow(seconds)
        await expect.poll(traceOffset).toBeCloseTo(4.54, 0)
      }
      await selectWindow(20)
      await expect.poll(traceOffset).toBeCloseTo(2.27, 0)
    }
    await page.getByRole('button', { name: '返回数据管理', exact: true }).click()
  }
})

test('回放定位、参数应用、不同通道及窄屏', async ({ page }, info) => {
  // setViewportSize also resets Playwright's screen dimensions. Keep the
  // physical display fixed while resizing the application window below.
  await page.addInitScript(() => {
    Object.defineProperties(screen, { width: { configurable: true, value: 1920 }, height: { configurable: true, value: 1080 } })
  })
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/workstation/)
  const record = { id: 999, patient_id: 'test', patient_name: '回放测试', eeg_number: 'SIMPLAY-TEST', sample_rate: 500, channel_count: 16, source_type: 'synthetic', available: true, recorded_at: 1793750400, duration_seconds: 60, filename: 'test.eegrecord.zip' }
  let channels = 16
  const reads: number[] = []
  await page.route('**/api/patients/records?*', route => route.fulfill({ json: { items: [record, {...record,id:998,eeg_number:'EXTERNAL-TEST',source_type:'imported'}, {...record,id:997,eeg_number:'UNAVAILABLE-TEST',available:false}], total: 3, page: 1, page_size: 20 } }))
  await page.route('**/api/patients/test/records/999/markers**', route => route.request().method() === 'GET' ? route.fulfill({ json: { items: [], next_cursor: null } }) : route.fallback())
  const firstTimestamp = Date.parse('2026-11-30T15:59:55Z') / 1000
  await page.route('**/api/patients/test/records/999/playback', route => route.fulfill({ json: { patient_name: '回放测试', eeg_number: record.eeg_number, gain: 12, sample_count: 30000, duration_seconds: 60, first_timestamp: firstTimestamp, descriptor: { sample_rate_hz: 500, channels: Array.from({ length: channels }, (_, i) => ({ id: `CH${i+1}`, name: `CH${i+1}`, unit: 'µV' })), capabilities: {} } } }))
  await page.route('**/api/patients/test/records/999/playback/samples?*', async route => {
    const query = new URL(route.request().url()).searchParams
    const start = Number(query.get('start_sample')); const count = Math.min(Number(query.get('count')), 30000 - start)
    reads.push(start)
    await route.fulfill({ json: { first_sample_index: start, sample_count: count, eeg: Array.from({ length: channels }, (_, c) => Array.from({ length: count }, (_, i) => 45 * Math.sin((i + start) * .12 + c))) } })
  })
  await page.getByRole('button', { name: '设置', exact: true }).click()
  const settings = page.getByRole('dialog', { name: '系统设置', exact: true })
  await settings.getByRole('tab', { name: '屏幕校准', exact: true }).click()
  const calibration = settings
  await calibration.getByRole('spinbutton', { name: '标尺比例', exact: true }).fill('132.3')
  await calibration.getByRole('spinbutton', { name: '标尺比例', exact: true }).blur()
  await expect(page.locator('.el-message--success').filter({ hasText: '屏幕校准已保存' })).toHaveCount(0)
  await settings.getByRole('button', { name: '关闭', exact: true }).last().click()
  await page.getByRole('menuitem', { name: '数据管理', exact: true }).click()
  const region = page.getByRole('region', { name: '历史检查', exact: true })
  const playback = region.getByRole('row').filter({ hasText: 'SIMPLAY-TEST' }).getByRole('button', { name: '回放', exact: true })
  await expect(page.getByRole('search', { name: '历史检查筛选' }).getByRole('button', { name: '回放' })).toHaveCount(0)
  await expect(playback).toBeEnabled()
  for (const code of ['EXTERNAL-TEST', 'UNAVAILABLE-TEST']) {
    const other = region.getByRole('row').filter({ hasText: code })
    await expect(other.getByRole('button', { name: '回放', exact: true })).toBeDisabled()
  }
  await page.screenshot({path:info.outputPath('playback-toolbar-wide.png'),animations:'disabled'})
  await page.setViewportSize({width:720,height:900})
  await expect(playback).toBeInViewport()
  await page.screenshot({path:info.outputPath('playback-toolbar-narrow.png'),animations:'disabled'})
  await page.setViewportSize({width:1440,height:1000})
  const keyword = page.getByRole('searchbox', { name: '检查号或患者姓名' })
  await Promise.all([
    page.waitForResponse(response => new URL(response.url()).searchParams.get('keyword') === 'SIMPLAY-TEST'),
    keyword.fill('SIMPLAY-TEST'),
  ])
  await playback.click()
  await expect(page).toHaveURL(/\/workstation\/data-management\/playback\/[^/]+\/\d+$/)
  const detailUrl = page.url()
  const dialog = page.getByRole('main', { name: '数据回放' })
  await expect(dialog.getByText('回放测试', { exact: true })).toBeVisible()
  const header = page.getByLabel('顶部操作栏')
  const breadcrumb = header.getByLabel('面包屑')
  await expect(breadcrumb.getByText('数据回放', { exact: true })).toHaveAttribute('aria-current', 'page')
  await expect(breadcrumb.getByText('数据管理', { exact: true })).toHaveCSS('color', 'rgba(255, 255, 255, 0.5)')
  const separators = breadcrumb.locator('.breadcrumb-separator')
  await expect(separators).toHaveText(['/', '/'])
  await expect(separators.last()).toHaveCSS('color', 'rgb(255, 255, 255)')
  await expect(header.getByRole('button', { name: '设置', exact: true })).toBeVisible()
  await expect(page.getByRole('navigation', { name: '工作站导航' })).toHaveCount(0)
  await expect(page.getByRole('dialog', { name: '脑电回放' })).toHaveCount(0)
  await page.screenshot({ path: info.outputPath('playback-workstation-route.png'), animations: 'disabled' })
  await page.goBack()
  await expect(keyword).toHaveValue('SIMPLAY-TEST')
  await page.goForward()
  await expect(page).toHaveURL(detailUrl)
  await expect(dialog.locator('canvas')).toBeVisible()
  const canvas = dialog.locator('canvas')
  await expect(canvas).toHaveAttribute('data-channel-count', '16')
  const playButton = dialog.getByRole('button', { name: '播放', exact: true })
  await expect(playButton).toHaveCSS('width', '46px')
  await expect(playButton).toHaveCSS('height', '46px')
  await expect(playButton.locator('img')).toHaveJSProperty('naturalWidth', 46)
  await canvas.evaluate((el: HTMLCanvasElement) => {
    const ctx = el.getContext('2d')!
    const labels: string[] = []
    Object.assign(el, { channelLabels: labels })
    const fillRect = ctx.fillRect.bind(ctx)
    const fillText = ctx.fillText.bind(ctx)
    ctx.fillRect = (x, y, width, height) => {
      if (x === 0 && y === 0) labels.length = 0
      fillRect(x, y, width, height)
    }
    ctx.fillText = (value, x, y, maxWidth) => {
      if (x === 20 || ctx.fillStyle === '#b7bdc5') labels.push(value)
      fillText(value, x, y, maxWidth)
    }
  })
  const channelPicker = dialog.getByRole('combobox', { name: '显示通道', exact: true })
  await channelPicker.press('ArrowDown')
  const secondChannel = page.getByRole('option', { name: '02 CH2', exact: true })
  await secondChannel.click()
  const firstThree = () => canvas.evaluate(el =>
    (el as HTMLCanvasElement & { channelLabels: string[] }).channelLabels.slice(0, 9))
  await expect.poll(firstThree).toEqual(['1', 'CP', 'z', '3', 'F', 'z', '4', 'AF', 'z'])
  await secondChannel.click()
  await expect.poll(firstThree).toEqual(['1', 'CP', 'z', '2', 'C', 'z', '3', 'F', 'z'])
  await channelPicker.press('Escape')
  await expect(dialog.locator('.playback-cursor')).toHaveCount(0)
  await expect(dialog.getByText('拖动时间轴定位', { exact: true })).toHaveCount(0)
  const firstChannelTrace = () => canvas.evaluate((el: HTMLCanvasElement, plotStart) => {
    const ratio = devicePixelRatio
    const rowHeight = Math.max(28, (el.clientHeight - 104) / Math.min(16, Number(el.getAttribute('data-channel-count')) || 1))
    const pixels = el.getContext('2d')!.getImageData((plotStart + 1) * ratio, 40 * ratio, (el.clientWidth - plotStart - 2) * ratio, rowHeight * ratio).data
    let count = 0
    for (let i = 0; i < pixels.length; i += 4) if (pixels[i]! < 60 && pixels[i + 1]! > 80 && pixels[i + 2]! > 180) count++
    return count
  }, PLAYBACK_LABEL_WIDTH)
  await expect.poll(firstChannelTrace).toBe(0)
  await expect.poll(() => dialog.locator('.playback-wave-scroll').evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
  await page.screenshot({ path: info.outputPath('playback-fit-10s-wide.png'), animations: 'disabled' })
  await canvas.evaluate((el: HTMLCanvasElement) => {
    const labels: string[] = []
    Object.assign(el, { renderedLabels: labels })
    const ctx = el.getContext('2d')!
    const fillRect = ctx.fillRect.bind(ctx); const fillText = ctx.fillText.bind(ctx)
    ctx.fillRect = (...args) => { if (args[0] === 0 && args[1] === 0) labels.length = 0; fillRect(...args) }
    ctx.fillText = (...args) => { labels.push(args[0]); fillText(...args) }
  })
  const renderedLabels = () => canvas.evaluate(el => (el as unknown as { renderedLabels: string[] }).renderedLabels)
  const timeFormat = dialog.getByRole('switch', { name: '显示时间形式' })
  const positionSlider = dialog.getByRole('slider', { name: '回放位置' })
  await expect(timeFormat).toHaveAttribute('aria-checked', 'false')
  const positionBeforeSwitch = await positionSlider.getAttribute('aria-valuenow')
  const readsBeforeSwitch = reads.length
  await timeFormat.press('Space')
  await expect(timeFormat).toHaveAttribute('aria-checked', 'true')
  await expect.poll(renderedLabels).toContain('23:59:55')
  await expect.poll(renderedLabels).toContain('23:59:45')
  await expect(positionSlider).toHaveAttribute('aria-valuenow', positionBeforeSwitch!)
  expect(reads.length).toBe(readsBeforeSwitch)
  const sensitivityInput = dialog.getByLabel('灵敏度', { exact: true })
  await sensitivityInput.fill('25')
  await sensitivityInput.blur()
  await expect(canvas).toHaveAttribute('data-sensitivity', '25')
  await dialog.getByRole('combobox', { name: '显示时间窗', exact: true }).press('ArrowDown')
  await page.getByRole('option', { name: '5 秒', exact: true }).click()
  await expect.poll(renderedLabels).toContain('23:59:50')
  await dialog.getByRole('button', { name: '恢复默认', exact: true }).click()
  await expect(timeFormat).toHaveAttribute('aria-checked', 'false')
  await expect(canvas).toHaveAttribute('data-sensitivity', '50')
  await expect.poll(renderedLabels).toEqual(expect.arrayContaining(['时间（s）', '-10']))
  await expect(positionSlider).toHaveAttribute('aria-valuenow', positionBeforeSwitch!)
  await page.screenshot({ path: info.outputPath('playback-restored-defaults.png'), animations: 'disabled' })
  // Selecting a window redraws its axis without clicking Apply.
  for (const seconds of [15, 20, 10]) {
    await dialog.getByRole('combobox', { name: '显示时间窗', exact: true }).press('ArrowDown')
    await page.getByRole('option', { name: `${seconds} 秒`, exact: true }).click()
    await expect.poll(renderedLabels).toContain(String(-seconds))
    await expect(dialog.locator('.playback-wave-scroll')).toHaveAttribute('aria-busy', 'false')
    await page.screenshot({ path: info.outputPath(`playback-axis-${seconds}s.png`), animations: 'disabled' })
  }
  await expect(dialog.getByRole('button', { name: '屏幕校准', exact: true })).toHaveCount(0)
  await expect.poll(() => dialog.locator('.playback-wave-scroll').evaluate(el => el.scrollHeight - el.clientHeight)).toBeLessThanOrEqual(1)
  // Updating calibration in this window or a different window must pause the
  // consumer before it continues using a new horizontal physical scale.
  for (const source of ['same-window', 'storage']) {
    await dialog.getByRole('button', { name: '播放', exact: true }).click()
    await page.evaluate(async source => {
      // @ts-expect-error browser Vite module
      const { readScreenCalibration, saveScreenCalibration, screenCalibrationContext, SCREEN_CALIBRATION_SYNC_KEY } = await import('/src/waveform/screenCalibration.ts')
      const context = screenCalibrationContext()
      const value = { ...readScreenCalibration(context), horizontal: 6 }
      if (source === 'same-window') await saveScreenCalibration(context, value)
      else {
        await fetch('/api/settings/screen-calibrations', { method: 'PUT', headers: { 'Content-Type': 'application/json', 'X-EEG-Client': 'desktop' }, body: JSON.stringify({ context_key: context, horizontal_px_per_mm: value.horizontal, vertical_px_per_mm: value.vertical }) })
        window.dispatchEvent(new StorageEvent('storage', { key: SCREEN_CALIBRATION_SYNC_KEY }))
      }
    }, source)
    await expect(dialog.getByRole('button', { name: '播放', exact: true })).toBeEnabled()
    await page.evaluate(async () => {
      // @ts-expect-error browser Vite module
      const { readScreenCalibration, saveScreenCalibration, screenCalibrationContext } = await import('/src/waveform/screenCalibration.ts')
      const context = screenCalibrationContext()
      await saveScreenCalibration(context, { ...readScreenCalibration(context), horizontal: 96 / 25.4 * 1.323 })
    })
  }
  await dialog.getByRole('button', { name: '播放', exact: true }).click()
  const pauseButton = dialog.getByRole('button', { name: '暂停', exact: true })
  await expect(pauseButton).toBeEnabled()
  await expect(pauseButton).toHaveCSS('width', '46px')
  await expect(pauseButton.locator('img')).toHaveJSProperty('naturalWidth', 46)
  await page.waitForTimeout(200)
  await dialog.getByRole('button', { name: '暂停', exact: true }).click()
  const slider = dialog.getByRole('slider', { name: '回放位置' })
  await slider.focus(); await slider.press('ArrowRight')
  await expect.poll(() => reads.some(start => start > 0)).toBe(true)
  await slider.press('End')
  await expect(dialog.getByTestId('playback-time')).toHaveText('01:00 / 01:00')
  await expect(dialog.locator('.playback-wave-scroll')).toHaveAttribute('aria-busy', 'false')
  await expect.poll(firstChannelTrace).toBeGreaterThan(0)
  await slider.blur()
  await page.screenshot({ path: info.outputPath('playback-relative-time.png'), animations: 'disabled' })
  const timeFormatTrack = dialog.locator('.playback-time-format .el-switch__core')
  await timeFormatTrack.click()
  await expect.poll(renderedLabels).toContain('00:00:55')
  await expect.poll(renderedLabels).toContain('00:00:45')
  await page.screenshot({ path: info.outputPath('playback-natural-time.png'), animations: 'disabled' })
  await timeFormatTrack.click()
  const sensitivity = dialog.getByRole('spinbutton', { name: '灵敏度' })
  await sensitivity.fill('25')
  await sensitivity.focus()
  const wrapper = sensitivity.locator('xpath=..')
  await expect(wrapper).toHaveCSS('outline-style', 'none')
  await expect.poll(() => wrapper.evaluate(el => ({ shadow: getComputedStyle(el.closest('.el-input-number')!, '::after').boxShadow, focused: el.matches(':focus-within') }))).toEqual({ shadow: 'rgb(42, 110, 233) 0px 0px 0px 1px inset, rgba(42, 110, 233, 0.2) 0px 0px 0px 2px', focused: true })
  await page.screenshot({ path: info.outputPath('playback-input-focused.png') })
  await expect(canvas).toHaveAttribute('data-sensitivity', '50')
  await sensitivity.blur()
  await expect(canvas).toHaveAttribute('data-sensitivity', '25')
  await page.screenshot({ path: info.outputPath('playback-applied.png') })
  await channelPicker.press('ArrowDown')
  await page.getByText('全选', { exact: true }).click()
  await channelPicker.press('Escape')
  await expect(dialog.getByText('请选择需要显示的通道')).toBeVisible()
  await sensitivity.fill('20'); await sensitivity.blur()
  await expect(canvas).toHaveCount(0)
  await dialog.getByRole('button', { name: '应用', exact: true }).click()
  await expect(dialog.getByText('请选择需要显示的通道')).toBeVisible()
  await page.screenshot({ path: info.outputPath('playback-empty-centered.png'), animations: 'disabled' })
  await page.getByRole('button', { name: '返回数据管理', exact: true }).click()
  await expect(keyword).toHaveValue('SIMPLAY-TEST')
  channels = 8
  await playback.click()
  await expect(canvas).toHaveAttribute('data-channel-count', '8')
  await expect.poll(() => dialog.locator('.playback-wave-scroll').evaluate(el => el.scrollHeight - el.clientHeight)).toBeLessThanOrEqual(1)
  await dialog.getByRole('slider', { name: '回放位置' }).focus()
  await dialog.getByRole('slider', { name: '回放位置' }).press('End')
  await expect(dialog.locator('.playback-wave-scroll')).toHaveAttribute('aria-busy', 'false')
  await expect.poll(firstChannelTrace).toBeGreaterThan(0)
  await page.screenshot({ path: info.outputPath('playback-fill-8.png'), animations: 'disabled' })
  await page.getByRole('button', { name: '返回数据管理', exact: true }).click()
  channels = 16
  await playback.click()
  await expect(canvas).toHaveAttribute('data-channel-count', '16')
  await dialog.getByRole('slider', { name: '回放位置' }).focus()
  await dialog.getByRole('slider', { name: '回放位置' }).press('End')
  await expect(dialog.locator('.playback-wave-scroll')).toHaveAttribute('aria-busy', 'false')
  await expect.poll(firstChannelTrace).toBeGreaterThan(0)
  await page.screenshot({ path: info.outputPath('playback-fill-16.png'), animations: 'disabled' })
  await page.getByRole('button', { name: '返回数据管理', exact: true }).click()
  channels = 32
  await playback.click()
  await expect(page).toHaveURL(detailUrl)
  await page.reload()
  await expect(page).toHaveURL(detailUrl)
  await expect(canvas).toHaveAttribute('data-channel-count', '32')
  await expect.poll(() => dialog.locator('.playback-wave-scroll').evaluate(el => Math.abs(el.scrollHeight - (Math.max(28, (el.clientHeight - 104) / 16) * 32 + 104)))).toBeLessThanOrEqual(1)
  await page.evaluate(() => {
    const own = Object.getOwnPropertyDescriptor(screen, 'availLeft')
    const left = (screen as Screen & { availLeft?: number }).availLeft || 0
    Object.assign(window, { restoreScreenContext: () => {
      if (own) Object.defineProperty(screen, 'availLeft', own)
      else delete (screen as Screen & { availLeft?: number }).availLeft
      window.dispatchEvent(new Event('resize'))
    } })
    Object.defineProperty(screen, 'availLeft', { configurable: true, value: left + 2000 })
    window.dispatchEvent(new Event('resize'))
  })
  await expect.poll(() => dialog.locator('.playback-wave-scroll').evaluate(el => Math.abs(el.scrollHeight - (Math.max(28, (el.clientHeight - 104) / 16) * 32 + 104)))).toBeLessThanOrEqual(1)
  await page.evaluate(() => (window as unknown as { restoreScreenContext: () => void }).restoreScreenContext())
  await expect.poll(() => dialog.locator('.playback-wave-scroll').evaluate(el => Math.abs(el.scrollHeight - (Math.max(28, (el.clientHeight - 104) / 16) * 32 + 104)))).toBeLessThanOrEqual(1)
  const speed = dialog.getByRole('spinbutton', { name: '扫描速度' })
  await expect(speed).toHaveValue('')
  await expect(speed).toHaveAttribute('placeholder', '自动（1×）')
  for (const [input, expected] of [['0', '1'], ['2000', '1000']]) {
    await sensitivity.fill(input!); await sensitivity.blur()
    await expect(canvas).toHaveAttribute('data-sensitivity', expected!)
  }
  await sensitivity.clear(); await sensitivity.blur()
  await expect(dialog.getByRole('alert')).toContainText('灵敏度请输入')
  await expect(canvas).toHaveAttribute('data-sensitivity', '1000')
  await sensitivity.fill('50'); await sensitivity.blur()
  await canvas.evaluate((el: HTMLCanvasElement) => {
    const metrics = { frames: [] as number[], paintMs: [] as number[], bitmapResizes: 0 }
    Object.assign(el, { paintMetrics: metrics })
    const nativeNow = performance.now.bind(performance)
    let started = 0
    const ctx = el.getContext('2d')!
    const fillRect = ctx.fillRect.bind(ctx); const fillText = ctx.fillText.bind(ctx)
    ctx.fillRect = (...args) => {
      if (args[0] === 0 && args[1] === 0) { metrics.frames.push(performance.now()); started = nativeNow() }
      fillRect(...args)
    }
    ctx.fillText = (...args) => {
      fillText(...args)
      if (args[0] === '时间（s）') metrics.paintMs.push(nativeNow() - started)
    }
    for (const dimension of ['width', 'height']) {
      const property = Object.getOwnPropertyDescriptor(HTMLCanvasElement.prototype, dimension)!
      Object.defineProperty(el, dimension, {
        get: () => property.get!.call(el),
        set: value => { metrics.bitmapResizes++; property.set!.call(el, value) },
      })
    }
  })
  await page.clock.install()
  const readPosition = async () => Number(await slider.getAttribute('aria-valuenow'))
  const playFor = async (milliseconds: number) => {
    const start = await readPosition()
    await dialog.getByRole('button', { name: '播放', exact: true }).click()
    await page.clock.runFor(milliseconds)
    await dialog.getByRole('button', { name: '暂停', exact: true }).click()
    return await readPosition() - start
  }
  await expect.poll(firstChannelTrace).toBe(0)
  const elapsed = await playFor(1000)
  const paint = await canvas.evaluate(el => (el as unknown as { paintMetrics: { frames: number[]; paintMs: number[]; bitmapResizes: number } }).paintMetrics)
  const cadence = { frames: paint.frames.length, maxGapMs: Math.max(...paint.frames.slice(1).map((time, i) => time - paint.frames[i]!)), bitmapResizes: paint.bitmapResizes, meanPaintMs: paint.paintMs.reduce((sum, time) => sum + time, 0) / paint.paintMs.length }
  await info.attach('playback-paint-metrics.json', { body: JSON.stringify(cadence), contentType: 'application/json' })
  expect.soft(cadence.frames, '1秒播放应逐帧更新，避免50ms节流造成跳动').toBeGreaterThanOrEqual(50)
  expect.soft(cadence.maxGapMs, '已缓存窗口内不应出现50ms更新间隔').toBeLessThanOrEqual(34)
  expect.soft(cadence.bitmapResizes, '尺寸不变时不应每帧重建画布位图').toBe(0)
  await expect.poll(firstChannelTrace).toBeGreaterThan(0)
  expect(Math.abs(elapsed - 1)).toBeLessThan(0.08)
  const pausedImage = await canvas.evaluate((el: HTMLCanvasElement) => el.toDataURL())
  await page.clock.runFor(500)
  expect(await canvas.evaluate((el: HTMLCanvasElement) => el.toDataURL())).toBe(pausedImage)
  await page.screenshot({ path: info.outputPath('playback-channels.png'), animations: 'disabled' })
  await dialog.locator('.playback-wave-scroll').evaluate(el => { el.scrollTop = el.scrollHeight })
  await page.screenshot({ path: info.outputPath('playback-scroll-32-bottom.png'), animations: 'disabled' })
  await dialog.locator('.playback-wave-scroll').evaluate(el => { el.scrollTop = 0 })
  await dialog.getByRole('combobox', { name: '显示时间窗', exact: true }).press('ArrowDown')
  await page.getByRole('option', { name: '20 秒', exact: true }).click()
  await expect(dialog.locator('.el-select__selected-item').filter({ hasText: '20 秒' })).toHaveCSS('font-size', '14px')
  await dialog.getByRole('button', { name: '应用', exact: true }).click()
  await expect.poll(() => canvas.evaluate((el: HTMLCanvasElement) => el.width)).toBeLessThan(3000)
  await page.setViewportSize({ width: 720, height: 900 })
  await expect(dialog.getByRole('button', { name: '应用', exact: true })).toBeVisible()
  await expect.poll(() => canvas.evaluate(el => el.clientWidth)).toBeLessThan(720)
  await expect.poll(() => dialog.locator('.playback-wave-scroll').evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
  await expect.poll(() => dialog.evaluate(el => {
    const controls = el.querySelector('.playback-transport')!.getBoundingClientRect()
    const settings = el.querySelector('.playback-settings')!.getBoundingClientRect()
    return settings.top - controls.bottom
  })).toBeGreaterThanOrEqual(0)
  expect(Math.abs(await playFor(1000) - 1)).toBeLessThan(0.08)
  // Resize recomputes row spacing while keeping the viewport-sized bitmap.
  await expect.poll(() => dialog.locator('.playback-wave-scroll').evaluate(el => Math.abs(el.scrollHeight - (Math.max(28, (el.clientHeight - 104) / 16) * 32 + 104)))).toBeLessThanOrEqual(1)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.screenshot({ path: info.outputPath('playback-narrow.png'), fullPage: true })
  await dialog.getByRole('combobox', { name: '显示时间窗', exact: true }).press('ArrowDown')
  await page.getByRole('option', { name: '10 秒', exact: true }).click()
  await dialog.getByRole('button', { name: '应用', exact: true }).click()
  await expect.poll(() => dialog.locator('.playback-wave-scroll').evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1)
  await dialog.evaluate(el => { el.scrollTop = 0 })
  await page.screenshot({ path: info.outputPath('playback-fit-10s-narrow.png'), animations: 'disabled' })
  // Starting just before a sample window boundary exercises prefetch handoff.
  const track = dialog.locator('.playback-transport .el-slider__runway')
  const bounds = (await track.boundingBox())!
  await track.click({ position: { x: bounds.width * 9 / 60, y: bounds.height / 2 } })
  await expect.poll(readPosition).toBeCloseTo(9, 0)
  await expect(dialog.getByRole('button', { name: '播放', exact: true })).toBeEnabled()
  expect(Math.abs(await playFor(3200) - 3.2)).toBeLessThan(0.15)
  expect(await readPosition()).toBeGreaterThan(10)
  await slider.focus(); await slider.press('End')
  await expect(dialog.getByTestId('playback-time')).toHaveText('01:00 / 01:00')
  await expect.poll(firstChannelTrace).toBeGreaterThan(0)
  expect(reads).toContain(20000)
  expect(reads).toContain(25000)
  await page.screenshot({ path: info.outputPath('playback-scrolled-end.png'), animations: 'disabled' })
  await dialog.getByRole('button', { name: '播放', exact: true }).click()
  await dialog.getByRole('button', { name: '暂停', exact: true }).click()
  expect(Number(await slider.getAttribute('aria-valuenow'))).toBeLessThan(5)
  await slider.focus(); await slider.press('Home')
  await expect.poll(firstChannelTrace).toBe(0)
  await expect(dialog.getByTestId('playback-time')).toHaveText('00:00 / 01:00')
})

test('各显示时间窗的横轴、圆点与竖线对齐，亚秒刻度准确且标签不重叠', async ({ page }, info) => {
  await page.goto('/#/login')
  const results = await page.evaluate(async () => {
    // @ts-expect-error Vite serves the TypeScript module directly in browser tests.
    const { drawPlayback, PLAYBACK_LABEL_WIDTH } = await import('/src/waveform/playback.ts')
    return [400, 720, 1200].flatMap(width => [0.1, 0.5, 1, 2, 5, 10, 15, 20].map(seconds => {
      const canvas = document.createElement('canvas'); document.body.appendChild(canvas)
      canvas.style.display = 'block'
      const ctx = canvas.getContext('2d')!
      const labels: { text: string; x: number; y: number; top: number; left: number; right: number }[] = []
      const lines: { x: number; bottom: number }[] = []
      const circles: { x: number; y: number; radius: number; fill: string; stroke: string; lineWidth: number }[] = []
      let axis: { left: number; right: number; top: number; height: number; color: string } | undefined
      let title: { y: number; bottom: number } | undefined
      const fillRect = ctx.fillRect.bind(ctx), arc = ctx.arc.bind(ctx)
      const fillText = ctx.fillText.bind(ctx), moveTo = ctx.moveTo.bind(ctx), lineTo = ctx.lineTo.bind(ctx)
      ctx.fillRect = (left, top, width, height) => {
        if (left === PLAYBACK_LABEL_WIDTH) axis = { left, right: left + width, top, height, color: String(ctx.fillStyle) }
        fillRect(left, top, width, height)
      }
      ctx.arc = (x, y, radius, start, end, anticlockwise) => {
        if (x >= PLAYBACK_LABEL_WIDTH) circles.push({ x, y, radius, fill: String(ctx.fillStyle), stroke: String(ctx.strokeStyle), lineWidth: ctx.lineWidth })
        arc(x, y, radius, start, end, anticlockwise)
      }
      let start = { x: 0, y: 0 }
      ctx.moveTo = (x, y) => { start = { x, y }; moveTo(x, y) }
      ctx.lineTo = (x, y) => {
        if (start.y === 16 && x === start.x && y > start.y) lines.push({ x, bottom: y })
        lineTo(x, y)
      }
      ctx.fillText = (text, x, y) => {
        if (ctx.textAlign === 'center' && x >= PLAYBACK_LABEL_WIDTH && /^-?\d+(\.\d+)?$/.test(text)) {
          const measure = ctx.measureText(text)
          labels.push({ text, x, y, top: y - measure.actualBoundingBoxAscent, left: x - measure.actualBoundingBoxLeft, right: x + measure.actualBoundingBoxRight })
        }
        if (text === '时间（s）') title = { y, bottom: y + ctx.measureText(text).actualBoundingBoxDescent }
        fillText(text, x, y)
      }
      drawPlayback(canvas, { first_sample_index: 0, sample_count: seconds * 250,
        eeg: [Array.from({ length: seconds * 250 }, (_, i) => i >= seconds * 250 * .75 ? 100 : 0)], visibleChannels: [0], sensitivity: 50,
        layout: { rowHeight: 80, padding: 16 },
        seconds, position: seconds * 250, viewport: { width, height: 160, left: 0, top: 0 } }, ['Fp1'], 250)
      return { width, seconds, labels, lines, title, axis, circles }
    }))
  })
  for (const { width, seconds, labels, lines, title, axis, circles } of results) {
    expect(labels[0]?.text).toBe(String(-seconds))
    expect(labels.at(-1)?.text).toBe('0')
    expect(labels.map(label => label.x)).toEqual(lines.map(line => line.x))
    expect(axis).toEqual({ left: labels[0]!.x, right: labels.at(-1)!.x, top: lines[0]!.bottom - 1, height: 2, color: '#c3ddfd' })
    expect(circles).toEqual(lines.map(({ x, bottom }) => ({ x, y: bottom, radius: 3, fill: '#ffffff', stroke: '#c3ddfd', lineWidth: 2 })))
    expect(title?.y).toBe(labels[0]!.y + 20)
    expect(title?.bottom).toBeLessThanOrEqual(160)
    for (let i = 0; i < labels.length; i++) {
      const label = labels[i]!
      expect(label.text).toMatch(seconds < 1 ? /^-?\d+(\.\d{1,2})?$/ : /^-?\d+$/)
      expect(label.y - lines[i]!.bottom).toBe(20)
      expect(label.top).toBeGreaterThan(lines[i]!.bottom)
      expect(label.left).toBeGreaterThanOrEqual(0)
      expect(label.right).toBeLessThanOrEqual(width)
      if (i) expect(label.left - labels[i - 1]!.right).toBeGreaterThanOrEqual(4)
    }
    if (width === 1200) {
      const values = labels.map(label => Number(label.text))
      if (seconds === 0.1) expect(values).toEqual([-0.1, -0.08, -0.06, -0.04, -0.02, 0])
      else if (seconds === 0.5) expect(values).toEqual([-0.5, -0.4, -0.3, -0.2, -0.1, 0])
      else expect(values).toEqual(Array.from({ length: seconds + 1 }, (_, i) => i - seconds))
    }
  }
  await page.screenshot({ path: info.outputPath('playback-axis.png'), fullPage: true, animations: 'disabled' })
})

test('自然时间按原刻度跨日并在短窗保留毫秒', async ({ page }) => {
  await page.goto('/#/login')
  const axes = await page.evaluate(async () => {
    // @ts-expect-error Vite serves the renderer directly in browser tests.
    const { drawPlayback, PLAYBACK_LABEL_WIDTH, PLAYBACK_RIGHT_PADDING } = await import('/src/waveform/playback.ts')
    const firstTimestamp = Date.parse('2026-11-30T15:59:59.950Z') / 1000
    return [{ width: 400, seconds: 2 }, { width: 1200, seconds: 0.1 }].map(({ width, seconds }) => {
      const canvas = document.createElement('canvas')
      document.body.appendChild(canvas)
      const context = canvas.getContext('2d')!
      const labels: { text: string; x: number; left: number; right: number }[] = []
      const dates: string[] = []
      context.fillText = (text, x) => {
        if (/^\d{2}:\d{2}:\d{2}/.test(text)) {
          const measure = context.measureText(text)
          labels.push({ text, x, left: x - measure.actualBoundingBoxLeft, right: x + measure.actualBoundingBoxRight })
        }
        if (text.startsWith('自然时间')) dates.push(text)
      }
      drawPlayback(canvas, { first_sample_index: 0, sample_count: 0, eeg: [], visibleChannels: [], sensitivity: 50,
        seconds, position: seconds * 250, viewport: { width, height: 160, left: 0, top: 0 } }, [], 250, firstTimestamp)
      return { labels, dates, plotLeft: PLAYBACK_LABEL_WIDTH, plotRight: width - PLAYBACK_RIGHT_PADDING }
    })
  })
  expect(axes.map(axis => [axis.labels[0]?.text, axis.labels.at(-1)?.text])).toEqual([
    ['23:59:59', '00:00:01'], ['23:59:59.950', '00:00:00.050'],
  ])
  for (const { labels, dates, plotLeft, plotRight } of axes) {
    expect(dates[0]).toContain('2026-11-30 → 2026-12-01')
    expect(labels[0]?.x).toBe(plotLeft)
    expect(labels.at(-1)?.x).toBe(plotRight)
    labels.forEach(({ left, right }, i) => {
      expect(left).toBeGreaterThanOrEqual(plotLeft)
      expect(right).toBeLessThanOrEqual(plotRight)
      if (i) expect(left - labels[i - 1]!.right).toBeGreaterThanOrEqual(0)
    })
  }
})

test('波形按样本顺序绘制方波边沿并保留短峰值', async ({ page }) => {
  await page.goto('/#/login')
  const edge = await page.evaluate(async () => {
    // @ts-expect-error Vite serves the TypeScript module directly in browser tests.
    const { drawPlayback, PLAYBACK_LABEL_WIDTH } = await import('/src/waveform/playback.ts')
    const canvas = document.createElement('canvas')
    document.body.appendChild(canvas)
    canvas.style.setProperty('--eeg-color-channel-01', '#123456')
    const ctx = canvas.getContext('2d')!
    const lineTo = ctx.lineTo.bind(ctx)
    const points: Record<number, number[]> = {}
    ctx.lineTo = (x, y) => {
      if (ctx.strokeStyle === '#123456') (points[x] ??= []).push(y)
      lineTo(x, y)
    }
    const samples = Array.from({ length: 500 }, (_, i) => i === 102 ? 200 : i >= 12 && i < 33 ? -100 : 100)
    drawPlayback(canvas, { first_sample_index: 0, sample_count: 500, eeg: [samples],
      visibleChannels: [0], sensitivity: 50, seconds: 10, position: 500, verticalPixelsPerMm: 5,
      viewport: { width: PLAYBACK_LABEL_WIDTH + 108, height: 160, left: 0, top: 0 } }, ['EEG 1'], 50)
    canvas.remove()
    return { falling: points[PLAYBACK_LABEL_WIDTH + 2], rising: points[PLAYBACK_LABEL_WIDTH + 6], peak: points[PLAYBACK_LABEL_WIDTH + 20] }
  })
  expect(edge.falling).toEqual([15, 35])
  expect(edge.rising).toEqual([35, 15])
  expect(edge.peak).toContain(5)
})

test('硬件增益按采集盒默认十二倍增益缩放显示幅值', async ({ page }) => {
  await page.goto('/#/login')
  const scale = await page.evaluate(async () => {
    // @ts-expect-error Vite serves the TypeScript module directly in browser tests.
    const { displayGainScale } = await import('/src/waveform/playback.ts')
    return {
      half: displayGainScale(6),
      default: displayGainScale(12),
      double: displayGainScale(24),
    }
  })
  expect(scale).toEqual({ half: 0.5, default: 1, double: 2 })
})

test('从空白开始，已播放波形向左移动，跨块保留历史且不显示未来样本', async ({ page }) => {
  await page.goto('/#/login')
  const result = await page.evaluate(async () => {
    // @ts-expect-error Vite serves the TypeScript module directly in browser tests.
    const { drawPlayback, PLAYBACK_LABEL_WIDTH } = await import('/src/waveform/playback.ts')
    const first = { first_sample_index: 0, sample_count: 2500, eeg: [Array.from({ length: 2500 }, (_, i) => i === 0 || i === 2375 ? 100 : 0)] }
    const next = { first_sample_index: 2500, sample_count: 2500, eeg: [Array.from({ length: 2500 }, (_, i) => i === 750 ? 100 : 0)] }
    return [0, 250, 500, 3000].map(position => {
      const canvas = document.createElement('canvas'); document.body.appendChild(canvas)
      const ctx = canvas.getContext('2d')!
      const labels: string[] = []
      const fillText = ctx.fillText.bind(ctx)
      ctx.fillText = (text, x, y) => { labels.push(text); fillText(text, x, y) }
      drawPlayback(canvas, { ...next, chunks: [first, next], position, visibleChannels: [0], sensitivity: 50, seconds: 10,
        viewport: { width: PLAYBACK_LABEL_WIDTH + 469, height: 160, top: 0, left: 0 } }, ['Fp1'], 250)
      const ratio = devicePixelRatio
      const data = canvas.getContext('2d')!.getImageData(PLAYBACK_LABEL_WIDTH * ratio, 10 * ratio, 469 * ratio, 4 * ratio).data
      const columns: number[] = []
      for (let x = 0; x < 469 * ratio; x++) for (let y = 0; y < 4 * ratio; y++) {
        const i = (y * 469 * ratio + x) * 4
        if (data[i]! < 60 && data[i + 1]! > 80 && data[i + 2]! > 180) { columns.push(x / ratio); break }
      }
      canvas.remove(); return { position, columns, labels }
    })
  })
  expect(result[0]!.columns).toHaveLength(0)
  expect(Math.abs(Math.min(...result[1]!.columns) - 414.9)).toBeLessThanOrEqual(1)
  expect(Math.abs(Math.min(...result[1]!.columns) - Math.min(...result[2]!.columns) - 46.1)).toBeLessThan(1)
  expect(result[3]!.columns.length).toBeGreaterThan(0)
  expect(result[3]!.columns.every(x => x >= 344 && x <= 348)).toBe(true)
  expect(result[0]!.labels).toContain('-10')
  expect(result[0]!.labels).toContain('0')
  for (const frame of result) {
    expect(frame.labels).toContain('-10')
    expect(frame.labels).toContain('0')
  }
})

test('高振幅通道在半行滚动时不会串入相邻通道', async ({ page }) => {
  await page.goto('/#/login')
  const bluePixels = await page.evaluate(async () => {
    // Exercise the actual Canvas renderer with a known first-channel signal.
    // @ts-expect-error Vite serves the TypeScript module directly in browser tests.
    const { drawPlayback, PLAYBACK_LABEL_WIDTH } = await import('/src/waveform/playback.ts')
    const canvas = document.createElement('canvas'); document.body.appendChild(canvas)
    canvas.style.setProperty('--eeg-color-surface', '#FFFFFF')
    canvas.style.setProperty('--eeg-color-primary', '#0071E3')
    canvas.style.setProperty('--eeg-color-text', '#1F293D')
    canvas.style.setProperty('--eeg-color-divider', '#DCE2ED')
    canvas.style.setProperty('--eeg-color-secondary', '#4B5870')
    drawPlayback(canvas, { first_sample_index: 0, sample_count: 5000,
      eeg: [Array.from({ length: 5000 }, (_, i) => 400 * Math.sin(i * .3)), Array(5000).fill(0)],
      visibleChannels: [0, 1], sensitivity: 1, seconds: 10, position: 5000,
      viewport: { width: 400, height: 140, left: 0, top: 20 } }, ['A', 'B'], 500)
    const ratio = devicePixelRatio
    const data = canvas.getContext('2d')!.getImageData((PLAYBACK_LABEL_WIDTH + 20) * ratio, 19 * ratio, 160 * ratio, 3 * ratio).data
    let blue = 0
    for (let i = 0; i < data.length; i += 4) if (data[i]! < 60 && data[i + 1]! > 80 && data[i + 2]! > 180) blue++
    canvas.remove()
    return blue
  })
  expect(bluePixels).toBe(0)
})

test('每通道使用矩形边框，未播放时通道中间没有轴线', async ({ page }) => {
  await page.goto('/#/login')
  const result = await page.evaluate(async () => {
    // @ts-expect-error Vite serves the TypeScript module directly in browser tests.
    const { drawPlayback, PLAYBACK_ROW_HEIGHT } = await import('/src/waveform/playback.ts')
    const canvas = document.createElement('canvas'); document.body.appendChild(canvas)
    const ctx = canvas.getContext('2d')!
    const rectangles: { x: number; y: number; width: number; height: number }[] = []
    const strokeRect = ctx.strokeRect.bind(ctx)
    ctx.strokeRect = (x, y, width, height) => { rectangles.push({ x, y, width, height }); strokeRect(x, y, width, height) }
    drawPlayback(canvas, { first_sample_index: 0, sample_count: 2500, eeg: [Array(2500).fill(0), Array(2500).fill(0)], position: 0, verticalPixelsPerMm: 5,
      visibleChannels: [0, 1], sensitivity: 50, seconds: 10, viewport: { width: 629, height: 200, top: 0, left: 0 } }, ['Fp1', 'Fp2'], 250)
    const center = Array.from(ctx.getImageData(350 * devicePixelRatio, Math.floor((rectangles[0]?.height || PLAYBACK_ROW_HEIGHT) / 2 * devicePixelRatio), 1, 1).data)
    const frames = [...rectangles]
    drawPlayback(canvas, { first_sample_index: 0, sample_count: 2500, eeg: [Array(2500).fill(200)], position: 2500, verticalPixelsPerMm: 5,
      visibleChannels: [0], sensitivity: 50, seconds: 10, viewport: { width: 629, height: 200, top: 0, left: 0 } }, ['Fp1'], 250)
    const signal = Array.from(ctx.getImageData(350 * devicePixelRatio, 5 * devicePixelRatio, 1, 1).data)
    canvas.remove(); return { rectangles: frames, center, signal }
  })
  expect(result.rectangles).toHaveLength(2)
  expect(result.rectangles[0]!.x).toBe(PLAYBACK_LABEL_WIDTH)
  expect(result.rectangles[0]!.width).toBe(629 - PLAYBACK_LABEL_WIDTH - PLAYBACK_RIGHT_PADDING)
  expect(result.rectangles[0]!.height).toBe(50)
  expect(result.rectangles[1]!.y).toBe(result.rectangles[0]!.height)
  expect(result.center).toEqual([255, 255, 255, 255])
  // At 5px/mm, +200µV / 50µV/mm is 20px above the 25px center.
  expect(result.signal[0]).toBeLessThan(60)
  expect(result.signal[2]).toBeGreaterThan(180)
})

test('屏幕校准按显示上下文隔离，异常比例不能成为有效校准', async ({ page }) => {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page.getByRole('region', { name: '患者列表' })).toBeVisible()
  const result = await page.evaluate(async () => {
    // @ts-expect-error Vite serves the TypeScript module directly in browser tests.
    const { readVerticalCalibration: read, saveVerticalCalibration: save } = await import('/src/waveform/screenCalibration.ts')
    const a = '[1801,1080,0,0,1]', b = '[1802,1080,0,0,1]'
    await save(a, 5); await save(b, 6)
    let rejected = false
    try { await save(a, Infinity) } catch { rejected = true }
    return { a: read(a), b: read(b), missing: read('[1803,1080,0,0,1]'), rejected }
  })
  expect(result).toEqual({ a: 5, b: 6, missing: null, rejected: true })
})

test('最小支持校准比例下通道标签符合设计且与量程互不重叠', async ({ page }) => {
  await page.goto('/#/login')
  const result = await page.evaluate(async () => {
    // @ts-expect-error Vite serves the TypeScript module directly in browser tests.
    const { drawPlayback, PLAYBACK_LABEL_WIDTH, PX_PER_MM } = await import('/src/waveform/playback.ts')
    // @ts-expect-error Vite serves the TypeScript module directly in browser tests.
    const { MIN_CALIBRATION_PERCENT } = await import('/src/waveform/screenCalibration.ts')
    const canvas = document.createElement('canvas'); document.body.appendChild(canvas)
    const ctx = canvas.getContext('2d')!
    const labels: { text: string; left: number; right: number; top: number; bottom: number; font: string; color: string }[] = []
    const circles: { center: number; radius: number }[] = []
    const arc = ctx.arc.bind(ctx)
    ctx.arc = (x, y, radius, start, end, ccw) => {
      if (x < PLAYBACK_LABEL_WIDTH) circles.push({ center: x, radius })
      arc(x, y, radius, start, end, ccw)
    }
    const original = ctx.fillText.bind(ctx)
    ctx.fillText = (text, x, y, maxWidth) => {
      const metrics = ctx.measureText(text)
      const width = Math.min(metrics.width, maxWidth ?? Infinity)
      const left = ctx.textAlign === 'right' ? x - width : ctx.textAlign === 'center' ? x - width / 2 : x
      if (x < PLAYBACK_LABEL_WIDTH) labels.push({ text, left, right: left + width, top: y - metrics.actualBoundingBoxAscent, bottom: y + metrics.actualBoundingBoxDescent, font: ctx.font, color: String(ctx.fillStyle) })
      if (maxWidth === undefined) original(text, x, y); else original(text, x, y, maxWidth)
    }
    const scale = PX_PER_MM * MIN_CALIBRATION_PERCENT / 100
    drawPlayback(canvas, { first_sample_index: 0, sample_count: 2500, eeg: [Array(2500).fill(0)], position: 0,
      verticalPixelsPerMm: scale, visibleChannels: [0], sensitivity: 1000, seconds: 10,
      viewport: { width: 629, height: 200, top: 0, left: 0 } }, ['较长的通道名称'], 250)
    canvas.remove(); return { labels, circles, height: scale * 10 }
  })
  expect(result.labels).toHaveLength(4)
  const number = result.labels.find(label => label.text === '1')!
  const name = result.labels.find(label => label.text.endsWith('…'))!
  expect(number).toMatchObject({ font: /^14px/, color: '#ffffff' })
  expect(name).toMatchObject({ font: /^24px/, color: '#b7bdc5' })
  expect(result.circles).toEqual([{ center: 20, radius: 11.35 }])
  expect(name.left).toBe(20 + 12 + 7)
  const amplitudeLeft = Math.min(...result.labels.filter(label => label.text.endsWith(' µV')).map(label => label.left))
  expect(amplitudeLeft - name.right).toBeGreaterThanOrEqual(20)
  for (const label of result.labels) {
    expect(label.top, label.text).toBeGreaterThanOrEqual(0)
    expect(label.bottom, label.text).toBeLessThanOrEqual(result.height)
  }
  for (let i = 0; i < result.labels.length; i++) for (let j = i + 1; j < result.labels.length; j++) {
    const a = result.labels[i]!, b = result.labels[j]!
    expect(a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top, `${a.text} 与 ${b.text}`).toBe(true)
  }
})

test('通道曲线为 1 px，坐标匹配灵敏度，隐藏通道后保持原编号及颜色', async ({ page }) => {
  await page.goto('/#/login')
  const results = await page.evaluate(async () => {
    // @ts-expect-error Vite serves the TypeScript module directly in browser tests.
    const { drawPlayback, PLAYBACK_LABEL_WIDTH } = await import('/src/waveform/playback.ts')
    function render(channels: number[], sensitivity: number) {
      const canvas = document.createElement('canvas'); document.body.appendChild(canvas)
      const ctx = canvas.getContext('2d')!
      const text: { text: string; x: number; y: number }[] = []
      const traces: { color: string; width: number }[] = []; const circles: string[] = []
      const fillText = ctx.fillText.bind(ctx); const stroke = ctx.stroke.bind(ctx); const arc = ctx.arc.bind(ctx)
      ctx.fillText = (value, x, y) => { text.push({ text: value, x, y }); fillText(value, x, y) }
      ctx.stroke = () => {
        const color = String(ctx.strokeStyle)
        if (circles.includes(color)) traces.push({ color, width: ctx.lineWidth })
        stroke()
      }
      ctx.arc = (x, y, radius, start, end, ccw) => {
        if (x < PLAYBACK_LABEL_WIDTH) circles.push(String(ctx.fillStyle))
        arc(x, y, radius, start, end, ccw)
      }
      drawPlayback(canvas, { first_sample_index: 0, sample_count: 2500, eeg: Array.from({ length: 32 }, () => Array(2500).fill(0)),
        visibleChannels: channels, sensitivity, seconds: 10, position: 2500, viewport: { width: 800, height: 2300, top: 0, left: 0 } },
        Array.from({ length: 32 }, (_, i) => `CH${i + 1}`), 250)
      canvas.remove(); return { text, traces, circles }
    }
    return { all: render(Array.from({ length: 32 }, (_, i) => i), 50), selected: render([1, 7, 31], 25) }
  })
  expect(new Set(results.all.circles).size).toBe(32)
  expect(results.all.traces).toEqual(results.all.circles.map(color => ({ color, width: 1 })))
  expect(results.selected.circles).toEqual([results.all.circles[1], results.all.circles[7], results.all.circles[31]])
  for (const number of ['2', '8', '32']) expect(results.selected.text.some(item => item.text === number)).toBe(true)
  expect(results.all.text.some(item => item.text === '时间（s）')).toBe(true)
  const bounds = results.all.text.filter(item => /^[+−-][\d.]+ µV$/.test(item.text))
  expect(bounds).toHaveLength(64)
  // A 10mm channel extends 5mm above and below zero.
  expect(bounds[0]!.text).toBe('+250 µV')
  expect(bounds[1]!.text).toBe('−250 µV')
  expect(results.selected.text.some(item => item.text === '+125 µV')).toBe(true)
})

test('8和16通道铺满并保持上下留白，32通道滚动到底部', async ({ page }) => {
  await page.goto('/#/login')
  const frames = await page.evaluate(async () => {
    // @ts-expect-error Vite serves the TypeScript module directly in browser tests.
    const { drawPlayback, playbackLayout } = await import('/src/waveform/playback.ts')
    // @ts-expect-error Vite serves the TypeScript module directly in browser tests.
    const { montageChannelOrder, montageElectrodeNames } = await import('/src/waveform/montage.ts')
    const canvas = document.createElement('canvas'); document.body.appendChild(canvas)
    const ctx = canvas.getContext('2d')!
    const rectangles: { y: number; height: number }[] = []
    const labels: string[] = []
    const runs: { value: string; y: number; font: string }[] = []
    const rect = ctx.strokeRect.bind(ctx); const text = ctx.fillText.bind(ctx)
    ctx.strokeRect = (x, y, width, height) => { rectangles.push({ y, height }); rect(x, y, width, height) }
    ctx.fillText = (value, x, y) => { labels.push(value); runs.push({ value, y, font: ctx.font }); text(value, x, y) }
    const results = []
    for (const count of [8, 16, 32]) {
      const layout = playbackLayout(880, count, 16, 28)
      for (const top of count > 16 ? [0, layout.height - 880] : [0]) {
        rectangles.length = 0; labels.length = 0; runs.length = 0
        drawPlayback(canvas, { first_sample_index: 0, sample_count: 0, eeg: [], position: 0,
          visibleChannels: Array.from({ length: count }, (_, i) => i), sensitivity: 50, seconds: 10,
          verticalPixelsPerMm: 5, layout, viewport: { width: 800, height: 880, left: 0, top } },
          montageElectrodeNames(montageChannelOrder(null, count)), 250)
        results.push({ count, top, layout, rectangles: [...rectangles], labels: [...labels], runs: [...runs] })
      }
    }
    canvas.remove(); return results
  })
  for (const frame of frames) {
    expect(frame.rectangles).toHaveLength(Math.min(frame.count, 16))
    expect(frame.rectangles[0]!.y).toBe(16)
    const last = frame.rectangles.at(-1)!
    expect(last.y + last.height).toBe(880 - 48 - 16)
    expect(frame.labels).toContain('时间（s）')
    const bound = Number((frame.layout.rowHeight / 5 / 2 * 50).toFixed(1))
    expect(frame.labels).toContain(`+${bound} µV`)
    if (frame.count <= 16) expect(frame.layout.height).toBe(880)
    else expect(frame.layout.height).toBeGreaterThan(880)
  }
  for (const [frame, prefix, suffix] of [[frames[0]!, 'CP', '3'], [frames[0]!, 'CP', 'z'],
    [frames[1]!, 'F', 'pz'], [frames.at(-1)!, 'F', 'p1'], [frames.at(-1)!, 'P', '8']] as const) {
    const index = frame.runs.findIndex((run, i) => run.value === prefix && frame.runs[i + 1]?.value === suffix)
    expect(index, prefix + suffix).toBeGreaterThanOrEqual(0)
    expect(frame.runs[index]!.font).toMatch(/^24px/)
    expect(frame.runs[index + 1]!.font).toMatch(/^18px/)
    expect(frame.runs[index + 1]!.y).toBeGreaterThan(frame.runs[index]!.y)
  }
})
