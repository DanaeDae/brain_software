import { simulateBackendExit } from './fixtures/backendExit'
import { expect, test, type Page } from '@playwright/test'
import { randomUUID } from 'node:crypto'

async function login(page: Page, account = 'demo', password = account === 'admin' ? 'Admin123456' : 'Demo123456') {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill(account)
  await page.getByLabel('密码', { exact: true }).fill(password)
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/workstation\/patients$/)
}

test('可用磁盘空间低于20%时显示可手动关闭的红色Message', async ({ page }) => {
  await page.clock.install()
  let diskReads = 0
  await page.route('**/api/system/controls/disk', route => {
    diskReads++
    return route.fulfill({
      json: { total_bytes: 100, used_bytes: 81, available_bytes: 19 },
    })
  })
  await login(page)
  const warning = page.locator('.el-message').filter({ hasText: '可用磁盘空间已低于20%，请及时清理' })
  await expect(warning).toBeVisible()
  await expect(warning).toHaveClass(/el-message--error/)
  await expect(warning.locator('.el-message__closeBtn')).toBeVisible()
  await page.clock.fastForward(5_200)
  await expect(warning).toBeVisible()
  await warning.locator('.el-message__closeBtn').click()
  await expect(warning).toHaveCount(0)
  await page.clock.fastForward(5 * 60 * 1000)
  await expect.poll(() => diskReads).toBeGreaterThan(1)
  await expect(warning).toHaveCount(0)
})

test('可用磁盘空间恰好20%时不显示告警', async ({ page }) => {
  await page.route('**/api/system/controls/disk', route => route.fulfill({
    json: { total_bytes: 100, used_bytes: 80, available_bytes: 20 },
  }))
  await login(page)
  await expect(page.locator('.el-message').filter({ hasText: '可用磁盘空间已低于20%，请及时清理' })).toHaveCount(0)
})

test('设置标签支持方向键，切换后保留机构草稿', async ({ page }) => {
  await login(page, 'admin')
  await page.getByRole('button', { name: '设置', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '系统设置', exact: true })
  const field = dialog.getByLabel('医院或机构名称', { exact: true })
  await expect(field).toBeEnabled()
  await field.fill('尚未保存的机构')
  const system = dialog.getByRole('tab', { name: '系统', exact: true })
  await expect(system).toHaveAttribute('aria-selected', 'true')
  await system.focus()
  await page.keyboard.press('ArrowDown')
  await expect(dialog.getByRole('tab', { name: '屏幕校准', exact: true })).toHaveAttribute('aria-selected', 'true')
  await expect(field).toBeHidden()
  await page.keyboard.press('ArrowUp')
  await expect(system).toHaveAttribute('aria-selected', 'true')
  await expect(field).toHaveValue('尚未保存的机构')
})

test('数据管理无效日期不使用旧日期查询，修正及清空后恢复', async ({ page }) => {
  const urls: string[] = []
  await page.route('**/api/patients/records?*', route => {
    urls.push(route.request().url())
    return route.fulfill({ json: { items: [], page: 1, page_size: 20, total: 0 } })
  })
  await login(page)
  await page.goto('/#/workstation/data-management')
  const filter = page.getByRole('search', { name: '历史检查筛选' })
  const dateRange = filter.getByRole('group', { name: '日期范围' })
  await expect(dateRange).toBeInViewport()
  const start = dateRange.getByLabel('开始日期', { exact: true })
  await start.fill('2026-02-20')
  await start.press('Tab')
  await expect.poll(() => urls.at(-1)).toContain('recorded_from=2026-02-20')
  const count = urls.length
  await start.fill('2026-02-30')
  await start.press('Tab')
  await expect(filter.getByText('请输入有效日期')).toBeVisible()
  await expect(start).toHaveJSProperty('validationMessage', '请输入有效日期（YYYY-MM-DD），或清空后重新选择')
  await filter.getByRole('searchbox').fill('不应自动提交')
  await page.waitForTimeout(400)
  expect(urls).toHaveLength(count)
  await filter.getByRole('searchbox').clear()
  await start.clear()
  await start.press('Tab')
  await expect(start).toHaveValue('')
  await expect.poll(() => urls.length).toBe(count + 1)
  expect(urls.at(-1)).not.toContain('recorded_from=2026-02-20')
})

