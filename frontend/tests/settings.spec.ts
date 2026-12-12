import { expect, test, type Page } from '@playwright/test'

test.use({ viewport: { width: 1280, height: 720 } })

async function openSettings(page: Page, account = 'admin') {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill(account)
  await page.getByLabel('密码', { exact: true }).fill(account === 'admin' ? 'Admin123456' : 'Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/workstation\/patients$/)
  await page.getByRole('button', { name: '设置', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '系统设置', exact: true })
  await expect(dialog).toBeVisible()
  return dialog
}

test('系统集中展示机构信息和版本信息，编辑后自动保存', async ({ page }, info) => {
  const requests: string[] = []
  page.on('request', request => { if (request.url().includes('/api/')) requests.push(request.url()) })
  const dialog = await openSettings(page)
  await expect(dialog.getByRole('tab', { name: '系统', exact: true })).toHaveAttribute('aria-selected', 'true')
  const system = dialog.getByRole('tabpanel', { name: '系统', exact: true })
  const name = system.getByLabel('医院或机构名称', { exact: true })
  const value = `测试医院-${Date.now()}`
  await name.fill(value)
  await dialog.getByLabel('科室名称', { exact: true }).fill(' 神经内科 ')
  await expect(page.locator('.el-message--success')).toHaveCount(0)
  await dialog.getByLabel('科室名称', { exact: true }).blur()
  await expect(dialog.locator('.settings-actions')).toHaveCount(0)
  await expect(dialog.getByRole('button', { name: '关闭', exact: true })).toHaveCount(1)
  await expect(page.locator('.el-message--success')).toHaveCount(0)
  await expect(dialog.getByRole('tablist').getByRole('tab')).toHaveText(['采集盒设置', '事件标记', '导联设置', '系统', '屏幕校准', '账号'])
  await expect(system.getByRole('heading', { level: 3 })).toHaveText(['机构信息', '系统设置', '系统信息', '版本信息'])
  await expect(system.getByRole('slider')).toHaveCount(2)
  await expect(system.getByRole('region', { name: '版本信息', exact: true }).getByText('软件版本', { exact: true })).toBeVisible()
  await dialog.getByRole('tab', { name: '账号', exact: true }).click()
  await expect(name).toBeHidden()
  await expect(dialog.getByRole('slider')).toHaveCount(0)
  await expect(dialog.getByRole('button', { name: '保存', exact: true })).toHaveCount(0)
  await dialog.getByRole('tab', { name: '事件标记', exact: true }).click()
  await expect(dialog.getByRole('button', { name: '新增事件', exact: true })).toBeVisible()
  await expect(dialog.getByRole('button', { name: '保存', exact: true })).toHaveCount(0)
  await dialog.getByRole('tab', { name: '导联设置', exact: true }).click()
  await expect(dialog.getByRole('button', { name: '新增方案', exact: true })).toBeEnabled()
  await expect(dialog.getByRole('button', { name: '保存方案', exact: true })).toHaveCount(0)
  await dialog.getByRole('tab', { name: '系统', exact: true }).click()
  await expect(name).toHaveValue(value)
  await page.screenshot({ path: info.outputPath('institution-admin-editable.png'), animations: 'disabled' })
  await dialog.getByRole('button', { name: '关闭', exact: true }).last().click()
  await expect(dialog).toBeHidden()
  await page.reload()
  await page.getByRole('button', { name: '设置', exact: true }).click()
  await expect(name).toHaveValue(value)
  await expect(dialog.getByLabel('科室名称', { exact: true })).toHaveValue('神经内科')
  const saved = await page.request.get('/api/settings/institution')
  expect((await saved.json()).institution_name).toBe(value)
  await dialog.getByRole('tab', { name: '系统', exact: true }).click()
  await expect(dialog.getByRole('slider')).toHaveCount(2)
  for (const slider of await dialog.getByRole('slider').all()) await expect(slider).toHaveAttribute('aria-disabled', 'true')
  await expect(dialog.getByText(/^已用 \d+\.\d{2} GB \/ \d+\.\d{2} GB$/)).toBeVisible()
  await expect(dialog.getByRole('region', { name: '版本信息', exact: true }).getByRole('row').filter({ hasText: '更新时间' })).toHaveText('更新时间—')
  const versionInfo = system.getByRole('region', { name: '版本信息', exact: true })
  await expect(versionInfo).not.toContainText(/frontend|backend|desktop|客户端版本/)
  await versionInfo.scrollIntoViewIfNeeded()
  await page.screenshot({ path: info.outputPath('system-about.png'), animations: 'disabled' })
  expect(requests.filter(url => /\/api\/(volume|brightness|disk)/.test(url))).toEqual([])
})

for (const close of ['icon', 'escape']) {
  test(`无效草稿经 ${close} 关闭时确认，取消后保留输入`, async ({ page }) => {
    const dialog = await openSettings(page)
    await dialog.getByLabel('医院或机构名称', { exact: true }).fill(close.repeat(130))
    if (close === 'escape') await page.keyboard.press('Escape')
    else await dialog.getByRole('button', { name: '关闭', exact: true }).click()
    const confirmation = page.getByRole('dialog', { name: '放弃未保存的更改', exact: true })
    await expect(confirmation).toBeVisible()
    await confirmation.getByRole('button', { name: '继续编辑' }).click()
    await expect(confirmation).toHaveCount(0)
    await expect(dialog.getByLabel('医院或机构名称', { exact: true })).toHaveValue(close.repeat(130))
    await page.keyboard.press('Escape')
    await confirmation.getByRole('button', { name: '放弃更改' }).click()
    await expect(dialog).toBeHidden()
  })
}

test('机构加载失败禁止保存，重新打开后恢复，版本失败时仍可保存机构', async ({ page }) => {
  let failInstitution = true
  let failVersion = true
  await page.route('**/api/settings/institution', async route => {
    if (route.request().method() === 'GET' && failInstitution) await route.fulfill({ status: 503, json: { detail: 'failed' } })
    else await route.continue()
  })
  await page.route('**/api/system/info', async route => {
    if (failVersion) await route.fulfill({ status: 503, json: { detail: 'bad release' } })
    else await route.continue()
  })
  const dialog = await openSettings(page)
  await expect(dialog.getByRole('button', { name: '保存', exact: true })).toHaveCount(0)
  await expect(dialog.getByLabel('医院或机构名称', { exact: true })).toBeDisabled()
  await expect(page.locator('.el-message--error').filter({ hasText: '版本信息暂不可用' })).toBeVisible()
  await expect(dialog.getByRole('button', { name: /重试/ })).toHaveCount(0)
  failInstitution = false
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await page.getByRole('button', { name: '设置', exact: true }).click()
  await expect(dialog.getByLabel('医院或机构名称', { exact: true })).toBeEnabled()
  await dialog.getByLabel('医院或机构名称', { exact: true }).fill(`独立保存-${Date.now()}`)
  const saved = page.waitForResponse(response => response.url().endsWith('/api/settings/institution') && response.request().method() === 'PUT')
  await dialog.getByLabel('医院或机构名称', { exact: true }).blur()
  expect((await saved).ok()).toBe(true)
  await expect(page.locator('.el-message--success')).toHaveCount(0)
  failVersion = false
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await page.getByRole('button', { name: '设置', exact: true }).click()
  await expect(dialog.getByText('版本信息暂不可用', { exact: true })).toHaveCount(0)
  await expect(dialog.getByRole('region', { name: '版本信息', exact: true }).getByRole('row').filter({ hasText: '更新时间' })).toHaveText('更新时间—')
})

test('关闭系统设置前会提交尚在等待的有效编辑', async ({ page }) => {
  const dialog = await openSettings(page)
  const input = dialog.getByLabel('医院或机构名称', { exact: true })
  const response = page.waitForResponse(result => result.url().endsWith('/api/settings/institution') && result.request().method() === 'PUT')
  await input.fill('关闭前自动保存的机构')
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  expect((await response).ok()).toBe(true)
  await expect(dialog).toBeHidden()
  expect(await (await page.request.get('/api/settings/institution')).json()).toMatchObject({ institution_name: '关闭前自动保存的机构' })
})

test('保存等待禁止重复操作，失败保留草稿并可继续编辑', async ({ page }) => {
  const dialog = await openSettings(page)
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  let fail = true
  await page.route('**/api/settings/institution', async route => {
    if (route.request().method() === 'PUT' && fail) {
      await gate
      await route.fulfill({ status: 503, json: { detail: 'failed' } })
    } else await route.continue()
  })
  const value = `重试保存-${Date.now()}`
  const institution = dialog.getByLabel('医院或机构名称', { exact: true })
  await institution.fill(value)
  await institution.blur()
  await expect(dialog.getByLabel('医院或机构名称', { exact: true })).toBeDisabled()
  for (const button of await dialog.getByRole('button', { name: '关闭', exact: true }).all()) await expect(button).toBeDisabled()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeVisible()
  release()
  await expect(page.locator('.el-message--error').filter({ hasText: '本地服务暂不可用' })).toBeVisible()
  await expect(dialog.getByRole('button', { name: '重试', exact: true })).toHaveCount(0)
  await expect(dialog.getByLabel('医院或机构名称', { exact: true })).toHaveValue(value)
  fail = false
  const saved = page.waitForResponse(response => response.url().endsWith('/api/settings/institution') && response.request().method() === 'PUT')
  await institution.fill(value + '新')
  await institution.blur()
  expect((await saved).ok()).toBe(true)
  await expect(page.locator('.el-message--success')).toHaveCount(0)
})

test('会话失效后保存返回登录且不保留草稿', async ({ page, context }) => {
  const dialog = await openSettings(page)
  const input = dialog.getByLabel('医院或机构名称', { exact: true })
  await input.fill('过期会话草稿')
  await input.blur()
  await context.clearCookies()
  await expect(page).toHaveURL(/login$/)
  expect(await page.evaluate(() => JSON.stringify({ ...localStorage }))).not.toContain('过期会话草稿')
})

test('版本信息只展示当前版本的更新记录，时间按北京时间显示', async ({ page }, testInfo) => {
  await page.route('**/api/system/info', route => route.fulfill({ json: {
    product_version: '2.3.4', released_at: '2026-10-16T02:30:00Z',
    components: { frontend: { version: '1.0.0' }, backend: { version: '1.1.0' }, desktop: { version: '9.9.9' } },
    update_history: [
      { version: '2.3.4', released_at: '2026-10-16T02:30:00Z', changes: ['显示客户端装机时间', '完善回放操作', '改进记录导出', '优化连接提示'] },
      { version: '2.3.10', released_at: null, changes: ['更高版本的说明'] },
      { version: '2.3.3', released_at: null, changes: ['将机构信息并入系统'] },
    ],
  } }))
  const dialog = await openSettings(page)
  const info = dialog.getByRole('region', { name: '版本信息', exact: true })
  await expect(info.getByRole('row').filter({ hasText: '软件版本' })).toContainText('V2.3.4')
  await expect(info.getByRole('row').filter({ hasText: '更新时间' })).toHaveText('更新时间—')
  await expect(info).not.toContainText(/1\.0\.0|1\.1\.0|9\.9\.9/)
  const history = info.getByRole('region', { name: '更新记录', exact: true })
  await expect(history.locator('article')).toHaveCount(1)
  const notes = history.locator('article ol > li')
  await expect(notes).toHaveText(['显示客户端装机时间', '完善回放操作', '改进记录导出', '优化连接提示'])
  await expect(history).toContainText('2026-10-16 10:30:00')
  await expect(history).not.toContainText('将机构信息并入系统')
  await expect(history).not.toContainText('更高版本的说明')
  await history.scrollIntoViewIfNeeded()
  await page.screenshot({ path: testInfo.outputPath('system-about-history.png'), animations: 'disabled' })
})

test('没有当前版本的说明时显示空更新记录', async ({ page }, testInfo) => {
  await page.route('**/api/system/info', route => route.fulfill({ json: {
    product_version: '1.0.0', released_at: null,
    components: { frontend: { version: '1.0.0' }, backend: { version: '1.0.0' }, desktop: { version: '1.0.0' } },
    update_history: [
      { version: '1.0.5', released_at: null, changes: ['正式版尚未包含的说明'] },
      { version: '0.9.0', released_at: null, changes: ['历史版本的说明'] },
    ],
  } }))
  const dialog = await openSettings(page)
  const info = dialog.getByRole('region', { name: '版本信息', exact: true })
  await expect(info.getByRole('row').filter({ hasText: '软件版本' })).toContainText('V1.0.0')
  const history = info.getByRole('region', { name: '更新记录', exact: true })
  await expect(history).toContainText('暂无更新记录')
  await expect(history.locator('article')).toHaveCount(0)
  await info.scrollIntoViewIfNeeded()
  await page.screenshot({ path: testInfo.outputPath('version-1.0.0.png'), animations: 'disabled' })
})

test('机构字段超长不能保存，去除首尾空格后按字符校验', async ({ page }) => {
  const dialog = await openSettings(page)
  const input = dialog.getByLabel('医院或机构名称', { exact: true })
  await input.fill('名'.repeat(129))
  await expect(dialog.getByRole('region', { name: '机构信息', exact: true }).getByRole('alert')).toContainText('128')
  await expect(dialog.getByRole('button', { name: '保存', exact: true })).toHaveCount(0)
  await input.fill(' ' + '名'.repeat(128) + ' ')
  await expect(dialog.getByRole('region', { name: '机构信息', exact: true }).getByRole('alert')).toHaveCount(0)
  await input.blur()
  await expect(page.locator('.el-message--success')).toHaveCount(0)
  await expect(input).toHaveValue('名'.repeat(128))
  await expect(page.getByRole('banner', { name: '顶部操作栏' }).getByRole('button', { name: '设置', exact: true })).toBeVisible()
  await expect(page.getByRole('banner', { name: '顶部操作栏' }).getByRole('button', { name: '切换账号', exact: true })).toHaveCount(0)
})

for (const width of [1280, 1024]) {
  test(`${width}px 设置弹窗紧凑且不超出窗口`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 720 })
    const dialog = await openSettings(page)
    await expect(dialog.getByLabel('医院或机构名称', { exact: true })).toBeEnabled()
    // Element Plus puts role=dialog on the full-viewport overlay, not the panel.
    const panel = dialog.locator('.el-dialog')
    await expect.poll(async () => Math.round((await panel.boundingBox())!.width)).toBe(Math.min(1040, width - 48))
    const box = await panel.boundingBox()
    expect(box).not.toBeNull()
    expect(box!.x).toBeGreaterThanOrEqual(0)
    expect(box!.x + box!.width).toBeLessThanOrEqual(width)
    expect(box!.y + box!.height).toBeLessThanOrEqual(720)
    await expect(dialog.getByLabel('医院或机构名称', { exact: true })).toHaveCSS('font-size', '14px')
    const titleLeft = await dialog.getByRole('heading', { name: '系统', exact: true }).evaluate(el => {
      const text = document.createRange()
      text.selectNodeContents(el)
      return text.getBoundingClientRect().left
    })
    const sectionMarkers = await dialog.getByRole('tabpanel', { name: '系统', exact: true }).locator('.settings-section h3')
      .evaluateAll(headings => headings.map(el => el.getBoundingClientRect().left))
    expect(sectionMarkers).toHaveLength(4)
    for (const left of sectionMarkers) expect(titleLeft).toBeCloseTo(left, 0)
    const selectedCategory = dialog.getByRole('tab', { name: '系统', exact: true })
    const categories = dialog.locator('.settings-tabs > .el-tabs__header')
    await expect(selectedCategory).toHaveCSS('height', '56px')
    await expect(categories).toHaveCSS('background-color', 'rgb(255, 255, 255)')
    await expect(selectedCategory).toHaveCSS('background-color', 'rgb(242, 245, 255)')
    await expect(selectedCategory).toHaveCSS('box-shadow', /3px 0px 0px 0px inset/)
    await expect(selectedCategory).toHaveCSS('color', 'rgb(61, 74, 92)')
    const iconInset = await selectedCategory.evaluate(el =>
      el.querySelector('.app-icon')!.getBoundingClientRect().left - el.getBoundingClientRect().left)
    expect(iconInset).toBeCloseTo(20)
    const categoryGaps = await categories.getByRole('tab').evaluateAll(tabs => {
      const boxes = tabs.map(tab => tab.getBoundingClientRect())
      return boxes.slice(1).map((box, index) => box.top - boxes[index].bottom)
    })
    expect(categoryGaps).toEqual(Array(5).fill(0))
    await page.screenshot({ path: testInfo.outputPath(`settings-${width}.png`), animations: 'disabled' })
    await dialog.getByRole('tab', { name: '采集盒设置', exact: true }).click()
    await expect(dialog.getByRole('switch', { name: 'Wi-Fi 设备搜索' })).toHaveCount(0)
    await expect(dialog.getByText('尚未配对设备', { exact: true })).toHaveCSS('font-size', '14px')
    await expect(dialog.getByRole('heading', { name: '我的设备', exact: true })).toHaveCSS('font-size', '16px')
    const storedBox = await (await page.request.get('/api/settings/acquisition-box')).json()
    await expect(dialog.getByLabel('设备 IP', { exact: true })).toHaveValue(storedBox.search_ip ?? '')
    await expect(dialog.getByLabel(/端口/)).toHaveCount(0)
    await expect(dialog.getByRole('tab', { name: '静态连接' })).toHaveAttribute('aria-selected', 'true')
    await expect(dialog.getByRole('button', { name: '连接', exact: true })).toBeEnabled()
    await expect(dialog.getByRole('button', { name: '保存', exact: true })).toHaveCount(0)
    await page.screenshot({ path: testInfo.outputPath(`acquisition-settings-${width}.png`), animations: 'disabled' })
    if (width === 1280) {
      await dialog.getByRole('tab', { name: '屏幕校准', exact: true }).click()
      await expect(dialog.getByRole('spinbutton', { name: '标尺比例', exact: true })).toBeEnabled()
      await dialog.getByRole('tab', { name: '系统', exact: true }).hover()
      await page.screenshot({ path: testInfo.outputPath('settings-category-spacing.png'), animations: 'disabled' })
    }
    if (width === 1024) {
      for (const narrowWidth of [604, 390]) {
        await page.setViewportSize({ width: narrowWidth, height: 760 })
        await expect(dialog.getByLabel('设备 IP', { exact: true })).toBeVisible()
        const narrowBox = (await panel.boundingBox())!
        expect(narrowBox.x).toBeGreaterThanOrEqual(0)
        expect(narrowBox.x + narrowBox.width).toBeLessThanOrEqual(narrowWidth)
        expect(narrowBox.y).toBeGreaterThanOrEqual(0)
        expect(narrowBox.y + narrowBox.height).toBeLessThanOrEqual(760)
        await expect(categories).toHaveClass(/is-top/)
        expect(await dialog.getByRole('tabpanel', { name: '采集盒设置' }).locator('.settings-content').evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
        await page.screenshot({ path: testInfo.outputPath(`acquisition-settings-${narrowWidth}.png`), animations: 'disabled' })
      }
    }
    await dialog.getByRole('button', { name: '关闭', exact: true }).last().click()
    await expect(dialog).toBeHidden()
  })
}

