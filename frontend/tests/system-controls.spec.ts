import { expect, test, type Page } from '@playwright/test'

test('系统信息和数据磁盘优先由 Electron 获取，缺失时回退后端', async ({ page }) => {
  await page.addInitScript(() => {
    const state = window as unknown as { useFallback: boolean; eegSystem: object }
    state.useFallback = false
    state.eegSystem = {
      information: async () => ({ cpu: 'Electron CPU', memory_bytes: 8 * 1024 ** 3, resolution: '1920 × 1200', operating_system: 'Windows 11', computer_name: 'NATIVE-PC', networks: [{ name: 'LAN', addresses: ['10.0.0.2'], mac: 'AA:BB' }], reason: '', ...(state.useFallback ? { cpu: null, networks: [{ name: 'LAN', addresses: ['10.0.0.2'], mac: null }] } : {}) }),
      disk: async () => state.useFallback ? null : ({ total_bytes: 100 * 1024 ** 3, used_bytes: 40 * 1024 ** 3, available_bytes: 60 * 1024 ** 3 }),
    }
  })
  let infoRequests = 0, diskRequests = 0
  await page.route('**/api/system/controls/information', route => { infoRequests++; return route.fulfill({ json: { cpu: 'Python CPU', memory_bytes: 1, resolution: null, operating_system: null, computer_name: null, networks: [{ name: 'LAN', addresses: ['10.0.0.2'], mac: 'AA:CC' }], reason: '' } }) })
  await page.route('**/api/system/controls/disk', route => { diskRequests++; return route.fulfill({ json: { total_bytes: 50 * 1024 ** 3, used_bytes: 20 * 1024 ** 3, available_bytes: 30 * 1024 ** 3 } }) })
  const controls = await settings(page)
  const panel = page.getByRole('region', { name: '系统信息', exact: true })
  await expect(panel).toContainText('Electron CPU')
  await expect(controls).toContainText('已用 40.00 GB / 100.00 GB')
  await expect(controls.getByText('可用 60.00 GB', { exact: true })).toHaveCSS('font-weight', '700')
  expect(infoRequests).toBe(0); expect(diskRequests).toBe(0)
  await page.evaluate(() => { (window as unknown as { useFallback: boolean }).useFallback = true })
  const dialog = page.getByRole('dialog', { name: '系统设置', exact: true })
  await dialog.getByRole('tab', { name: '事件标记', exact: true }).click()
  await dialog.getByRole('tab', { name: '系统', exact: true }).click()
  await expect(panel).toContainText('Python CPU')
  for (const text of ['NATIVE-PC', '10.0.0.2', 'AA:CC']) {
    await expect(panel).not.toContainText(text)
  }
  await expect(controls).toContainText('可用 30.00 GB')
  expect(infoRequests).toBe(1); expect(diskRequests).toBe(1)
  await page.setViewportSize({ width: 360, height: 780 })
  const diskRow = controls.locator('.settings-disk-row')
  await diskRow.scrollIntoViewIfNeeded()
  expect(await diskRow.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
})

test('Electron 与后端都不能读取磁盘时顶部提示，重开设置后恢复', async ({ page }) => {
  let failed = true
  await page.route('**/api/system/controls/disk', route => failed
    ? route.fulfill({ status: 503, json: { detail: '不可用' } })
    : route.fulfill({ json: { total_bytes: 100 * 1024 ** 3, used_bytes: 60 * 1024 ** 3, available_bytes: 40 * 1024 ** 3 } }))
  const controls = await settings(page)
  await expect(page.locator('.el-message--error').filter({ hasText: '磁盘空间读取失败' })).toBeVisible()
  failed = false
  await expect(controls.getByRole('button', { name: '重试磁盘空间' })).toHaveCount(0)
  await reopenSystem(page)
  await expect(controls).toContainText('可用 40.00 GB')
})

test('系统信息省略计算机名和网络地址，读取失败提示且重开设置可恢复', async ({ page }, info) => {
  let failure: 'http' | 'empty' | null = null
  await page.route('**/api/system/controls/information', route => {
    if (failure === 'http') return route.fulfill({ status: 503, json: { detail: '读取失败' } })
    if (failure === 'empty') return route.fulfill({ json: {
      cpu: null, memory_bytes: null, resolution: null, operating_system: null,
      computer_name: null, networks: [], reason: '系统信息暂时无法读取，请刷新重试',
    } })
    return route.fulfill({ json: {
      cpu: 'Intel 测试处理器', memory_bytes: 16 * 1024 ** 3, resolution: '1920 × 1080',
      operating_system: 'Microsoft Windows 11 中文版 64位', computer_name: 'TEST-PC', reason: '',
      networks: [{ name: '以太网', addresses: ['10.0.0.2'], mac: 'AA-BB-CC-DD-EE-FF' },
        { name: '无线网卡', addresses: ['10.0.1.2'], mac: null }],
    } })
  })
  await settings(page)
  const panel = page.getByRole('region', { name: '系统信息', exact: true })
  for (const text of ['Intel 测试处理器', '16.00 GB', '1920 × 1080', 'Microsoft Windows 11 中文版 64位']) {
    await expect(panel).toContainText(text)
  }
  for (const text of ['计算机名', 'IP 地址', 'MAC 地址', 'TEST-PC', '10.0.0.2', '10.0.1.2', 'AA-BB-CC-DD-EE-FF']) {
    await expect(panel).not.toContainText(text)
  }
  await panel.scrollIntoViewIfNeeded()
  await page.screenshot({ animations: 'disabled', path: info.outputPath('system-information.png') })
  const message = page.getByRole('alert').filter({ hasText: '系统信息获取失败，请重新打开设置后重试。' })
  failure = 'http'
  await reopenSystem(page)
  await expect(panel).toHaveAttribute('aria-busy', 'false')
  await expect(message).toBeVisible()
  await expect(panel.getByText('—', { exact: true })).toHaveCount(5)
  await panel.scrollIntoViewIfNeeded()
  await page.screenshot({ animations: 'disabled', path: info.outputPath('system-information-failure.png') })
  await message.locator('.el-message__closeBtn').click()
  await expect(message).toHaveCount(0)
  failure = 'empty'
  await reopenSystem(page)
  await expect(panel).toHaveAttribute('aria-busy', 'false')
  await expect(message).toBeVisible()
  await expect(panel.getByText('—', { exact: true })).toHaveCount(5)
  failure = null
  await reopenSystem(page)
  await expect(panel).toContainText('Intel 测试处理器')
  await expect(message).toHaveCount(0)
  await page.setViewportSize({ width: 360, height: 780 })
  await panel.scrollIntoViewIfNeeded()
  const box = (await panel.boundingBox())!
  expect(box.width).toBeLessThanOrEqual(360)
  await expect(panel.locator('.el-descriptions__cell').first()).toHaveCSS('overflow-wrap', 'anywhere')
})

async function settings(page: Page) {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await page.getByRole('button', { name: '设置', exact: true }).click()
  await page.getByRole('dialog', { name: '系统设置', exact: true }).getByRole('tab', { name: '系统', exact: true }).click()
  return page.getByRole('region', { name: '系统控制', exact: true })
}
async function reopenSystem(page: Page) {
  const dialog = page.getByRole('dialog', { name: '系统设置', exact: true })
  await dialog.getByRole('button', { name: '关闭', exact: true }).last().click()
  await page.getByRole('button', { name: '设置', exact: true }).click()
  await page.getByRole('dialog', { name: '系统设置', exact: true }).getByRole('tab', { name: '系统', exact: true }).click()
}
const hardware = () => ({ platform: 'win32', volume: { supported: true, value: 40, muted: true, device_id: 'speaker', device_name: '默认扬声器', reason: '' }, displays: [
  { id: 'panel-a', name: '显示器 A', supported: true, value: 60, reason: '' },
  { id: 'panel-b', name: '显示器 B', supported: true, value: 80, reason: '' },
], brightness_reason: '' })

test('每次打开设置读取一次，停留和切换分类不轮询', async ({ page }) => {
  // Virtual time must not expire a real network health probe while exercising
  // hardware refresh cadence. Connection failures have dedicated tests.
  await page.addInitScript(() => {
    const fetch = window.fetch.bind(window)
    window.fetch = (input, init) => typeof input === 'string' && input.endsWith('/api/health')
      ? Promise.resolve(new Response(JSON.stringify({ status: 'ok', instance_id: 'test' }), { headers: { 'Content-Type': 'application/json' } }))
      : fetch(input, init)
  })
  await page.clock.install()
  let reads = 0
  await page.route('**/api/system/controls', route => {
    reads++
    return route.fulfill({ json: hardware() })
  })
  const controls = await settings(page)
  await expect(controls.getByRole('slider', { name: '系统音量', exact: true })).toHaveAttribute('aria-valuenow', '40')
  expect(reads).toBe(1)
  await page.clock.runFor(16_000)
  expect(reads).toBe(1)
  const dialog = page.getByRole('dialog', { name: '系统设置', exact: true })
  await dialog.getByRole('tab', { name: '事件标记', exact: true }).click()
  await dialog.getByRole('tab', { name: '系统', exact: true }).click()
  await page.clock.runFor(6_000)
  expect(reads).toBe(1)
  await dialog.getByRole('button', { name: '关闭', exact: true }).last().click()
  await page.getByRole('button', { name: '设置', exact: true }).click()
  await expect.poll(() => reads).toBe(2)
})

test('隐藏硬件选择和名称，自动控制首个可调屏幕并展示读回值', async ({ page }, info) => {
  const state = hardware()
  await page.route('**/api/system/controls', route => route.fulfill({ json: state }))
  await page.route('**/api/system/controls/volume', async route => {
    expect(route.request().postDataJSON()).toEqual({ value: 41, device_id: 'speaker' })
    state.volume.value = 42
    await route.fulfill({ json: state.volume })
  })
  await page.route('**/api/system/controls/brightness', async route => {
    expect(route.request().postDataJSON()).toEqual({ value: 61, display_id: 'panel-a' })
    state.displays[0]!.value = 62
    await route.fulfill({ json: state.displays[0] })
  })
  const controls = await settings(page)
  const volume = controls.getByRole('slider', { name: '系统音量', exact: true })
  const brightness = controls.getByRole('slider', { name: '屏幕亮度', exact: true })
  await expect(volume).toHaveAttribute('aria-valuenow', '40')
  await expect(controls.getByText('已静音', { exact: true })).toBeVisible()
  await expect(controls.getByRole('combobox')).toHaveCount(0)
  await expect(controls.getByText('默认扬声器', { exact: true })).toHaveCount(0)
  await expect(brightness).toHaveAttribute('aria-disabled', 'false')
  await expect(brightness).toHaveAttribute('aria-valuenow', '60')
  await volume.press('ArrowRight')
  await expect(volume).toHaveAttribute('aria-valuenow', '42')
  await brightness.press('ArrowRight')
  await expect(brightness).toHaveAttribute('aria-valuenow', '62')
  await expect(controls.locator('.settings-control-caption')).toHaveText(['系统音量42%', '屏幕亮度62%'])
  await page.screenshot({ animations: 'disabled', path: info.outputPath('system-controls-supported.png') })
})

test('写入期间禁止关闭，失败后读取实际状态，读取失败则禁用滑块', async ({ page }) => {
  const state = hardware()
  let getFails = false
  await page.route('**/api/system/controls', route => getFails ? route.fulfill({ status: 503, json: { detail: 'unavailable' } }) : route.fulfill({ json: state }))
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/system/controls/volume', async route => {
    await gate
    state.volume.value = 45
    await route.fulfill({ status: 503, json: { detail: 'write outcome uncertain' } })
  })
  const controls = await settings(page)
  const volume = controls.getByRole('slider', { name: '系统音量', exact: true })
  await volume.press('ArrowRight')
  const dialog = page.getByRole('dialog', { name: '系统设置', exact: true })
  for (const close of await dialog.getByRole('button', { name: '关闭', exact: true }).all()) await expect(close).toBeDisabled()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeVisible()
  release()
  await expect(page.locator('.el-message--error').filter({ hasText: '本地服务暂不可用' })).toBeVisible()
  await expect(volume).toHaveAttribute('aria-valuenow', '45')
  getFails = true
  await volume.press('ArrowRight')
  await expect(controls.getByRole('alert')).toHaveCount(0)
  await expect(volume).toHaveAttribute('aria-disabled', 'true')
})