test('标准错误弹窗首次显示具有唯一alertdialog并把焦点置于确认', async ({ page }, info) => {
  await page.goto('/component-lab.html')
  await page.getByPlaceholder('搜索组件').fill('ErrorDialog')
  await page.getByRole('button', { name: /ErrorDialog/ }).click()
  const dialog = page.getByRole('alertdialog', { name: '操作未完成' })
  await expect(dialog).toHaveCount(1)
  await expect(dialog.locator('.el-dialog')).toBeVisible()
  await expect(dialog.getByRole('dialog')).toHaveCount(0)
  await expect(dialog.getByRole('button', { name: '知道了' })).toBeFocused()
  await expect(dialog).toHaveCSS('animation-name', 'none')
  const box = (await dialog.locator('.el-dialog').boundingBox())!
  const viewport = page.viewportSize()!
  expect(box.height).toBeLessThan(viewport.height - 32)
  expect(box.x).toBeCloseTo((viewport.width - box.width) / 2, 0)
  expect(box.y).toBeCloseTo((viewport.height - box.height) / 2, 0)
  await page.screenshot({ path: info.outputPath('error-dialog.png'), animations: 'disabled' })
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(page.getByRole('button', { name: /ErrorDialog/ })).toBeFocused()
})

test('连接异常使用顶部Message且恢复后清理，不显示整条横幅', async ({ page }, info) => {
  const exit = await simulateBackendExit(page)
  await login(page)
  await exit()
  const notice = page.getByRole('status', { name: '应用服务连接状态' })
  await expect(notice).toBeVisible({ timeout: 12000 })
  await page.screenshot({ path: info.outputPath('service-message.png'), animations: 'disabled' })
  await expect(notice.locator('xpath=ancestor::*[contains(concat(" ", normalize-space(@class), " "), " el-message ")]')).toBeVisible()
  await expect(page.locator('.application-connection-notice')).toHaveCount(0)
  expect((await notice.boundingBox())!.width).toBeLessThan(600)
  await expect(page.getByRole('button', { name: '重新连接' })).toHaveCount(0)
  await page.reload()
  await expect(notice).toHaveCount(0)
  await expect(page.getByRole('region', { name: '患者列表', exact: true })).toBeVisible()
})