test('账号页退出保护草稿，取消保留，确认后结束会话', async ({ page }, info) => {
  const dialog = await openSettings(page)
  await dialog.getByLabel('医院或机构名称', { exact: true }).fill('账号操作前的无效草稿'.repeat(20))
  await dialog.getByRole('tab', { name: '账号', exact: true }).click()
  const panel = dialog.getByRole('tabpanel', { name: '账号', exact: true })
  await expect(panel.locator('.settings-account-name')).toHaveText('admin')
  await expect(panel.locator('.settings-account-name')).toHaveCSS('font-size', '18px')
  await expect(dialog.getByRole('button', { name: '保存', exact: true })).toHaveCount(0)
  await expect(page.getByRole('banner', { name: '顶部操作栏' }).getByRole('button', { name: '退出登录', exact: true })).toHaveCount(0)
  const logout = panel.getByRole('button', { name: '退出', exact: true })
  await expect(logout).toHaveCSS('background-color', 'rgb(245, 108, 108)')
  await logout.hover()
  await expect(logout).toHaveCSS('background-color', 'rgb(248, 152, 152)')
  await page.screenshot({ path: info.outputPath('danger-logout-hover.png'), animations: 'disabled' })
  await logout.click()
  const confirm = page.getByRole('dialog', { name: '放弃未保存的更改', exact: true })
  await confirm.getByRole('button', { name: '继续编辑' }).click()
  await dialog.getByRole('tab', { name: '系统', exact: true }).click()
  await expect(dialog.getByLabel('医院或机构名称', { exact: true })).toHaveValue('账号操作前的无效草稿'.repeat(20))
  await dialog.getByRole('tab', { name: '账号', exact: true }).click()
  await logout.click()
  await confirm.getByRole('button', { name: '放弃更改' }).click()
  await expect(page).toHaveURL(/login$/)
  await page.goto('/#/workstation')
  await expect(page).toHaveURL(/login$/)
})

