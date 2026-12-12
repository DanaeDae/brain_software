import { expect, test } from '@playwright/test'
import { installRecordSavePicker } from './fixtures/record-save-picker'

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    const host = window as unknown as { CefClient: object; nativeCalls: { method: string; args: unknown[] }[]; nativeEvent: (code: number) => void; failNative: boolean }
    const callbacks = new Map<string, (code: number, data: string) => void>()
    let next = 0, binding = ''
    host.nativeCalls = []
    host.nativeEvent = code => callbacks.get(binding)?.(code, '')
    host.CefClient = {
      SetCallback(fn: (code: number, data: string) => void) { const id = String(++next); callbacks.set(id, fn); return id },
      RemoveCallback(id: string) { callbacks.delete(id) },
      Call(id: string, plugin: string, method: string, ...args: unknown[]) {
        if (method === 'bind_window') { binding = id; return }
        if (plugin === 'Browser' && !['bind_frame', 'send_msg'].includes(method)) host.nativeCalls.push({ method, args })
        // Restoring can briefly move focus before native dragging takes over.
        if (method === 'restore') window.dispatchEvent(new Event('blur'))
        const config: Record<string, string> = { product: 'EEG测试窗口', maximize: '0', topmost: '0' }
        setTimeout(() => callbacks.get(id)?.(host.failNative ? -1 : 0, method === 'key_read' ? config[String(args[3])]! : ''), 10)
      },
    }
  })
})

test('数据管理导出后仍可操作顶部窗口，取消离页也不释放桌面连接', async ({ page }) => {
  await installRecordSavePicker(page)
  await page.route('**/api/patients/records?*', route => route.fulfill({ json: {
    items: [{ id: 1, patient_id: 'window-lifecycle', patient_name: '窗口回归',
      source_type: 'synthetic', device_name: '模拟设备', eeg_number: 'SIM-WINDOW',
      recorded_at: 1792720000, duration_seconds: 3, channel_count: 16, sample_rate: 250,
      filename: 'window-test.eegrecord.zip', size_bytes: 13, available: true }],
    total: 1, page: 1, page_size: 20,
  } }))
  const job = { job_id: 'window-export', record_id: 1, format: 'edf', state: 'ready', stage: null, progress: 1, warnings: [], filename: 'SIM-WINDOW.edf' }
  await page.route('**/api/patients/window-lifecycle/records/1/exports', route => route.fulfill({ status: 202, json: job }))
  await page.route('**/api/exports/window-export', route => route.fulfill({ json: route.request().method() === 'DELETE' ? { ...job, state: 'cancelled' } : job }))
  await page.route('**/api/exports/window-export/download', route => route.fulfill({
    contentType: 'application/octet-stream', headers: { 'Content-Disposition': 'attachment; filename="SIM-WINDOW.edf"' },
    body: 'download fixture',
  }))
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/workstation/)
  await page.goto('/#/workstation/data-management')
  const controls = page.getByRole('group', { name: '窗口操作' })
  await expect(controls.getByRole('button', { name: '置顶', exact: true })).toBeEnabled()
  await page.getByRole('checkbox', { name: '选择检查 SIM-WINDOW', exact: true }).locator('..').click()
  await page.getByRole('search', { name: '历史检查筛选' }).getByRole('button', { name: '导出', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '数据导出', exact: true })
  await dialog.getByRole('button', { name: '导出', exact: true }).click()
  await expect.poll(() => page.evaluate(() => (window as unknown as { recordSaveTest: { files: { name: string; bytes: number[] }[] } }).recordSaveTest.files)).toEqual([
    { name: 'SIM-WINDOW.edf', bytes: Array.from(Buffer.from('download fixture')) },
  ])
  await expect(page.getByText('文件导出成功', { exact: true })).toBeVisible()
  await expect(dialog).toBeHidden()
  await controls.getByRole('button', { name: '置顶', exact: true }).click()
  await expect(page.getByRole('alertdialog')).toHaveCount(0)
  await expect(controls.getByRole('button', { name: '取消置顶' })).toHaveAttribute('aria-pressed', 'true')
  // A cancelled navigation and a cached page are not destroyed application windows.
  await page.evaluate(() => {
    window.dispatchEvent(new Event('beforeunload'))
    window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: true }))
  })
  await controls.getByRole('button', { name: '还原', exact: true }).click()
  await expect(controls.getByRole('button', { name: '最大化', exact: true })).toBeEnabled()
  await expect(page.getByRole('alertdialog')).toHaveCount(0)
  expect(await page.evaluate(async () => {
    const modulePath = '/src/platform/windows.js'
    const { windows } = await import(modulePath)
    window.dispatchEvent(new PageTransitionEvent('pagehide', { persisted: false }))
    return windows.getState().available
  })).toBe(false)
})

