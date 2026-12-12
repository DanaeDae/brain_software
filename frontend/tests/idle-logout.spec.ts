import { expect, test, type Page } from '@playwright/test'
import { captureTest, desktopHeaders as headers, startFixtureCapture } from './fixtures/acquisitionBox'

const MINUTE = 60_000
async function login(page: Page) {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
}
async function start(page: Page) {
  const now = Date.now()
  await page.clock.install({ time: now })
  await page.clock.pauseAt(now + 1000)
  await login(page)
}
async function advance(page: Page, ms: number) {
  // A sleeping/background window can skip timer ticks. Use actual elapsed time.
  await page.clock.fastForward(ms)
  // Let the async status request and router complete outside the frozen clock.
  await page.evaluate(() => new Promise<void>(resolve => {
    const channel = new MessageChannel()
    channel.port1.onmessage = () => { channel.port1.close(); channel.port2.close(); resolve() }
    channel.port2.postMessage(null)
  }))
}

test('连续空闲满30分钟退出，撤销旧会话并回到首页', async ({ page, context }, info) => {
  await start(page)
  const cookie = (await context.cookies()).find(item => item.name === 'eeg_session')!
  await advance(page, 29 * MINUTE)
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
  await advance(page, MINUTE)
  await expect(page).toHaveURL(/#\/login$/)
  await expect(page.getByRole('heading', { name: '登录工作站' })).toBeVisible()
  await page.screenshot({ path: info.outputPath('idle-logout-home.png'), animations: 'disabled' })
  await context.addCookies([cookie])
  expect((await page.request.get('/api/auth/me')).status()).toBe(401)
})

for (const event of ['pointermove', 'pointerdown', 'keydown', 'wheel', 'scroll', 'touchstart', 'input']) {
  test(`${event}操作重新计算30分钟，后台请求不续期`, async ({ page }) => {
    await start(page)
    await advance(page, 20 * MINUTE)
    await page.evaluate(type => document.dispatchEvent(new Event(type, { bubbles: true })), event)
    await advance(page, 20 * MINUTE)
    await expect(page).toHaveURL(/#\/workstation\/patients$/)
    await advance(page, 10 * MINUTE)
    await expect(page).toHaveURL(/#\/login$/)
  })
}

test('导航和会话校验不把空闲时间清零', async ({ page }) => {
  await start(page)
  await advance(page, 20 * MINUTE)
  await page.evaluate(async () => {
    const modulePath = '/src/app/router.ts'
    const { router } = await import(/* @vite-ignore */ modulePath)
    await router.push('/workstation/data-management')
  })
  await expect(page).toHaveURL(/#\/workstation\/data-management$/)
  await advance(page, 10 * MINUTE)
  await expect(page).toHaveURL(/#\/login$/)
})

{
  test('采集期间超过30分钟仍保持登录，结束后重新计时', async ({ page }) => {
    let active = true
    await page.route('**/api/acquisition/sessions/exit-status', route => route.fulfill({ json: { active } }))
    await start(page)
    await advance(page, 60 * MINUTE)
    await expect(page).toHaveURL(/#\/workstation\/patients$/)
    expect((await page.request.get('/api/auth/me')).ok()).toBe(true)
    active = false
    const status = page.waitForResponse('**/api/acquisition/sessions/exit-status')
    await advance(page, 15_000)
    await status
    await advance(page, 29 * MINUTE)
    await expect(page).toHaveURL(/#\/workstation\/patients$/)
    await advance(page, MINUTE)
    await expect(page).toHaveURL(/#\/login$/)
  })
}

for (const failure of ['network', 'malformed']) {
  test(`采集状态${failure}时暂停自动退出，恢复后重新计算空闲时间`, async ({ page }) => {
    let failed = true
    await page.route('**/api/acquisition/sessions/exit-status', route => failed
      ? failure === 'network' ? route.abort('connectionfailed') : route.fulfill({ json: {} })
      : route.fulfill({ json: { active: false } }))
    await start(page)
    await advance(page, 40 * MINUTE)
    await expect(page).toHaveURL(/#\/workstation\/patients$/)
    failed = false
    const status = page.waitForResponse('**/api/acquisition/sessions/exit-status')
    await advance(page, 15_000)
    await status
    await advance(page, 29 * MINUTE)
    await expect(page).toHaveURL(/#\/workstation\/patients$/)
    await advance(page, MINUTE)
    await expect(page).toHaveURL(/#\/login$/)
  })
}

test('自动退出遇到采集冲突时保留登录态', async ({ page }) => {
  await page.route('**/api/auth/logout', route => route.fulfill({ status: 409, json: { detail: '存在活动采集' } }))
  await start(page)
  const logout = page.waitForResponse('**/api/auth/logout')
  await advance(page, 30 * MINUTE)
  await logout
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
  expect((await page.request.get('/api/auth/me')).ok()).toBe(true)
})

test('查询采集状态期间有新操作时不退出', async ({ page }) => {
  await start(page)
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  let reached = false
  await page.route('**/api/acquisition/sessions/exit-status', async route => {
    reached = true
    await gate
    await route.fulfill({ json: { active: false } })
  })
  await advance(page, 30 * MINUTE)
  await expect.poll(() => reached).toBe(true)
  await page.keyboard.press('Shift')
  release()
  await advance(page, 15_000)
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
})

test('另一个窗口操作也续期，超时后两个窗口都回首页', async ({ page, context }) => {
  await start(page)
  const other = await context.newPage()
  await other.goto('/#/workstation/data-management')
  await expect(other).toHaveURL(/#\/workstation\/data-management$/)
  await advance(page, 20 * MINUTE)
  await other.keyboard.press('Shift')
  await advance(page, 20 * MINUTE)
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
  await advance(page, 10 * MINUTE)
  await expect(page).toHaveURL(/#\/login$/)
  await expect(other).toHaveURL(/#\/login$/)
})

test('自动退出后重新登录获得完整30分钟', async ({ page }) => {
  await start(page)
  await advance(page, 30 * MINUTE)
  await expect(page).toHaveURL(/#\/login$/)
  await login(page)
  await advance(page, 29 * MINUTE)
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
  await advance(page, MINUTE)
  await expect(page).toHaveURL(/#\/login$/)
})

captureTest('后端实际记录时主窗口空闲一小时也不退出', async ({ page, pairAB32 }) => {
  await start(page)
  const patient = await (await page.request.post('/api/patients', { headers,
    data: { name: `空闲保护${Date.now()}`, birth_date: '2000-01-01', sex: 'male', disease_type: '待评估', onset_date: '2020-01-01' } })).json()
  const device = await pairAB32()
  const sessionId = await startFixtureCapture(page, device.id, patient.id)
  await advance(page, 60 * MINUTE)
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
  expect((await (await page.request.get(`/api/acquisition/sessions/${sessionId}`)).json()).state).toBe('recording')
  expect((await page.request.get('/api/auth/me')).ok()).toBe(true)
})
