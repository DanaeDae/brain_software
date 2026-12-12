import { expect, test, type Page } from '@playwright/test'

async function settings(page: Page) {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page.getByRole('button', { name: '设置', exact: true })).toBeVisible()
  const response = await page.request.get('/api/settings/screen-calibrations')
  const rows = response.ok() ? await response.json() : []
  for (const row of rows) await page.request.put('/api/settings/screen-calibrations', { headers: { 'X-EEG-Client': 'desktop' }, data: { context_key: row.context_key, horizontal_px_per_mm: null, vertical_px_per_mm: null } })
  await page.getByRole('button', { name: '设置', exact: true }).click()
  const panel = page.getByRole('dialog', { name: '系统设置', exact: true })
  await panel.getByRole('tab', { name: '屏幕校准', exact: true }).click()
  return panel
}

async function calibration(page: Page) {
  return page.evaluate(async () => {
    // @ts-expect-error browser Vite module
    const { readScreenCalibration, screenCalibrationContext } = await import('/src/waveform/screenCalibration.ts')
    return readScreenCalibration(screenCalibrationContext())
  })
}

test('标尺下方循环播放对齐演示，并遵守减少动态效果设置', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'no-preference' })
  const panel = await settings(page)
  const demonstration = panel.locator('.screen-calibration-illustration')
  const images = demonstration.locator('img')
  const hand = demonstration.locator('.screen-calibration-illustration-hand')

  await expect(demonstration).toBeVisible()
  await expect(demonstration).toHaveAttribute('aria-hidden', 'true')
  await expect(images).toHaveCount(2)
  await images.evaluateAll(elements => Promise.all(elements.map(image => (image as HTMLImageElement).decode())))
  await expect(hand).toHaveCSS('animation-duration', '2s, 2s')
  await expect(hand).toHaveCSS('animation-iteration-count', 'infinite, infinite')

  await page.emulateMedia({ reducedMotion: 'reduce' })
  await expect(hand).toHaveCSS('animation-name', 'none')
  await expect(hand).toHaveCSS('transform', 'none')
  await expect(hand).toHaveCSS('opacity', '1')
  await panel.getByRole('tab', { name: '系统', exact: true }).click()
  await expect(demonstration).toBeHidden()
})

test('本地开发按当前屏幕自动计算标尺，换屏和缩放时立即更新', async ({ page }, info) => {
  const builtin = { x: 0, y: 0, width: 1728, height: 1117, widthMm: 344.2447, heightMm: 222.5239, scale: 2 }
  const external = { x: -800, y: -1440, width: 3440, height: 1440, widthMm: 816.5981, heightMm: 338.6667, scale: 1 }
  await page.route('**/__eeg_dev/display-geometry', route => route.fulfill({ json: [builtin, external] }))
  const setDisplay = ({ display, zoom }: { display: typeof builtin; zoom: number }) => {
    Object.defineProperties(screen, {
      width: { configurable: true, value: display.width },
      height: { configurable: true, value: display.height },
      availLeft: { configurable: true, value: display.x },
      availTop: { configurable: true, value: display.y + 30 },
    })
    Object.defineProperty(window, 'devicePixelRatio', { configurable: true, value: display.scale * zoom })
  }
  await page.addInitScript(setDisplay, { display: builtin, zoom: 1 })
  const panel = await settings(page)
  const scale = panel.getByRole('spinbutton', { name: '标尺比例', exact: true })
  await expect(scale).toHaveValue('133')
  await expect.poll(async () => (await calibration(page)).vertical).toBeCloseTo(builtin.height / builtin.heightMm)
  await panel.screenshot({ path: info.outputPath('auto-calibration-builtin.png'), animations: 'disabled' })

  const changes: string[] = []
  page.on('request', request => {
    if (request.method() === 'PUT' && request.url().endsWith('/api/settings/screen-calibrations')) changes.push(request.url())
  })
  await page.evaluate(setDisplay, { display: external, zoom: 1 })
  await expect(scale).toHaveValue('112')
  await expect(scale).toBeEnabled()
  await expect.poll(async () => (await calibration(page)).horizontal).toBeCloseTo(external.width / external.widthMm)
  await panel.screenshot({ path: info.outputPath('auto-calibration-external.png'), animations: 'disabled' })
  await page.evaluate(setDisplay, { display: external, zoom: 1.25 })
  await expect(scale).toHaveValue('89')
  await expect.poll(async () => (await calibration(page)).vertical).toBeCloseTo(external.height / external.heightMm / 1.25)
  expect(changes).toEqual([])

  const saved = page.waitForResponse(response => response.url().endsWith('/api/settings/screen-calibrations') && response.request().method() === 'PUT')
  await scale.fill('95')
  await scale.blur()
  expect((await saved).ok()).toBe(true)
  await page.evaluate(setDisplay, { display: builtin, zoom: 1 })
  await expect(scale).toHaveValue('133')
  await page.evaluate(setDisplay, { display: external, zoom: 1.25 })
  await expect(scale).toHaveValue('95')
  expect((await calibration(page)).horizontal).toBeCloseTo(96 / 25.4 * 0.95)
})