test('桌面桥接支持置顶切换、最大化还原、事件同步与失败反馈', async ({ page }) => {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  const controls = page.getByRole('group', { name: '窗口操作' })
  await expect(controls.getByRole('button', { name: '还原', exact: true })).toBeEnabled()
  await expect(controls.locator('.titlebar-divider')).toBeVisible()
  await expect(controls.getByRole('button')).toHaveCount(4)
  for (const name of ['置顶', '最小化', '还原', '关闭窗口']) {
    const button = controls.getByRole('button', { name, exact: true })
    const tooltip = page.getByRole('tooltip', { name: name === '关闭窗口' ? '隐藏到托盘' : name, exact: true })
    await expect(button).toBeEnabled()
    await expect(button.locator('svg')).toHaveCSS('color', 'rgb(255, 255, 255)')
    await expect(button.locator('svg')).toHaveCSS('width', '20px')
    await button.hover()
    await expect(tooltip).toBeVisible()
    await page.mouse.move(0, 0)
    await expect(tooltip).toBeHidden()
  }
  const minimize = controls.getByRole('button', { name: '最小化', exact: true })
  const [frame, line] = await Promise.all([minimize.boundingBox(), minimize.locator('path').boundingBox()])
  expect(line!.y + line!.height / 2).toBeCloseTo(frame!.y + frame!.height / 2)
  await page.evaluate(() => { (window as unknown as { nativeCalls: unknown[] }).nativeCalls = [] })
  const region = page.locator('.titlebar-drag-region')
  const box = (await region.boundingBox())!
  expect(box.width).toBeGreaterThan(100)
  const calls = () => page.evaluate(() => (window as unknown as { nativeCalls: { method: string; args: unknown[] }[] }).nativeCalls)
  await region.click()
  expect(await calls()).toEqual([])
  await page.mouse.move(box.x + 20, box.y + box.height / 2)
  await page.mouse.down()
  await page.mouse.move(box.x + 40, box.y + box.height / 2)
  await expect.poll(calls).toEqual([
    { method: 'restore', args: ['EEG测试窗口'] }, { method: 'drag', args: ['EEG测试窗口'] },
  ])
  await page.mouse.move(box.x + 60, box.y + box.height / 2)
  await expect.poll(async () => (await calls()).map(call => call.method)).toEqual(['restore', 'drag', 'drag'])
  await page.mouse.up()
  await page.mouse.move(box.x + 70, box.y + box.height / 2)
  expect((await calls()).length).toBe(3)
  await page.mouse.down()
  await page.mouse.move(box.x + 80, box.y + box.height / 2)
  await expect.poll(async () => (await calls()).map(call => call.method)).toEqual(['restore', 'drag', 'drag', 'drag'])
  await page.mouse.up()
  await controls.getByRole('button', { name: '最大化', exact: true }).click()
  await controls.getByRole('button', { name: '置顶', exact: true }).click()
  await expect(controls.getByRole('button', { name: '取消置顶' })).toHaveAttribute('aria-pressed', 'true')
  await controls.getByRole('button', { name: '取消置顶' }).click()
  await expect(controls.getByRole('button', { name: '置顶', exact: true })).toHaveAttribute('aria-pressed', 'false')
  await controls.getByRole('button', { name: '还原', exact: true }).click()
  await controls.getByRole('button', { name: '最大化', exact: true }).click()
  await controls.getByRole('button', { name: '最小化', exact: true }).click()
  await expect(controls.getByRole('button', { name: '还原', exact: true })).toBeEnabled()
  await page.evaluate(() => (window as unknown as { nativeEvent: (code: number) => void }).nativeEvent(8))
  await expect(controls.getByRole('button', { name: '还原', exact: true })).toBeEnabled()
  await page.evaluate(() => (window as unknown as { nativeEvent: (code: number) => void }).nativeEvent(8))
  await expect(controls.getByRole('button', { name: '最大化', exact: true })).toBeEnabled()
  await page.evaluate(() => { (window as unknown as { failNative: boolean }).failNative = true })
  await controls.getByRole('button', { name: '置顶', exact: true }).click()
  await expect(page.locator('.el-message--error')).toContainText('窗口操作失败')
  await expect(controls.getByRole('button', { name: '置顶', exact: true })).toHaveAttribute('aria-pressed', 'false')
  await page.evaluate(() => { (window as unknown as { failNative: boolean }).failNative = false })
  await controls.getByRole('button', { name: '关闭窗口' }).click()
  await expect.poll(() => page.evaluate(() => (window as unknown as { nativeCalls: { method: string; args: unknown[] }[] }).nativeCalls.at(-1))).toEqual({ method: 'hide', args: ['EEG测试窗口'] })
  expect((await calls()).filter(call => call.method === 'drag')).toHaveLength(3)
})

