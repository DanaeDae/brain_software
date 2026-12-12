import { expect, test, type Page } from '@playwright/test'

async function login(page: Page) {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/workstation\/patients$/)
}

test('Electron 系统信息返回前持续等待，成功后显示硬件信息和装机时间', async ({ page }, info) => {
  await page.addInitScript(() => {
    Object.assign(window, { eegSystem: { information: async () => {
      await new Promise(resolve => window.addEventListener('test-system-information-ready', resolve, { once: true }))
      return {
        cpu: 'Intel 测试处理器', memory_bytes: 16 * 1024 ** 3, resolution: '1920 × 1080',
        operating_system: 'Windows 11 64 位', computer_name: 'TEST-PC', reason: '',
        networks: [{ name: '以太网', addresses: ['10.0.0.2'], mac: 'AA:BB:CC:DD:EE:FF' }],
        installed_at: '2026-11-30T07:03:10Z',
      }
    } } })
  })
  await page.route('**/api/system/controls/information', route => route.fulfill({ json: {
    cpu: null, memory_bytes: null, resolution: null, operating_system: null,
    computer_name: null, networks: [], reason: '系统信息暂时无法读取，请刷新重试',
  } }))
  await login(page)
  await page.clock.install()
  await page.getByRole('button', { name: '设置', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '系统设置', exact: true })
  await dialog.getByRole('tab', { name: '系统', exact: true }).click()
  const panel = dialog.getByRole('region', { name: '系统信息', exact: true })
  await expect(panel).toHaveAttribute('aria-busy', 'true')
  await page.clock.runFor(6000)
  await expect(panel).toHaveAttribute('aria-busy', 'true')
  const loading = panel.getByRole('status')
  await expect(loading).toHaveText('正在读取系统信息…')
  await expect(loading.locator('svg')).toBeVisible()
  await expect(panel.getByText('—', { exact: true })).toHaveCount(0)
  await loading.scrollIntoViewIfNeeded()
  await page.screenshot({ path: info.outputPath('system-information-loading.png'), animations: 'disabled' })
  await page.evaluate(() => window.dispatchEvent(new Event('test-system-information-ready')))
  await expect(panel).toHaveAttribute('aria-busy', 'false')
  await expect(loading).toHaveCount(0)
  for (const value of ['Intel 测试处理器', '16.00 GB', '1920 × 1080', 'Windows 11 64 位', '2026-11-30 15:03:10']) {
    await expect(panel).toContainText(value)
  }
  const updated = dialog.getByRole('row').filter({ hasText: '更新时间' })
  await expect(updated).toContainText('2026-11-30 15:03:10')
  await updated.scrollIntoViewIfNeeded()
  await panel.getByRole('heading').scrollIntoViewIfNeeded()
  await page.screenshot({ path: info.outputPath('slow-electron-system-information.png'), animations: 'disabled' })
})

for (const partial of [false, true]) {
  test(`安装客户端显示装机时间，系统字段回退仍保留时间：${partial}`, async ({ page }, info) => {
    await page.addInitScript(partial => {
      Object.assign(window, { eegSystem: { information: async () => ({
        cpu: partial ? null : 'Intel 测试处理器', memory_bytes: 16 * 1024 ** 3, resolution: '1920 × 1080',
        operating_system: 'Windows 11 64 位', computer_name: 'TEST-PC', reason: '',
        networks: [{ name: '以太网', addresses: ['10.0.0.2'], mac: 'AA:BB:CC:DD:EE:FF' }],
        installed_at: '2026-11-09T02:30:45Z',
      }) } })
    }, partial)
    await login(page)
    await page.getByRole('button', { name: '设置', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: '系统设置', exact: true })
    await dialog.getByRole('tab', { name: '系统', exact: true }).click()
    const panel = page.getByRole('region', { name: '系统信息', exact: true })
    await expect(panel).toContainText('装机时间')
    await expect(panel).toContainText('2026-11-09 10:30:45')
    const version = dialog.getByRole('region', { name: '版本信息', exact: true })
    await expect(version.getByRole('row').filter({ hasText: '更新时间' })).toContainText('2026-11-09 10:30:45')
    await version.scrollIntoViewIfNeeded()
    await page.screenshot({ path: info.outputPath('version-installation-time.png'), animations: 'disabled' })
    await panel.getByText('装机时间', { exact: true }).scrollIntoViewIfNeeded()
    await page.screenshot({ path: info.outputPath('system-installation-time.png'), animations: 'disabled' })
  })
}