test('一级页面同一行调节比例，有直尺刻线并保存到两个方向', async ({ page }, info) => {
  const panel = await settings(page)
  const content = panel.getByRole('tabpanel', { name: '屏幕校准', exact: true })
  const scale = content.getByRole('spinbutton', { name: '标尺比例', exact: true })
  await expect(scale).toHaveValue('100')
  await expect(content.getByRole('radio')).toHaveCount(0)
  await expect(content.getByRole('checkbox')).toHaveCount(0)
  await expect(content.getByRole('button', { name: '屏幕校准', exact: true })).toHaveCount(0)
  await expect(content.getByText(/未校准|默认横纵共用|保存后同时|更换屏幕/)).toHaveCount(0)
  const ruler = content.getByRole('img', { name: '3厘米横向校准标尺' })
  await expect(ruler).toBeVisible()
  await expect(content.getByText('请使用直尺完成校准（cm）', { exact: true })).toBeVisible()
  await expect(content.getByText('70%', { exact: true })).toBeVisible()
  const upperLimit = content.getByText('400%', { exact: true })
  await expect(upperLimit).toBeVisible()
  await expect(ruler.locator('text')).toHaveText(['0cm', '1cm', '2cm', '3cm'])
  await expect(ruler.locator('line')).toHaveCount(32)
  const sliderBox = (await content.getByRole('slider').boundingBox())!
  const inputBox = (await scale.boundingBox())!
  expect(inputBox.x).toBeGreaterThan(sliderBox.x + sliderBox.width)
  expect(inputBox.y + inputBox.height / 2).toBeCloseTo(sliderBox.y + sliderBox.height / 2, 0)
  expect(await upperLimit.evaluate(el => {
    const range = document.createRange()
    range.selectNodeContents(el)
    return range.getClientRects().length
  })).toBe(1)
  await panel.screenshot({ path: info.outputPath('settings-screen-calibration-default.png'), animations: 'disabled' })
  await expect(page.getByRole('dialog')).toHaveCount(1)
  await expect(content.locator('p').filter({ hasText: '请用实体尺' })).toHaveCount(0)
  const help = content.getByRole('button', { name: '标尺比例说明', exact: true })
  await help.hover()
  await expect(page.getByRole('tooltip')).toHaveText('请用实体尺对齐下方标尺的 0 和 3 cm 刻度，调节比例，直到长度正好为 3 cm。')
  await expect(page.getByRole('tooltip')).toHaveCSS('opacity', '1')
  await page.screenshot({ path: info.outputPath('screen-calibration-tooltip.png') })
  await scale.hover()
  await help.focus()
  await expect(page.getByRole('tooltip')).toBeVisible()
  await scale.fill('132.3'); await scale.focus()
  await panel.screenshot({ path: info.outputPath('screen-calibration-focused.png'), animations: 'disabled' })
  const saved = page.waitForResponse(response => response.url().endsWith('/api/settings/screen-calibrations') && response.request().method() === 'PUT')
  await scale.press('Enter')
  expect((await saved).ok()).toBe(true)
  const slider = content.getByRole('slider')
  await expect(slider).toHaveAttribute('aria-valuenow', '132.3')
  await expect(scale).toHaveValue('132')
  await slider.hover()
  await expect(page.getByRole('tooltip')).toHaveText('132%')
  await scale.hover()
  await expect(page.getByRole('tooltip')).toBeHidden()
  await expect(page.locator('.el-message--success').filter({ hasText: '屏幕校准已保存' })).toHaveCount(0)
  await expect(panel).toBeVisible()
  const value = await calibration(page)
  expect(value.horizontal).toBeCloseTo(96 / 25.4 * 1.323)
  expect(value.vertical).toBeCloseTo(value.horizontal!)
  await panel.screenshot({ path: info.outputPath('settings-screen-calibration.png'), animations: 'disabled' })
  await panel.getByRole('tab', { name: '系统', exact: true }).click()
  await expect(panel.getByRole('region', { name: '屏幕校准', exact: true })).toHaveCount(0)
  await panel.getByRole('button', { name: '关闭', exact: true }).last().click()
  await page.reload()
  await page.getByRole('button', { name: '设置', exact: true }).click()
  await panel.getByRole('tab', { name: '屏幕校准', exact: true }).click()
  await expect(scale).toHaveValue('132')
  const rulerLength = await ruler.locator('line').first().evaluate(line => line.getBoundingClientRect().width)
  expect(rulerLength).toBeCloseTo(30 * 96 / 25.4 * 1.323)
})

