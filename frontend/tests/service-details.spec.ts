import { simulateBackendExit } from './fixtures/backendExit'
import { expect, test } from '@playwright/test'

const databasePath = 'D:\\检查数据\\工作站数据库\\app.sqlite3'

test('登录与工作站通过顶部消息提示本地服务异常', async ({ page }, info) => {
  const exit = await simulateBackendExit(page)
  await page.route('**/api/health', route => route.fulfill({
    json: { status: 'ok', database_path: databasePath },
  }))
  const serviceIcon = page.getByRole('img', { name: /本地服务/ })
  const notice = page.locator('.el-message--error').getByText('本地服务异常，请重新打开工作站', { exact: true })

  await page.goto('/#/login')
  await expect(page.getByRole('button', { name: '登录工作站' })).toBeEnabled()
  await expect(serviceIcon).toHaveCount(0)
  await exit()
  await expect(notice).toBeVisible()
  await expect(serviceIcon).toHaveCount(0)
  await expect(page.getByText(databasePath, { exact: true })).toHaveCount(0)
  await page.screenshot({ path: info.outputPath('login-service-exit-message.png'), animations: 'disabled' })
  await page.reload()
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
  await expect(notice).toHaveCount(0)
  await expect(serviceIcon).toHaveCount(0)
  await exit()
  await expect(notice).toBeVisible()
  await expect(serviceIcon).toHaveCount(0)
  await expect(page.getByText(databasePath, { exact: true })).toHaveCount(0)
  await page.screenshot({ path: info.outputPath('workstation-service-exit-message.png'), animations: 'disabled' })
})

test('管理员从后管查看服务详情，断连保留信息并在重新打开后更新', async ({ page }, info) => {
  const exit = await simulateBackendExit(page)
  let path = databasePath
  await page.route('**/api/auth/me', route => route.fulfill({ json: {
    id: 1, username: 'admin', role: 'admin', must_change_password: false, advanced_access: true,
  } }))
  await page.route('**/api/health', route => route.fulfill({
    json: { status: 'ok', database_path: path, backend_url: 'http://127.0.0.1:8001' },
  }))
  await page.route('**/api/admin/local-service/file-addresses', route => route.fulfill({
    json: {
      database: path,
      records: path.replace('app.sqlite3', 'records'),
      audit: 'C:\\Users\\EEG\\AppData\\Local\\Aible\\DigitalEEG\\audit\\data-id\\audit.sqlite3',
    },
  }))
  await page.route('**/api/admin/users', route => route.fulfill({ json: [] }))
  await page.route('**/api/admin/messages?*', route => route.fulfill({ json: { items: [], total: 0, unread: 0 } }))
  await page.route('**/api/settings/acquisition-box', route => route.fulfill({ json: { paired_device_id: null } }))
  await page.route('**/api/system/controls/disk', route => route.fulfill({
    json: { available_bytes: 800, used_bytes: 200, total_bytes: 1000 },
  }))
  await page.goto('/#/admin')
  await page.getByRole('menuitem', { name: '本地服务管理' }).click()
  await page.mouse.move(0, 0)
  await expect(page).toHaveURL(/#\/admin\/local-service$/)
  await expect(page.getByRole('heading', { name: '本地服务管理' })).toBeVisible()
  await expect(page.getByRole('banner', { name: '顶部操作栏' }).getByRole('img', { name: /本地服务/ })).toHaveCount(0)
  const details = page.getByRole('region', { name: '本地服务详情' })
  for (const value of ['已连接', '前端服务地址', '后端服务地址', '数据库路径', '检查耗时', 'http://127.0.0.1:5174', 'http://127.0.0.1:8001', path]) {
    await expect(details).toContainText(value)
  }
  await expect(details.getByRole('status')).toHaveClass(/el-tag--success/)
  await expect(details.getByRole('button', { name: '重新连接' })).toHaveCount(0)
  const addresses = page.getByRole('region', { name: '文件地址' })
  await expect(addresses.getByRole('columnheader', { name: '文件或目录' })).toBeVisible()
  await expect(addresses.getByRole('columnheader', { name: '存储路径' })).toBeVisible()
  await expect(addresses.getByRole('row', { name: /原始脑电记录/ }))
    .toContainText('D:\\检查数据\\工作站数据库\\records')
  await expect(addresses.getByRole('row', { name: /安全审计库/ }))
    .toContainText('C:\\Users\\EEG\\AppData\\Local\\Aible\\DigitalEEG\\audit\\data-id\\audit.sqlite3')
  await page.screenshot({ path: info.outputPath('local-service-management.png'), animations: 'disabled' })
  await exit()
  await expect(details.getByRole('status')).toHaveText('连接已断开')
  await expect(details).toContainText('最近成功')
  await expect(details).toContainText(databasePath)
  await expect(addresses).toContainText(databasePath)
  await expect(details.getByRole('alert')).toHaveCount(0)
  await expect(page.locator('.el-message--error')).toContainText('本地服务异常，请重新打开工作站')
  path = 'E:\\新数据库\\' + '数据库长目录\\'.repeat(12) + 'app.sqlite3'
  await expect(page.getByRole('button', { name: '重新连接' })).toHaveCount(0)
  await page.reload()
  await expect(details).toContainText(path)
  await expect(details).not.toContainText('最近成功')
  await page.setViewportSize({ width: 390, height: 800 })
  await expect(page.getByRole('navigation', { name: '管理后台导航' })).toHaveCSS('width', '112px')
  await expect(details.getByText(path, { exact: true })).toBeVisible()
  expect(await details.evaluate(el => el.scrollWidth)).toBeLessThanOrEqual((await details.boundingBox())!.width + 1)
  const longAddress = addresses.getByText(path, { exact: true })
  await longAddress.scrollIntoViewIfNeeded()
  await expect(longAddress).toBeVisible()
  expect(await longAddress.evaluate(el => el.scrollWidth)).toBeLessThanOrEqual((await longAddress.boundingBox())!.width + 1)
  await page.screenshot({ path: info.outputPath('local-service-management-narrow.png'), animations: 'disabled' })
})

test('登录后管前和医师账号均无法访问服务管理页面', async ({ page }) => {
  await page.goto('/#/admin/local-service')
  await expect(page).toHaveURL(/#\/login$/)
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
  await page.goto('/#/admin/local-service')
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
  await expect(page.getByRole('heading', { name: '本地服务管理' })).toHaveCount(0)
})

test('管理员在文件地址查看真实后端的数据目录', async ({ page }, info) => {
  await page.setViewportSize({ width: 1280, height: 920 })
  const login = await page.request.post('/api/auth/login', {
    headers: { 'X-EEG-Client': 'desktop' },
    data: { username: 'admin', password: 'Admin123456' },
  })
  expect(login.ok()).toBe(true)
  const debugMode = await page.request.put('/api/auth/debug-mode', {
    headers: { 'X-EEG-Client': 'desktop' },
    data: { enabled: true },
  })
  expect(debugMode.ok()).toBe(true)
  const health = await page.request.get('/api/health')
  const { database_path: database } = await health.json()
  const records = database.replace(/app\.sqlite3$/, 'records')
  await page.goto('/#/admin/local-service')
  const addresses = page.getByRole('region', { name: '文件地址' })
  await expect(addresses.getByRole('row', { name: /业务数据库/ })).toContainText(database)
  await expect(addresses.getByRole('row', { name: /原始脑电记录/ })).toContainText(records)
  await expect(addresses.getByRole('row', { name: /密钥目录/ })).toBeVisible()
  await page.screenshot({ path: info.outputPath('local-service-file-addresses.png'), animations: 'disabled' })
})