for (const mode of ['browser', 'missing', 'invalid', 'native-failure']) {
  test(`${mode} 缺失系统信息显示横杠，音量和亮度无值时省略百分比`, async ({ page }, info) => {
    if (mode !== 'browser') await page.addInitScript(mode => {
      Object.assign(window, { eegSystem: { information: async () => {
        if (mode === 'native-failure') throw new Error('读取失败')
        return { cpu: 'Native CPU', installed_at: mode === 'invalid' ? '2026-02-30T02:30:45Z' : null }
      } } })
    }, mode)
    // Browser responses cannot provide this machine's client installation time.
    await page.route('**/api/system/controls/information', route => route.fulfill({ json: {
      cpu: null, memory_bytes: null, resolution: null, operating_system: null,
      computer_name: null, networks: [], reason: '系统信息读取仅支持 Windows', installed_at: '2026-11-09T02:30:45Z',
    } }))
    const unsupportedMessage = '此功能仅支持 Windows 用户会话'
    await page.route('**/api/system/controls', route => route.fulfill({ json: {
      platform: 'darwin', volume: { supported: false, muted: false, value: null, reason: unsupportedMessage },
      displays: [], brightness_reason: unsupportedMessage,
    } }))
    await login(page)
    await page.getByRole('button', { name: '设置', exact: true }).click()
    await page.getByRole('tab', { name: '系统', exact: true }).click()
    const panel = page.getByRole('region', { name: '系统信息', exact: true })
    await expect(panel).toHaveAttribute('aria-busy', 'false')
    await expect(panel.getByRole('row').filter({ hasText: '装机时间' })).toHaveText('装机时间—')
    await expect(panel.getByRole('alert')).toHaveCount(0)
    const failure = page.getByRole('alert').filter({ hasText: '系统信息获取失败，请重新打开设置后重试。' })
    await expect(failure).toHaveCount(mode === 'native-failure' ? 1 : 0)
    const version = page.getByRole('region', { name: '版本信息', exact: true })
    await expect(version.getByRole('row').filter({ hasText: '更新时间' })).toHaveText('更新时间—')
    const controls = page.getByRole('region', { name: '系统控制', exact: true })
    await expect(controls).toHaveAttribute('aria-busy', 'false')
    await expect(controls.getByRole('slider')).toHaveCount(2)
    for (const slider of await controls.getByRole('slider').all()) {
      await expect(slider).toHaveAttribute('aria-disabled', 'true')
    }
    await expect(controls.locator('.settings-control-caption')).toHaveText(['系统音量', '屏幕亮度'])
    await expect(controls.getByText(unsupportedMessage, { exact: true })).toHaveCount(0)
    if (mode === 'browser') {
      await expect(panel.getByText('—', { exact: true })).toHaveCount(5)
      await version.scrollIntoViewIfNeeded()
      await page.screenshot({ path: info.outputPath('system-environment-placeholder.png'), animations: 'disabled' })
      await page.setViewportSize({ width: 360, height: 780 })
      await version.scrollIntoViewIfNeeded()
      expect(await panel.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true)
      expect(await version.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true)
      await page.screenshot({ path: info.outputPath('system-environment-placeholder-narrow.png'), animations: 'disabled' })
    }
  })
}

test('顶部菜单和设置账号页仅保留退出登录', async ({ page }, info) => {
  await login(page)
  const account = page.getByRole('button', { name: '账号菜单', exact: true })
  await account.click()
  const menu = page.getByRole('menu').filter({ hasText: '退出登录' })
  await expect(menu.getByRole('menuitem', { name: '退出登录', exact: true })).toBeVisible()
  await expect(menu.getByRole('menuitem', { name: '切换账号', exact: true })).toHaveCount(0)
  await expect(menu.getByRole('menuitem')).toHaveText(['退出登录'])
  await page.screenshot({ path: info.outputPath('account-menu-logout-only.png'), animations: 'disabled' })
  await account.press('Escape')
  await page.getByRole('button', { name: '设置', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '系统设置', exact: true })
  await dialog.getByRole('tab', { name: '账号', exact: true }).click()
  const panel = dialog.getByRole('tabpanel', { name: '账号', exact: true })
  const title = panel.getByRole('heading', { name: '账号', exact: true })
  await expect(title).toBeVisible()
  const titleLeft = await title.evaluate(el => {
    const text = document.createRange()
    text.selectNodeContents(el)
    return text.getBoundingClientRect().left
  })
  expect(titleLeft).toBeCloseTo((await panel.locator('.settings-account-card').boundingBox())!.x, 0)
  await expect(panel.getByRole('heading', { name: '账号信息', exact: true })).toHaveCount(0)
  await expect(panel.locator('.settings-account-name')).toHaveText('demo')
  await expect(dialog.getByRole('button', { name: '切换账号', exact: true })).toHaveCount(0)
  await expect(panel.getByRole('button', { name: '退出', exact: true })).toBeEnabled()
  await page.screenshot({ path: info.outputPath('settings-account-logout-only.png'), animations: 'disabled' })
  await panel.getByRole('button', { name: '退出', exact: true }).click()
  await expect(page).toHaveURL(/login$/)
})