test('自动保存失败不应用新比例，切换分类保留草稿并可继续编辑', async ({ page }) => {
  const panel = await settings(page)
  const scale = panel.getByRole('spinbutton', { name: '标尺比例', exact: true })
  await page.route('**/api/settings/screen-calibrations', route => route.request().method() === 'PUT' ? route.fulfill({ status: 503, json: {} }) : route.continue())
  const failedSave = page.waitForResponse(response => response.url().endsWith('/api/settings/screen-calibrations') && response.request().method() === 'PUT')
  await scale.fill('140'); await scale.blur()
  expect((await failedSave).status()).toBe(503)
  await expect(page.locator('.el-message--error').filter({ hasText: '屏幕校准无法保存' })).toBeVisible()
  await expect(panel.getByText(/屏幕校准无法保存/)).toHaveCount(0)
  expect(await calibration(page)).toEqual({ horizontal: null, vertical: null })
  await panel.getByRole('tab', { name: '系统', exact: true }).click()
  await panel.getByRole('tab', { name: '屏幕校准', exact: true }).click()
  await expect(scale).toHaveValue('140')
  await page.unroute('**/api/settings/screen-calibrations')
  await page.evaluate(() => {
    const original = Storage.prototype.setItem
    Object.assign(window, { restoreStorage: () => { Storage.prototype.setItem = original } })
    Storage.prototype.setItem = function (key, value) {
      if (key.startsWith('eeg.')) throw new DOMException('Full', 'QuotaExceededError')
      original.call(this, key, value)
    }
  })
  const retried = page.waitForResponse(response => response.url().endsWith('/api/settings/screen-calibrations') && response.request().method() === 'PUT')
  await expect(panel.getByRole('button', { name: '重试', exact: true })).toHaveCount(0)
  await scale.fill('141')
  await scale.blur()
  expect((await retried).ok()).toBe(true)
  await expect(page.locator('.el-message--success').filter({ hasText: '屏幕校准已保存' })).toHaveCount(0)
  await page.evaluate(() => (window as unknown as { restoreStorage: () => void }).restoreStorage())
  const value = await calibration(page)
  expect(value.horizontal).toBeCloseTo(96 / 25.4 * 1.41)
  expect(value.vertical).toBeCloseTo(value.horizontal!)
})