test('连续调整合并请求，刷新后自动匹配可用显示器且不自动写入', async ({ page }) => {
  const state = hardware()
  await page.route('**/api/system/controls', route => route.fulfill({ json: state }))
  const writes: number[] = []
  await page.route('**/api/system/controls/volume', async route => {
    const value = route.request().postDataJSON().value as number
    writes.push(value)
    state.volume.value = value
    await route.fulfill({ json: state.volume })
  })
  const controls = await settings(page)
  const volume = controls.getByRole('slider', { name: '系统音量', exact: true })
  await expect(volume).toHaveAttribute('aria-valuenow', '40')
  await expect(volume).toHaveAttribute('aria-disabled', 'false')
  await volume.focus()
  await page.keyboard.press('ArrowRight')
  await page.keyboard.press('ArrowRight')
  await page.keyboard.press('ArrowRight')
  await expect(volume).toHaveAttribute('aria-valuenow', '43')
  await expect.poll(() => writes.at(-1)).toBe(43)
  expect(writes.length).toBeLessThanOrEqual(2)
  const brightnessWrites: string[] = []
  page.on('request', request => { if (request.url().endsWith('/controls/brightness')) brightnessWrites.push(request.url()) })
  state.displays = [state.displays[1]!]
  await reopenSystem(page)
  await expect(controls.getByRole('slider', { name: '屏幕亮度', exact: true })).toHaveAttribute('aria-valuenow', '80')
  expect(brightnessWrites).toEqual([])
  state.displays = []
  await reopenSystem(page)
  await expect(controls.getByRole('slider', { name: '屏幕亮度', exact: true })).toHaveAttribute('aria-disabled', 'true')
})

test('系统设置正常显示时不提供两个手动刷新按钮', async ({ page }, info) => {
  await page.route('**/api/system/controls', r => r.fulfill({ json: hardware() }))
  await page.route('**/api/system/controls/disk', r => r.fulfill({ json: { total_bytes: 100 * 1024 ** 3, used_bytes: 40 * 1024 ** 3, available_bytes: 60 * 1024 ** 3 } }))
  await page.route('**/api/system/controls/information', r => r.fulfill({ json: { cpu: '测试处理器', memory_bytes: 8 * 1024 ** 3, resolution: '1920 × 1080', operating_system: 'Windows 11', computer_name: 'TEST-PC', networks: [], reason: '' } }))
  const controls = await settings(page)
  const panel = page.getByRole('region', { name: '系统信息', exact: true })
  await expect(panel).toContainText('测试处理器')
  await expect(controls.getByRole('button', { name: '刷新系统状态' })).toHaveCount(0)
  await expect(panel.getByRole('button', { name: '刷新系统信息' })).toHaveCount(0)
  await expect(controls.getByRole('slider', { name: '系统音量' })).toBeVisible()
  await page.screenshot({ path: info.outputPath('system-no-refresh.png'), animations: 'disabled' })
})