test('新建医师使用账号名登录，改密后才能进入工作站', async ({ page }, info) => {
  const username = `new_-${randomUUID().slice(0, 8)}`
  const headers = { 'X-EEG-Client': 'desktop' }
  expect((await page.request.post('/api/auth/login', {
    headers, data: { username: 'admin', password: 'Admin123456' },
  })).ok()).toBe(true)
  await page.goto('/#/admin')
  await page.getByRole('button', { name: '新建账号', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '新建账号', exact: true })
  await expect(dialog).toBeVisible()
  await expect(dialog.locator('input')).toHaveCount(1)
  await expect(dialog.getByPlaceholder('请输入账号', { exact: true })).toBeVisible()
  await expect(dialog.getByRole('button', { name: '账号规则' })).toHaveClass(/\bicon-button\b/)
  await expect(dialog.getByText('账号', { exact: true })).toHaveCSS('font-weight', '700')
  await expect(dialog.getByRole('textbox', { name: '账号' }).locator('..')).toHaveCSS('height', '40px')
  await page.screenshot({ path: info.outputPath('create-account.png'), animations: 'disabled' })
  await dialog.getByRole('textbox', { name: '账号' }).fill(username)
  await dialog.getByRole('textbox', { name: '账号' }).press('Enter')
  await expect(page.getByText('账号已创建', { exact: true })).toBeVisible()
  await expect(page.getByRole('cell', { name: username, exact: true })).toBeVisible()
  expect((await page.request.post('/api/auth/logout', { headers })).status()).toBe(204)
  const doctorPage = await page.context().newPage()
  await doctorPage.goto('/#/login')
  await doctorPage.getByLabel('账号', { exact: true }).fill(username)
  await doctorPage.getByLabel('密码', { exact: true }).fill(username)
  await doctorPage.getByRole('button', { name: '登录工作站' }).click()
  await expect(doctorPage).toHaveURL(/#\/change-password$/)
  const notice = doctorPage.getByText('首次登录请修改密码', { exact: true })
  await expect(notice).toBeVisible()
  await expect(notice.locator('..')).toHaveCSS('opacity', '1')
  await doctorPage.screenshot({ path: info.outputPath('new-account-first-login.png'), animations: 'disabled' })
  await doctorPage.getByLabel('原密码', { exact: true }).fill(username)
  await doctorPage.getByLabel('新密码', { exact: true }).fill('NewPassword123')
  await doctorPage.getByLabel('确认新密码', { exact: true }).fill('NewPassword123')
  await doctorPage.getByRole('button', { name: '确认修改' }).click()
  await expect(doctorPage).toHaveURL(/#\/login$/)
  await login(doctorPage, username, 'NewPassword123')
})

test('医师用重置后的账号名登录，必须先设置新密码', async ({ page }, info) => {
  const username = `reset_-${randomUUID().slice(0, 8)}`
  const headers = { 'X-EEG-Client': 'desktop' }
  expect((await page.request.post('/api/auth/login', {
    headers, data: { username: 'admin', password: 'Admin123456' },
  })).ok()).toBe(true)
  expect((await page.request.post('/api/admin/users', {
    headers, data: { username },
  })).status()).toBe(201)
  await page.goto('/#/admin')
  await page.getByRole('searchbox', { name: '搜索账号' }).fill(username)
  const row = page.getByRole('row').filter({ hasText: username })
  await expect(row.getByRole('button', { name: '修改密码', exact: true })).toHaveCount(0)
  await row.getByRole('button', { name: '重置密码', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '重置密码', exact: true })
  await page.screenshot({ path: info.outputPath('reset-confirmation.png'), animations: 'disabled' })
  await dialog.getByRole('button', { name: '重置', exact: true }).press('Enter')
  await expect(page.getByText('密码已重置为账号名，请登录后修改')).toBeVisible()
  await page.screenshot({ path: info.outputPath('reset-success.png'), animations: 'disabled' })
  expect((await page.request.post('/api/auth/logout', { headers })).status()).toBe(204)
  const doctorPage = await page.context().newPage()
  await doctorPage.goto('/#/login')
  await doctorPage.getByLabel('账号', { exact: true }).fill(username)
  await doctorPage.getByLabel('密码', { exact: true }).fill(username)
  await doctorPage.getByRole('button', { name: '登录工作站' }).click()
  await expect(doctorPage).toHaveURL(/#\/change-password$/)
  await expect(doctorPage.locator('.app-message.el-message--success').filter({ hasText: '首次登录请修改密码' })).toBeVisible()
  await doctorPage.goto('/#/workstation/data-management')
  await expect(doctorPage).toHaveURL(/#\/change-password$/)
  await expect(doctorPage.getByText('请先修改临时密码，再进入工作站。')).toBeVisible()
  await doctorPage.screenshot({ path: info.outputPath('required-password-change.png'), animations: 'disabled' })
  await doctorPage.getByLabel('原密码', { exact: true }).fill(username)
  await doctorPage.getByLabel('新密码', { exact: true }).fill('NewPassword123')
  await doctorPage.getByLabel('确认新密码', { exact: true }).fill('NewPassword123')
  await doctorPage.getByLabel('确认新密码', { exact: true }).press('Enter')
  await expect(doctorPage).toHaveURL(/#\/login$/)
  await doctorPage.getByLabel('账号', { exact: true }).fill(username)
  await doctorPage.getByLabel('密码', { exact: true }).fill('NewPassword123')
  await doctorPage.getByRole('button', { name: '登录工作站' }).click()
  await expect(doctorPage).toHaveURL(/#\/workstation\/patients$/)
})

test('工作台A到B再到A的旧加载响应不覆盖当前草稿', async ({ page }) => {
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  let reads = 0
  await page.route('**/__component-lab/source?path=common%2FAppIcon.vue', async route => {
    const first = ++reads === 1
    if (first) await gate
    await route.fulfill({ json: { source: first ? '<template>旧响应</template>' : '<template>新响应</template>', version: first ? 'old' : 'new' } })
  })
  try {
    await page.goto('/component-lab.html')
    await expect(page.getByLabel('组件源码')).toHaveValue(/<template>/)
    await page.getByRole('button', { name: /AppIcon/ }).click()
    await expect.poll(() => reads).toBe(1)
    await expect(page.getByLabel('组件源码')).toBeDisabled()
    await page.getByRole('button', { name: /AppDateInput/ }).click()
    await expect(page.getByLabel('组件源码')).toHaveValue(/<ElDatePicker/)
    await page.getByRole('button', { name: /AppIcon/ }).click()
    await expect(page.getByLabel('组件源码')).toHaveValue('<template>新响应</template>')
    await page.getByLabel('组件源码').fill('<template>当前草稿</template>')
    const oldResponse = page.waitForResponse(response => response.url().includes('path=common%2FAppIcon.vue'))
    release()
    await (await oldResponse).finished()
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
    await expect(page.getByLabel('组件源码')).toHaveValue('<template>当前草稿</template>')
  } finally { release() }
})

test('工作台保存等待时禁止重复提交，迟到结果不覆盖新编辑会话', async ({ page }, info) => {
  let release!: () => void
  const gate = new Promise<void>(resolve => { release = resolve })
  let saves = 0
  let reads = 0
  let lastVersion = ''
  await page.route('**/__component-lab/source?path=common%2FAppDateInput.vue', async route => {
    if (route.request().method() !== 'PUT') {
      if (++reads === 1) return route.continue()
      return route.fulfill({ json: { source: '<template>新编辑会话</template>', version: 'fresh' } })
    }
    lastVersion = route.request().postDataJSON().version
    saves++; await gate
    await route.fulfill({ json: { version: 'saved' } })
  })
  try {
    await page.goto('/component-lab.html')
    await expect(page.getByLabel('组件源码')).toHaveValue(/<template>/)
    await page.screenshot({ path: info.outputPath('component-lab.png'), animations: 'disabled' })
    await page.getByLabel('组件源码').fill('<template>保存测试</template>')
    const save = page.getByRole('button', { name: '保存源码' })
    await save.click()
    await expect.poll(() => saves).toBe(1)
    await expect(save).toBeDisabled()
    await page.getByRole('button', { name: /AppIcon/ }).click()
    const confirm = page.getByRole('dialog', { name: '放弃未保存的源码' })
    await expect(confirm).toBeVisible()
    await expect(page.locator('.app-dialog-overlay')).toHaveCSS('opacity', '1')
    await expect(confirm.locator('.client-dialog')).toHaveCSS('width', '400px')
    await page.screenshot({ path: info.outputPath('component-lab-discard.png'), animations: 'disabled' })
    await confirm.getByRole('button', { name: '继续编辑' }).click()
    await expect(page.getByLabel('组件源码')).toHaveValue('<template>保存测试</template>')
    await page.getByRole('button', { name: /AppIcon/ }).click()
    await confirm.getByRole('button', { name: '放弃修改并切换' }).click()
    await expect(page.getByLabel('组件源码')).toHaveValue(/<svg/)
    await page.getByRole('button', { name: /AppDateInput/ }).click()
    await expect(page.getByLabel('组件源码')).toHaveValue('<template>新编辑会话</template>')
    await page.getByLabel('组件源码').fill('<template>当前草稿</template>')
    const oldResponse = page.waitForResponse(response => response.url().includes('path=common%2FAppDateInput.vue') && response.request().method() === 'PUT')
    release()
    await (await oldResponse).finished()
    await expect(save).toBeEnabled()
    await expect(page.getByLabel('组件源码')).toHaveValue('<template>当前草稿</template>')
    await expect(page.getByText('已保存，预览将随源码更新。', { exact: true })).toHaveCount(0)
    await save.click()
    await expect.poll(() => saves).toBe(2)
    expect(lastVersion).toBe('fresh')
    await expect(save).toBeDisabled()
  } finally { release() }
})
