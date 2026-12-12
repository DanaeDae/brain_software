import { expect, test } from '@playwright/test'

const desktop = { 'X-EEG-Client': 'desktop' }
const entries = ['账号管理', '三方对接管理', '采集盒管理', '本地服务管理', '日志管理', '消息中心']

test('医师在数据采集和数据管理页十连击 Logo 均无法打开暗门', async ({ page }, info) => {
  await page.clock.install()
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()

  const logo = page.getByRole('button', { name: '脑电采集工作站', exact: true })
  const dialog = page.getByRole('dialog', { name: '开启暗门调试模式' })
  await expect(page).toHaveURL(/workstation\/patients$/)
  await logo.click({ clickCount: 10 })
  await expect(dialog).toHaveCount(0)
  await page.getByRole('menuitem', { name: '数据管理', exact: true }).click()
  await expect(page).toHaveURL(/workstation\/data-management$/)
  await logo.click({ clickCount: 10 })
  await expect(dialog).toHaveCount(0)
  await page.mouse.move(0, 0)
  await page.screenshot({ path: info.outputPath('doctor-workstation.png'), animations: 'disabled' })
})

test('首页 Logo 十连击打开调试开关，切换与重新登录按会话生效', async ({ page }, info) => {
  await page.clock.install()
  await page.route('**/api/admin/messages?*', route => route.fulfill({ json: { unread: 0, total: 0, items: [] } }))
  await page.goto('/#/login')

  const logo = page.getByRole('button', { name: '脑电采集工作站', exact: true })
  const dialog = page.getByRole('dialog', { name: '开启暗门调试模式' })
  const mode = dialog.getByRole('switch', { name: '调试暗门', exact: true })
  const toggle = mode.locator('..')
  const items = page.getByRole('navigation', { name: '管理后台导航' }).getByRole('menuitem')
  const openAdmin = page.getByRole('button', { name: '管理后台', exact: true })
  const returnToWorkstation = page.getByRole('button', { name: '返回工作站', exact: true })

  await page.locator('.login-brand img').click({ clickCount: 10 })
  await expect(dialog).toHaveCount(0)
  await page.getByLabel('账号', { exact: true }).fill('admin')
  await page.getByLabel('密码', { exact: true }).fill('Admin123456')
  await page.getByRole('button', { name: '登录工作站' }).click()

  await expect(logo).toBeVisible()
  await logo.click({ clickCount: 5 })
  await page.clock.fastForward(501)
  await logo.click({ clickCount: 5 })
  await expect(dialog).toHaveCount(0)
  await page.getByText('数据采集', { exact: true }).last().click()
  await logo.click({ clickCount: 9 })
  await expect(dialog).toHaveCount(0)
  await logo.click()
  await expect(mode).toHaveAttribute('aria-checked', 'false')
  await expect(dialog.getByRole('listitem')).toContainText([
    'FFT Plot、Band Power、Head Plot、Spectrogram',
    '纵坐标模式',
    '标准带通方案可分别关闭低截止频率与高截止频率',
    '滤波阶数可在 1–4 阶之间调整，默认 4 阶',
    '暂停采集、继续采集，暂停时可框选测量波形',
    '点击实时采集的「采集参数」或回放的「显示参数」标题，可切换逐周期峰峰值测量。',
    '暂停采集后，可在「硬件设置」中逐通道选择 Normal 或 Test 并发送。',
    '三方对接管理、采集盒管理、本地服务管理、日志管理、消息中心',
  ])
  await page.screenshot({ path: info.outputPath('debug-mode-off.png'), animations: 'disabled' })
  await toggle.click()
  await expect(mode).toHaveAttribute('aria-checked', 'true')
  await page.screenshot({ path: info.outputPath('debug-mode-on.png'), animations: 'disabled' })
  const desktopViewport = page.viewportSize()!
  await page.setViewportSize({ width: 360, height: 720 })
  await expect(dialog).toBeInViewport({ ratio: 1 })
  await page.screenshot({ path: info.outputPath('debug-mode-narrow.png'), animations: 'disabled' })
  await page.setViewportSize(desktopViewport)
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()

  await openAdmin.click()
  await expect(items).toHaveText(entries)
  await page.reload()
  await expect(items).toHaveText(entries)
  await returnToWorkstation.click()
  await page.getByRole('menuitem', { name: '数据管理', exact: true }).click()
  await expect(page).toHaveURL(/workstation\/data-management$/)
  await logo.click({ clickCount: 10 })
  await expect(mode).toHaveAttribute('aria-checked', 'true')
  await toggle.click()
  await expect(mode).toHaveAttribute('aria-checked', 'false')
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await openAdmin.click()
  await expect(items).toHaveText(['账号管理'])

  await returnToWorkstation.click()
  await logo.click({ clickCount: 10 })
  await toggle.click()
  await expect(mode).toHaveAttribute('aria-checked', 'true')
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  expect((await page.request.post('/api/auth/logout', { headers: desktop })).ok()).toBe(true)
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('admin')
  await page.getByLabel('密码', { exact: true }).fill('Admin123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await openAdmin.click()
  await expect(items).toHaveText(['账号管理'])
})