test('窄屏高比例标尺不缩放失真，切换屏幕后拒绝旧草稿保存', async ({ page }, info) => {
  await page.setViewportSize({ width: 390, height: 800 })
  const panel = await settings(page)
  const scale = panel.getByRole('spinbutton', { name: '标尺比例', exact: true })
  await scale.fill('400'); await scale.blur()
  const ruler = panel.getByRole('img', { name: /厘米横向校准标尺/ })
  await expect(ruler).toHaveAttribute('aria-label', '1厘米横向校准标尺')
  await panel.getByRole('button', { name: '标尺比例说明', exact: true }).hover()
  await expect(page.getByRole('tooltip')).toContainText('0 和 1 cm 刻度')
  await expect(page.getByRole('tooltip')).toHaveCSS('opacity', '1')
  await page.screenshot({ path: info.outputPath('screen-calibration-tooltip-narrow.png') })
  await scale.hover()
  await expect(page.getByRole('tooltip')).toBeHidden()
  const length = await ruler.locator('line').first().evaluate(el => el.getBoundingClientRect().width)
  expect(length).toBeCloseTo(10 * 96 / 25.4 * 4, 0)
  expect(await panel.locator('.el-dialog').evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
  await expect(scale).toBeInViewport()
  await panel.screenshot({ path: info.outputPath('screen-calibration-narrow.png'), animations: 'disabled' })
  await page.evaluate(() => { Object.defineProperty(screen, 'availLeft', { configurable: true, value: 2000 }); window.dispatchEvent(new Event('resize')) })
  await expect(page.locator('.el-message--warning').filter({ hasText: '屏幕显示设置已变化' })).toBeVisible()
  await expect(scale).toBeDisabled()
})

test('旧纵向数据导入数据库且不覆盖已有校准，刷新后不依赖本地存储', async ({ page }) => {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page.getByRole('region', { name: '患者列表' })).toBeVisible()
  const result = await page.evaluate(async () => {
    // @ts-expect-error browser Vite module
    const { readScreenCalibration: read, saveScreenCalibration: save, loadScreenCalibrations: load, SCREEN_CALIBRATION_STORAGE_KEY: key } = await import('/src/waveform/screenCalibration.ts')
    const a = '[1701,1080,0,0,1]', b = '[1702,1080,0,0,1]'
    // A pre-existing DB value wins over the legacy source.
    await fetch('/api/settings/screen-calibrations', { method: 'PUT', headers: { 'Content-Type': 'application/json', 'X-EEG-Client': 'desktop' }, body: JSON.stringify({ context_key: a, horizontal_px_per_mm: 4, vertical_px_per_mm: 5 }) })
    localStorage.setItem(key, JSON.stringify({ version: 1, screens: { [a]: 6, [b]: 6, invalid: 5 } }))
    await load()
    let rejected = false
    try { await save(a, { horizontal: Infinity, vertical: 5 }) } catch { rejected = true }
    return { a: read(a), b: read(b), missing: read('[1703,1080,0,0,1]'), rejected, removed: localStorage.getItem(key) === null }
  })
  expect(result).toEqual({ a: { horizontal: 4, vertical: 5 }, b: { horizontal: null, vertical: 6 }, missing: { horizontal: null, vertical: null }, rejected: true, removed: true })
  await page.reload()
  await expect(page.getByRole('region', { name: '患者列表' })).toBeVisible()
  const restored = await page.evaluate(async () => {
    // @ts-expect-error browser Vite module
    const { loadScreenCalibrations, readScreenCalibration } = await import('/src/waveform/screenCalibration.ts')
    await loadScreenCalibrations()
    return readScreenCalibration('[1702,1080,0,0,1]')
  })
  expect(restored).toEqual({ horizontal: null, vertical: 6 })
})

test('校准读取失败时顶部提示并禁止编辑，同步恢复后可继续', async ({ page }) => {
  await page.route('**/api/settings/screen-calibrations', route => route.fulfill({ status: 503, json: {} }))
  const panel = await settings(page)
  const scale = panel.getByRole('spinbutton', { name: '标尺比例', exact: true })
  const warning = page.locator('.el-message--warning').filter({ hasText: '屏幕校准读取失败' })
  await expect(warning).toBeVisible()
  await expect(panel.getByRole('alert')).toHaveCount(0)
  await expect(scale).toBeDisabled()
  await page.unroute('**/api/settings/screen-calibrations')
  await expect(panel.getByRole('button', { name: '重试屏幕校准' })).toHaveCount(0)
  await page.evaluate(() => window.dispatchEvent(new Event('focus')))
  await expect(scale).toBeEnabled()
  await expect(warning).toHaveCount(0)
})