test('登录页关闭窗口，登录后最大化，退出后恢复登录尺寸并居中', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1120, height: 720 })
  await page.addInitScript(() => {
    Object.defineProperty(window, 'outerWidth', { get: () => 1120 })
    Object.defineProperty(window, 'outerHeight', { get: () => 720 })
  })
  await page.goto('/#/login')
  const close = page.getByRole('button', { name: '关闭窗口', exact: true })
  await expect(close).toBeEnabled()
  await expect(close).toBeInViewport()
  await expect(page.getByRole('button', { name: '登录工作站' })).toBeInViewport()
  await page.screenshot({ animations: 'disabled', path: testInfo.outputPath('login-1120x720.png') })
  const calls = () => page.evaluate(() => (window as unknown as { nativeCalls: { method: string; args: unknown[] }[] }).nativeCalls)
  await close.click()
  await expect.poll(calls).toEqual([{ method: 'hide', args: ['EEG测试窗口'] }])
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('wrong')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page.locator('.el-message--error')).toHaveText('账号名或登录密码不正确')
  expect((await calls()).map(c => c.method)).toEqual(['hide'])
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page.getByRole('button', { name: '还原', exact: true })).toBeEnabled()
  await page.getByRole('button', { name: '账号菜单', exact: true }).click()
  await page.getByRole('menuitem', { name: '退出登录', exact: true }).click()
  await expect(close).toBeEnabled()
  await expect.poll(calls).toEqual([
    { method: 'hide', args: ['EEG测试窗口'] },
    { method: 'maximize', args: ['EEG测试窗口'] },
    { method: 'restore', args: ['EEG测试窗口'] },
    { method: 'resize', args: ['EEG测试窗口', 1120, 720] },
    { method: 'grid_view', args: ['EEG测试窗口', 4] },
  ])
})

test('工作站子路由启用工作站窗口模式，业务入口切换不重复最大化', async ({ page }) => {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/workstation\/patients$/)
  const maximizes = () => page.evaluate(() => (window as unknown as { nativeCalls: { method: string }[] }).nativeCalls.filter(call => call.method === 'maximize').length)
  await expect.poll(maximizes).toBe(1)
  await page.getByRole('menuitem', { name: '数据管理', exact: true }).click()
  await expect(page).toHaveURL(/data-management$/)
  expect(await maximizes()).toBe(1)
})

test('顶部与侧栏空白双击切换最大化还原，导航按钮不触发', async ({ page }) => {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  const restore = page.getByRole('button', { name: '还原', exact: true })
  const maximize = page.getByRole('button', { name: '最大化', exact: true })
  await expect(restore).toBeEnabled()
  await page.evaluate(() => { (window as unknown as { nativeCalls: unknown[] }).nativeCalls = [] })
  const title = page.locator('.titlebar-drag-region')
  await title.dblclick()
  await expect(maximize).toBeEnabled()
  await title.dblclick()
  await expect(restore).toBeEnabled()
  const nav = page.getByRole('navigation', { name: '工作站导航' })
  await nav.dblclick({ position: { x: 172, y: 250 } })
  await expect(maximize).toBeEnabled()
  await nav.dblclick({ position: { x: 172, y: 250 } })
  await expect(restore).toBeEnabled()
  await nav.getByRole('menuitem', { name: '数据采集' }).dblclick()
  const methods = await page.evaluate(() => (window as unknown as { nativeCalls: { method: string }[] }).nativeCalls.map(c => c.method))
  expect(methods).toEqual(['restore', 'maximize', 'restore', 'maximize'])
})

test('登录页顶部可拖动，单击和输入不移动，关闭仍隐藏到托盘', async ({ page }) => {
  await page.goto('/#/login')
  const close = page.getByRole('button', { name: '关闭窗口', exact: true })
  await expect(close).toBeEnabled()
  const calls = () => page.evaluate(() => (window as unknown as { nativeCalls: { method: string }[] }).nativeCalls.map(c => c.method))
  const region = page.locator('.login-drag-region')
  await region.click()
  await page.getByLabel('账号', { exact: true }).fill('demo')
  expect(await calls()).toEqual([])
  const box = (await region.boundingBox())!
  await page.mouse.move(box.x + 100, box.y + 16)
  await page.mouse.down()
  await page.mouse.move(box.x + 120, box.y + 16)
  await expect.poll(calls).toEqual(['drag'])
  await page.mouse.up()
  await page.mouse.move(box.x + 140, box.y + 16)
  expect(await calls()).toEqual(['drag'])
  await close.click()
  await expect.poll(calls).toEqual(['drag', 'hide'])
})
