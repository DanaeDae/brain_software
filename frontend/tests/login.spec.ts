import { expect, test, type Page } from '@playwright/test'

for (const width of [1120, 360]) {
  test(`${width}px 登录页显示品牌与独立背景，表单和窗口控件可达`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 720 })
    await page.goto('/#/login')
    const brand = page.locator('.login-brand')
    await expect(brand).toBeInViewport({ ratio: 1 })
    await expect(brand).toHaveText('数字化脑电图机控制软件')
    await expect(brand.locator('img')).toHaveJSProperty('naturalWidth', 173)
    const heading = page.getByRole('heading', { name: '欢迎登录工作站', exact: true, level: 1 })
    await expect(heading).toHaveText('欢迎登录工作站')
    await expect(heading).toHaveCSS('font-size', '32px')
    await expect(heading).toHaveCSS('line-height', '45px')
    await expect(heading).toHaveCSS('letter-spacing', '0.3px')
    await expect(page.locator('.intro-panel')).toHaveCSS('background-image', /linear-gradient.+login-background\.png/)
    expect(await page.locator('.login-panel').evaluate(panel => getComputedStyle(panel, '::before').content)).toBe('none')
    await expect(page.locator('.environment-tag')).toHaveCount(0)
    const close = page.getByRole('button', { name: '关闭窗口' })
    const box = (await close.boundingBox())!
    const inset = width > 640 ? 13 : 12
    expect(box.y).toBe(inset)
    expect(width - box.x - box.width).toBe(inset)
    await expect(page.locator('.login-panel')).toHaveCSS('padding-right', '24px')
    const usernameBox = (await page.getByLabel('账号', { exact: true }).locator('..').boundingBox())!
    const passwordBox = (await page.getByLabel('密码', { exact: true }).locator('..').boundingBox())!
    expect(passwordBox.y - (usernameBox.y + usernameBox.height)).toBeCloseTo(16)
    await expect(page.getByText('记住账号', { exact: true })).toHaveCSS('font-size', '18px')
    const submit = page.getByRole('button', { name: '登录工作站', exact: true })
    await expect(submit).toBeInViewport()
    await expect(submit).toHaveText('登录')
    await expect(submit.locator(':scope > span')).toHaveCSS('font-size', '18px')
    await expect(submit.locator(':scope > span')).toHaveCSS('line-height', '24px')
    if (width === 1120) {
      await expect(page.locator('.mastergo-login-layout')).toHaveCSS('border-radius', '20px')
      expect(await brand.locator('img').boundingBox()).toEqual({ x: 32, y: 32, width: 44, height: 28 })
      expect(await heading.boundingBox()).toEqual({ x: 320, y: 198.5, width: 480, height: 45 })
      expect(usernameBox).toEqual({ x: 320, y: 267.5, width: 480, height: 56 })
      expect(passwordBox).toEqual({ x: 320, y: 339.5, width: 480, height: 56 })
      expect(await submit.boundingBox()).toEqual({ x: 320, y: 463.5, width: 480, height: 54 })
      const password = page.getByLabel('密码', { exact: true })
      await password.fill('Example1')
      await expect(password).toHaveCSS('font-family', /EEG Password Mask/)
      const maskGlyph = await password.evaluate(async input => {
        const { fontSize, fontFamily } = getComputedStyle(input)
        const font = `${fontSize} ${fontFamily}`
        await document.fonts.load(font, '•')
        const context = document.createElement('canvas').getContext('2d')!
        context.font = font
        const glyph = context.measureText('•')
        return {
          diameter: glyph.actualBoundingBoxAscent + glyph.actualBoundingBoxDescent,
          advance: glyph.width,
        }
      })
      expect(maskGlyph.diameter).toBeCloseTo(8.5, 0)
      expect(maskGlyph.advance).toBeCloseTo(11.75, 0)
      const show = page.getByRole('button', { name: '显示密码', exact: true })
      const icon = show.locator('svg')
      await expect(icon).toHaveCSS('width', '24px')
      await expect(icon).toHaveCSS('height', '24px')
      await expect(icon).toHaveCSS('color', 'rgb(51, 51, 51)')
      const hiddenIcon = await icon.innerHTML()
      await show.click()
      await expect(password).toHaveAttribute('type', 'text')
      await expect(password).toHaveValue('Example1')
      const hide = page.getByRole('button', { name: '隐藏密码', exact: true })
      expect(await hide.locator('svg').innerHTML()).not.toBe(hiddenIcon)
      await hide.click()
      await expect(password).toHaveAttribute('type', 'password')
      await expect(password).toHaveValue('Example1')
      await heading.click()
      await page.mouse.move(0, 0)
      await page.evaluate(() => document.fonts.ready)
      await page.screenshot({ animations: 'disabled', path: testInfo.outputPath('login-password-masked.png') })
      await password.clear()
    }
    await expect(close).toBeInViewport()
    await page.screenshot({ animations: 'disabled', path: testInfo.outputPath('compact-login.png') })
  })
}