test('账号退出等待禁止重复操作，失败可重试', async ({ page }) => {
  const dialog = await openSettings(page)
  await dialog.getByRole('tab', { name: '账号', exact: true }).click()
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  await page.route('**/api/auth/logout', async route => { await gate; await route.fulfill({ status: 503, json: { detail: '退出失败' } }) })
  await dialog.getByRole('button', { name: '退出', exact: true }).click()
  try {
    await expect(dialog.getByRole('button', { name: '正在退出…' })).toBeDisabled()
    await expect(dialog.getByRole('button', { name: '切换账号', exact: true })).toHaveCount(0)
    await expect(dialog.getByRole('button', { name: '关闭', exact: true }).last()).toBeDisabled()
  } finally { release() }
  await expect(page.locator('.el-message--error')).toContainText('退出登录失败')
  await expect(dialog).toBeVisible()
  await page.unroute('**/api/auth/logout')
  await dialog.getByRole('button', { name: '退出', exact: true }).click()
  await expect(page).toHaveURL(/login$/)
})

test('其他账号仅可查看机构信息，不能编辑或保存', async ({ page, request }, info) => {
  expect((await request.post('/api/auth/login', { data: { username: 'admin', password: 'Admin123456' }, headers: { 'X-EEG-Client': 'desktop', Origin: 'http://127.0.0.1:5174' } })).ok()).toBeTruthy()
  expect((await request.put('/api/settings/institution', { data: { institution_name: '测试医院', department_name: '神经内科' }, headers: { 'X-EEG-Client': 'desktop', Origin: 'http://127.0.0.1:5174' } })).ok()).toBeTruthy()
  const before = await openSettings(page, 'demo')
  const stored = await (await page.request.get('/api/settings/institution')).json()
  for (const [label, value] of [['医院或机构名称', stored.institution_name], ['科室名称', stored.department_name]]) {
    const input = before.getByLabel(label, { exact: true })
    await expect(input).toHaveValue(value)
    await expect(input).not.toBeEditable()
    await input.focus()
    await page.keyboard.type('不可修改')
    await expect(input).toHaveValue(value)
  }
  await expect(before.getByRole('button', { name: '保存', exact: true })).toHaveCount(0)
  await page.screenshot({ path: info.outputPath('institution-doctor-readonly.png'), animations: 'disabled' })
  const denied = await page.request.put('/api/settings/institution', { data: { institution_name: '不可修改', department_name: '其他科室' }, headers: { 'X-EEG-Client': 'desktop', Origin: 'http://127.0.0.1:5174' } })
  expect(denied.status()).toBe(403)
  expect(await (await page.request.get('/api/settings/institution')).json()).toEqual(stored)
  await before.getByRole('button', { name: '关闭', exact: true }).last().click()
  await expect(before).toBeHidden()
  await expect(page.getByRole('dialog', { name: '放弃未保存的更改', exact: true })).toHaveCount(0)
})
