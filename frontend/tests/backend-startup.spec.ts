import { simulateBackendExit } from './fixtures/backendExit'
import { expect, test } from '@playwright/test'

test('启动失败时登录页提示异常，保留业务目标地址', async ({ page }) => {
  await page.route('**/api/health', route => route.fulfill({ status: 503, json: { status: 'unavailable' } }))
  await page.goto('/#/workstation/data-management')
  await expect(page).toHaveURL(/#\/login\?reason=service/)
  const url = new URL(page.url())
  expect(new URLSearchParams(url.hash.split('?')[1]).get('returnTo')).toBe('/workstation/data-management')
  await expect(page.locator('.el-message--error')).toBeVisible()
  await expect(page.getByRole('button', { name: '重新连接', exact: true })).toHaveCount(0)
})

test('直接打开业务页先确认就绪，进程退出后顶部提示，重新打开页面时恢复', async ({ page }, info) => {
  const exit = await simulateBackendExit(page)
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
  let healthy = true
  const requests: string[] = []
  page.on('request', request => {
    if (/\/api\/(health|auth\/me)$/.test(request.url())) requests.push(new URL(request.url()).pathname)
  })
  await page.route('**/api/health', route => route.fulfill({ status: healthy ? 200 : 503,
    json: { status: healthy ? 'ok' : 'unavailable', instance_id: 'test' } }))
  await page.goto('/#/workstation/data-management')
  requests.length = 0
  await page.reload()
  await expect(page.getByRole('button', { name: '账号菜单' })).toBeVisible()
  expect(requests[0]).toBe('/api/health')
  healthy = false
  await exit()
  const banner = page.getByRole('status', { name: '应用服务连接状态' })
  await expect(banner).toContainText('本地服务异常，请重新打开工作站')
  await expect(page).toHaveURL(/#\/workstation\/data-management$/)
  await page.setViewportSize({ width: 360, height: 720 })
  await expect(banner).toBeInViewport()
  await expect(page.getByRole('button', { name: '重新连接' })).toHaveCount(0)
  await expect(banner).toHaveCSS('font-size', '14px')
  await page.screenshot({ animations: 'disabled', path: info.outputPath('offline-message-narrow.png') })
  let writes = 0
  page.on('request', request => { if (request.method() === 'POST' && request.url().endsWith('/api/patients')) writes++ })
  const blocked = await page.evaluate(async () => {
    const clientPath = '/src/api/client.ts'
    const { request } = await import(/* @vite-ignore */ clientPath)
    try { await request('/patients', { method: 'POST', body: '{}' }); return false }
    catch (error) { return (error as Error).message.includes('本地服务未连接') }
  })
  expect(blocked).toBe(true)
  await expect(page.getByRole('alert').filter({ hasText: '本地服务未连接，当前操作无法完成' })).toHaveClass(/el-message--error/)
  expect(writes).toBe(0)
  healthy = true
  await page.reload()
  await expect(banner).toHaveCount(0)
  await expect(page).toHaveURL(/#\/workstation\/data-management$/)
  expect(writes).toBe(0)
})

test('服务退出后查询显示一次操作提示且不显示重试按钮', async ({ page }) => {
  const exit = await simulateBackendExit(page)
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  const patients = page.getByRole('region', { name: '患者列表', exact: true })
  await expect(patients).toBeVisible()
  let sent = 0
  page.on('request', request => { if (new URL(request.url()).pathname === '/api/patients') sent++ })
  await exit()
  await patients.getByRole('searchbox').fill('测试')
  await expect(page.locator('.el-message--error').filter({ hasText: '本地服务未连接，当前操作无法完成' })).toHaveCount(1)
  await expect(page.getByRole('status', { name: '应用服务连接状态' })).toBeVisible()
  await expect(patients.getByRole('alert')).toHaveCount(0)
  await expect(patients.getByRole('button', { name: '重试', exact: true })).toHaveCount(0)
  expect(sent).toBe(0)
})

test('启动时服务不可用不提前验证会话，重新打开原业务地址后恢复', async ({ page }) => {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
  await page.goto('/#/workstation/data-management')
  await expect(page.getByRole('button', { name: '账号菜单' })).toBeVisible()
  let healthy = false
  let sessions = 0
  await page.route('**/api/health', route => route.fulfill({ status: healthy ? 200 : 503, json: { status: healthy ? 'ok' : 'unavailable', instance_id: 'test' } }))
  page.on('request', request => { if (request.url().endsWith('/api/auth/me')) sessions++ })
  await page.reload()
  await expect(page).toHaveURL(/#\/login\?reason=service/)
  expect(sessions).toBe(0)
  healthy = true
  await page.goto('/?reopened=1#/workstation/data-management')
  await expect(page).toHaveURL(/#\/workstation\/data-management$/)
  expect(sessions).toBeGreaterThan(0)
})

for (const failure of ['会话过期', '会话校验失败']) {
  test(`断连后${failure}，重新打开后返回登录页`, async ({ page, context }) => {
  const exit = await simulateBackendExit(page)
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
  let healthy = false
  await page.route('**/api/health', route => route.fulfill({ status: healthy ? 200 : 503, json: { status: healthy ? 'ok' : 'unavailable', instance_id: 'test' } }))
  await exit()
  const banner = page.getByRole('status', { name: '应用服务连接状态' })
  await expect(banner).toBeVisible()
  if (failure === '会话过期') await context.clearCookies()
  else await page.route('**/api/auth/me', route => route.fulfill({ status: 503, json: { detail: 'unavailable' } }))
  healthy = true
  await page.reload()
  await expect(page).toHaveURL(/#\/login(?:\?|$)/)
  if (failure === '会话校验失败') await expect(page.locator('.el-message--warning').filter({ hasText: '暂时无法验证登录状态' })).toBeVisible()
  })
}

for (const width of [1120, 360]) {
  test(`${width}px 登录页隐藏本地服务图标，关闭按钮可达`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 720 })
    await page.goto('/#/login')
    await expect(page.getByRole('button', { name: '登录工作站', exact: true })).toBeEnabled()
    await expect(page.getByRole('img', { name: /本地服务/ })).toHaveCount(0)
    const close = page.getByRole('button', { name: '关闭窗口', exact: true })
    await expect(close).toBeInViewport({ ratio: 1 })
    await expect(close.locator('.app-icon')).toHaveCSS('width', '20px')
    await page.screenshot({ animations: 'disabled', path: info.outputPath(`login-toolbar-${width}.png`) })
  })
}

test('服务未连接禁止按钮和回车登录，重新打开后恢复', async ({ page }) => {
  let ready = false
  let logins = 0
  const checks: string[] = []
  await page.route('**/api/health', route => route.fulfill({ status: ready ? 200 : 503,
    contentType: 'application/json', body: JSON.stringify({ status: ready ? 'ok' : 'unavailable', instance_id: 'test' }) }))
  page.on('request', request => {
    if (request.url().endsWith('/api/auth/login')) logins++
    if (/\/api\/(health|heartbeat)$/.test(request.url())) checks.push(new URL(request.url()).pathname)
  })
  await page.goto('/#/login')
  await expect(page.getByRole('button', { name: '登录工作站' })).toBeDisabled()
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByLabel('密码', { exact: true }).press('Enter')
  expect(logins).toBe(0)
  await expect(page.getByRole('button', { name: '重新连接' })).toHaveCount(0)
  ready = true
  await page.reload()
  await expect(page.getByRole('button', { name: '登录工作站' })).toBeEnabled()
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
  expect(logins).toBe(1)
  expect(checks).toEqual(['/api/health', '/api/health'])
})

test('后端退出后禁用登录，窄视口显示顶部异常提示', async ({ page }) => {
  const exit = await simulateBackendExit(page)
  let ready = true
  await page.route('**/api/health', route => route.fulfill({ status: ready ? 200 : 503,
    contentType: 'application/json', body: JSON.stringify({ status: ready ? 'ok' : 'unavailable', instance_id: 'test' }) }))
  await page.setViewportSize({ width: 360, height: 720 })
  await page.goto('/#/login')
  await expect(page.getByRole('button', { name: '登录工作站' })).toBeEnabled()
  ready = false
  await exit()
  await expect(page.getByRole('button', { name: '登录工作站' })).toBeDisabled()
  await expect(page.getByRole('img', { name: /本地服务/ })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '重新连接' })).toHaveCount(0)
  const notice = page.locator('.el-message--error').getByText('本地服务异常，请重新打开工作站', { exact: true })
  await expect(notice).toBeVisible()
  await expect(notice).toHaveCSS('font-size', '14px')
  await expect(page.getByText('账号由装机人员配置。如需帮助，请联系管理员。', { exact: true })).toHaveCount(0)
})