test('登录输入框聚焦后内部保持透明，外层保持统一白底', async ({ page }, testInfo) => {
  await page.goto('/#/login')
  for (const name of ['账号', '密码']) {
    const input = page.getByLabel(name, { exact: true })
    await input.click()
    await expect(input).toBeFocused()
    await page.screenshot({ path: testInfo.outputPath(`login-focus-${name}.png`), animations: 'disabled' })
    await expect(input).toHaveCSS('background-color', 'rgba(0, 0, 0, 0)')
    await expect(input.locator('..')).toHaveCSS('background-color', 'rgb(255, 255, 255)')
  }
})

async function signIn(page: Page, remember = false) {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  if (remember) {
    await page.getByText('记住账号', { exact: true }).click()
    await expect(page.getByRole('checkbox', { name: '记住账号' })).toBeChecked()
  }
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
}

async function signOut(page: Page) {
  await page.getByRole('button', { name: '账号菜单' }).click()
  await page.getByRole('menuitem', { name: '退出登录', exact: true }).click()
  await expect(page).toHaveURL(/#\/login$/)
}

for (const action of ['退出登录']) {
  test(`导航账号菜单支持${action}`, async ({ page }) => {
    await signIn(page)
    await page.getByRole('button', { name: '账号菜单' }).click()
    await page.getByRole('menuitem', { name: action, exact: true }).click()
    await expect(page).toHaveURL(/#\/login$/)
    await page.goto('/#/workstation')
    await expect(page).toHaveURL(/#\/login$/)
  })
}

test('未登录直接访问工作站时回到登录页', async ({ page }, testInfo) => {
  await page.goto('/#/workstation')
  await expect(page.getByRole('heading', { name: '登录工作站' })).toBeVisible()
  await expect(page).toHaveURL(/#\/login$/)
  await expect(page.getByRole('button', { name: '登录工作站' }).locator(':scope > span')).toHaveCSS('font-size', '18px')
  await page.screenshot({ animations: 'disabled', path: testInfo.outputPath('login-components.png') })
})

for (const credentials of [
  { field: '密码', username: 'demo', password: 'Wrong123', correction: 'Demo123456' },
  { field: '账号', username: 'unknown', password: 'Demo123456', correction: 'demo' },
]) {
  test(`${credentials.field}错误时显示顶部消息，修改后可重新登录`, async ({ page }) => {
    await page.goto('/')
    await page.getByLabel('账号', { exact: true }).fill(credentials.username)
    await page.getByLabel('密码', { exact: true }).fill(credentials.password)
    await page.getByRole('button', { name: '登录工作站' }).click()
    await expect(page.locator('.el-message--error')).toHaveText('账号名或登录密码不正确')
    await expect(page.getByRole('alertdialog')).toHaveCount(0)
    await expect(page).toHaveURL(/#\/login$/)
    await page.getByLabel(credentials.field, { exact: true }).fill(credentials.correction)
    await expect(page.locator('.el-message--error')).toBeHidden()
    await page.getByRole('button', { name: '登录工作站' }).click()
    await expect(page).toHaveURL(/#\/workstation\/patients$/)
  })
}

test('真实登录、刷新与退出形成闭环，旧会话不能复用', async ({ page }) => {
  await signIn(page)
  await expect(page.getByRole('region', { name: '患者列表', exact: true })).toBeVisible()
  await page.reload()
  await expect(page.getByRole('region', { name: '患者列表', exact: true })).toBeVisible()
  await signOut(page)
  await page.goto('/#/workstation')
  await expect(page).toHaveURL(/#\/login$/)
})

test('记住的只有账号，取消记忆后清除', async ({ page, context }) => {
  await signIn(page, true)
  const storage = await page.evaluate(() => ({
    local: { ...localStorage }, session: { ...sessionStorage },
  }))
  expect(storage.local).toEqual({ 'eeg.rememberedUsername': 'demo' })
  expect(storage.session).toEqual({})
  const cookie = (await context.cookies()).find((item) => item.name === 'eeg_session')
  expect(cookie?.httpOnly).toBe(true)
  await signOut(page)
  await expect(page.getByLabel('账号', { exact: true })).toHaveValue('demo')
  await expect(page.getByLabel('密码', { exact: true })).toHaveValue('')
  await page.reload()
  await expect(page.getByLabel('账号', { exact: true })).toHaveValue('demo')
  await page.getByText('记住账号', { exact: true }).click()
  await expect(page.getByRole('checkbox', { name: '记住账号' })).not.toBeChecked()
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
  await signOut(page)
  await expect(page.getByLabel('账号', { exact: true })).toHaveValue('')
})

for (const { username, password, message } of [
  { username: '', password: '', message: '请输入账号' },
  { username: '患者', password: 'Demo123456', message: '账号仅支持英文字母、数字、下划线和短横线' },
  { username: 'demo', password: 'Demo123!', message: '密码仅支持英文字母、数字、下划线和短横线' },
]) {
  test(`表单校验使用顶部消息：${message}`, async ({ page }) => {
    await page.goto('/#/login')
    await page.getByLabel('账号', { exact: true }).fill(username)
    await page.getByLabel('密码', { exact: true }).fill(password)
    await page.getByRole('button', { name: '登录工作站' }).click()
    await expect(page.locator('.el-message--error')).toHaveText(message)
    await expect(page.locator('.el-form-item__error')).toHaveCount(0)
    await expect(page).toHaveURL(/#\/login$/)
  })
}

for (const username of ['Doctor_1', 'Doctor-1']) {
  test(`登录表单允许账号 ${username}`, async ({ page }) => {
    let sent = false
    await page.route('**/api/auth/login', async route => {
      sent = route.request().postDataJSON().username === username
      await route.fulfill({ status: 401, json: { detail: '账号或密码错误' } })
    })
    await page.goto('/#/login')
    await page.getByLabel('账号', { exact: true }).fill(username)
    await page.getByLabel('密码', { exact: true }).fill('Doctor123')
    await page.getByRole('button', { name: '登录工作站' }).click()
    await expect(page.locator('.el-message--error')).toHaveText('账号名或登录密码不正确')
    expect(sent).toBe(true)
  })
}

test('后端连接失败给出连接提示，恢复后可以重新登录', async ({ page }) => {
  await page.goto('/')
  await page.route('**/api/auth/login', (route) => route.abort('connectionfailed'))
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page.locator('.el-message--warning')).toContainText('服务请求失败，操作结果未确认')
  await expect(page.getByRole('alertdialog')).toHaveCount(0)
  await page.unroute('**/api/auth/login')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
})

test('登录请求等待 10 秒后显示红色超时提示并允许重试', async ({ page }, info) => {
  await page.route('**/api/auth/login', () => { /* Leave the request pending until the client times out. */ })
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  const submit = page.getByRole('button', { name: '登录工作站' })
  const started = page.waitForRequest('**/api/auth/login').then(() => performance.now())
  await submit.click()

  const notice = page.getByRole('alert').filter({ hasText: '服务请求超时' })
  await expect(notice).toHaveClass(/\bel-message--error\b/, { timeout: 13_000 })
  expect(performance.now() - await started).toBeGreaterThanOrEqual(9_500)
  await expect(page.locator('.el-message--warning')).toHaveCount(0)
  await page.screenshot({ path: info.outputPath('service-request-timeout.png'), animations: 'disabled' })

  await page.unroute('**/api/auth/login')
  await submit.click()
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
})

for (const { status, code, detail, message } of [
  { status: 429, detail: '尝试次数过多，请在 5 分钟后重试', message: '尝试次数过多，请在 5 分钟后重试' },
  { status: 503, code: 'unknown', detail: 'unavailable', message: '本地服务暂不可用，请检查服务状态后重试。' },
  { status: 503, code: 'database_busy', detail: 'private SELECT', message: '数据库正忙，请稍后重试。' },
  { status: 507, code: 'database_storage_full', detail: 'private path', message: '存储空间不足，请联系管理员。' },
]) {
  test(`登录接口返回 ${status}${code ? ` ${code}` : ''} 时显示顶部消息`, async ({ page }) => {
    await page.route('**/api/auth/login', route => route.fulfill({ status, json: { detail, code } }))
    await page.goto('/#/login')
    await page.getByLabel('账号', { exact: true }).fill('demo')
    await page.getByLabel('密码', { exact: true }).fill('Demo123456')
    await page.getByRole('button', { name: '登录工作站' }).click()
    await expect(page.locator('.el-message--error')).toHaveText(message)
    await expect(page.getByRole('button', { name: '重新连接', exact: true })).toHaveCount(0)
    await expect(page.getByRole('alertdialog')).toHaveCount(0)
    await expect(page.getByRole('button', { name: '登录工作站' })).toBeEnabled()
  })
}

test('浏览器存储不可用时仍可以登录和退出', async ({ page }) => {
  await page.addInitScript(() => {
    Storage.prototype.getItem = () => { throw new Error('Storage unavailable') }
    Storage.prototype.setItem = () => { throw new Error('Storage unavailable') }
    Storage.prototype.removeItem = () => { throw new Error('Storage unavailable') }
  })
  await signIn(page, true)
  await signOut(page)
})

for (const sessionFails of [false, true]) {
  test(`正确登录后会话校验${sessionFails ? '失败' : '等待'}不误报密码为空`, async ({ page }, info) => {
    await page.goto('/#/login')
    await expect(page.getByLabel('密码', { exact: true })).toBeVisible()
    let checking = false
    let release!: () => void
    const gate = new Promise<void>(resolve => { release = resolve })
    await page.route('**/api/auth/me', async route => {
      checking = true
      await gate
      if (sessionFails) await route.abort('connectionfailed')
      else await route.continue()
    })
    try {
      await page.getByLabel('账号', { exact: true }).fill('demo')
      await page.getByLabel('密码', { exact: true }).fill('Demo123456')
      await page.getByRole('button', { name: '登录工作站' }).click()
      await expect.poll(() => checking).toBe(true)
      const button = page.getByRole('button', { name: '正在登录…' })
      await expect(button).toBeDisabled()
      const label = button.getByText('登录', { exact: true })
      const spinner = button.locator('.el-icon.is-loading')
      await expect(spinner).toHaveCSS('animation-name', 'rotating')
      const labelBox = (await label.boundingBox())!
      const spinnerBox = (await spinner.boundingBox())!
      expect(spinnerBox.x).toBeGreaterThanOrEqual(labelBox.x + labelBox.width)
      await expect(page.locator('.el-message').filter({ hasText: '正在登录…' })).toHaveCount(0)
      if (!sessionFails) await button.screenshot({ path: info.outputPath('login-button-loading.png'), animations: 'disabled' })
      await expect(page.locator('.el-message').filter({ hasText: '请输入密码' })).toHaveCount(0)
    } finally { release() }
    if (sessionFails) {
      await expect(page.locator('.el-message--warning').filter({ hasText: '暂时无法验证登录状态' })).toBeVisible()
      await expect(page.locator('.el-message').filter({ hasText: '请输入密码' })).toHaveCount(0)
    } else {
      await expect(page).toHaveURL(/#\/workstation\/patients$/)
    }
    await expect(page.locator('.login-button .is-loading')).toHaveCount(0)
  })
}

test('未输入密码仍提示必填，补全后可登录', async ({ page }) => {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page.locator('.el-message--error')).toHaveText('请输入密码')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
})

test('浏览器自动填充的账号和密码使用统一输入框底色', async ({ page, context }, info) => {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  const cdp = await context.newCDPSession(page)
  await cdp.send('DOM.enable')
  await cdp.send('CSS.enable')
  const { root } = await cdp.send('DOM.getDocument')
  for (const id of ['username', 'password']) {
    const { nodeId } = await cdp.send('DOM.querySelector', { nodeId: root.nodeId, selector: `#${id}` })
    await cdp.send('CSS.forcePseudoState', { nodeId, forcedPseudoClasses: ['autofill'] })
    const input = page.locator(`#${id}`)
    expect(await input.evaluate(el => el.matches(':autofill'))).toBe(true)
    for (const focus of [false, true]) {
      if (focus) await input.focus()
      const shadow = await input.evaluate(el => getComputedStyle(el).boxShadow)
      expect(shadow).toContain('rgb(255, 255, 255)')
      expect(shadow).toContain('inset')
      const inner = await input.boundingBox()
      const outer = await input.locator('..').boundingBox()
      expect(inner!.y).toBeGreaterThanOrEqual(outer!.y + 1)
      expect(inner!.y + inner!.height).toBeLessThanOrEqual(outer!.y + outer!.height - 1)
      await expect(input).toHaveCSS('-webkit-text-fill-color', 'rgb(31, 41, 61)')
    }
  }
  await page.screenshot({ path: info.outputPath('login-autofill.png'), animations: 'disabled' })
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
})
