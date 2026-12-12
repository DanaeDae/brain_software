import { expect, test, type Page } from '@playwright/test'

async function login(page: Page, admin = false, institutionAdmin = false) {
  if (admin) {
    await page.route('**/api/acquisition/sessions/exit-status', route => route.fulfill({ json: { active: false } }))
    await page.route('**/api/acquisition/sessions/active', route => route.fulfill({ json: null }))
    await page.route('**/api/settings/acquisition-box', route => route.fulfill({ json: { paired_device_id: null } }))
    await page.route('**/api/system/controls/disk', route => route.fulfill({ json: { available_bytes: 800, used_bytes: 200, total_bytes: 1000 } }))
    const user = { id: 991, username: 'admin', role: 'admin', must_change_password: false }
    await page.route('**/api/auth/me', route => route.fulfill({ json: user }))
    await page.route('**/api/auth/login', route => route.fulfill({ json: user }))
    await page.route('**/api/patients?*', route => route.fulfill({ json: { items: [], total: 0, page: 1, page_size: 20 } }))
    await page.route('**/api/admin/users', route => route.fulfill({ json: [] }))
    await page.route('**/api/admin/messages?*', route => route.fulfill({ json: { items: [], total: 0, unread: 0 } }))
  }
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill(admin || institutionAdmin ? 'admin' : 'demo')
  await page.getByLabel('密码', { exact: true }).fill(institutionAdmin ? 'Admin123456' : 'Demo123456')
  await page.getByRole('button', { name: '登录工作站', exact: true }).click()
  await expect(page).toHaveURL(/workstation\/patients$/)
}

for (const width of [1280, 390]) {
  test(`设置保存不弹成功消息：${width}`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 800 })
    await login(page, false, true)
    await page.getByRole('button', { name: '设置', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: '系统设置', exact: true })
    await dialog.getByLabel('医院或机构名称', { exact: true }).fill(`消息验证-${Date.now()}`)
    await dialog.getByLabel('医院或机构名称', { exact: true }).blur()
    await expect(page.locator('.el-message--success')).toHaveCount(0)
    await page.screenshot({ path: info.outputPath(`settings-success-${width}.png`), animations: 'disabled' })
    await dialog.getByRole('tab', { name: '屏幕校准', exact: true }).click()
    const scale = dialog.getByRole('spinbutton', { name: '标尺比例', exact: true })
    await expect(scale).toBeEnabled()
    await scale.press('ArrowUp')
    await expect(page.locator('.el-message--success').filter({ hasText: '屏幕校准已保存' })).toHaveCount(0)
  })
}

test('账号提交结果未确认使用 warning 并保留草稿', async ({ page }, info) => {
  await login(page, true)
  await page.goto('/#/admin')
  await page.route('**/api/admin/users', route => route.request().method() === 'POST' ? route.abort('failed') : route.fulfill({ json: [] }))
  await page.getByRole('button', { name: '新建账号', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '新建账号', exact: true })
  await dialog.getByLabel('账号', { exact: true }).fill('messageDoctor')
  await dialog.getByRole('button', { name: '新建', exact: true }).click()
  await expect(page.locator('.el-message--warning')).toContainText('结果未确认')
  await expect(page.locator('.el-message--error')).toHaveCount(0)
  await expect(dialog.getByLabel('账号', { exact: true })).toHaveValue('messageDoctor')
  await page.screenshot({ path: info.outputPath('uncertain-warning.png'), animations: 'disabled' })
})

test('并发会话过期只提示一次并回到登录页，错误密码不误报过期', async ({ page }, info) => {
  await login(page)
  await page.route('**/api/patients?*', route => route.fulfill({ status: 401, json: { detail: '请先登录' } }))
  await page.evaluate(async () => {
    // @ts-expect-error Vite browser module
    const { patientsApi } = await import('/src/api/patients.ts')
    await Promise.allSettled([patientsApi.list({}, 1, 20), patientsApi.list({}, 1, 20)])
  })
  await expect(page).toHaveURL(/#\/login$/)
  const expiryMessage = page.locator('.el-message--info').filter({ hasText: '登录已过期，请重新登录' })
  await expect(expiryMessage).toHaveCount(1)
  await expect(expiryMessage.locator('.el-badge')).toHaveCount(0)
  await page.screenshot({ path: info.outputPath('session-expired-info.png'), animations: 'disabled' })
  await expect(expiryMessage).toBeHidden()
  await page.route('**/api/auth/login', route => route.fulfill({ status: 401, json: { detail: '账号或密码错误' } }))
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Wrong1234')
  await page.getByRole('button', { name: '登录工作站', exact: true }).click()
  const loginError = page.locator('.el-message--error')
  await expect(loginError).toHaveText('账号名或登录密码不正确')
  await expect(loginError).toHaveCSS('width', '400px')
  await expect(loginError).toHaveCSS('height', '48px')
  await expect(loginError).toHaveCSS('background-color', 'rgb(255, 255, 255)')
  await expect(loginError.locator('.el-message__icon')).toHaveCSS('width', '20px')
  await loginError.locator('.el-message__closeBtn').click()
  await expect(loginError).toBeHidden()
  await expect(expiryMessage).toHaveCount(0)
})

test('连续两次删除相同数量的患者都提示成功', async ({ page }) => {
  const patients = ['甲', '乙'].map((suffix, index) => ({ id: `message-${index}`, name: `消息患者${suffix}`, birth_date: '1990-01-01', sex: 'male', disease_type: '待评估', created_at: 1794000000, last_assessment_at: null }))
  await page.route('**/api/patients?*', route => route.fulfill({ json: { items: patients, total: patients.length, page: 1, page_size: 20 } }))
  await page.route('**/api/patients/delete', route => {
    const ids = route.request().postDataJSON().ids as string[]
    for (let index = patients.length - 1; index >= 0; index--) if (ids.includes(patients[index]!.id)) patients.splice(index, 1)
    return route.fulfill({ status: 204 })
  })
  await login(page)
  for (const suffix of ['甲', '乙']) {
    await page.getByRole('row').filter({ hasText: `消息患者${suffix}` }).getByRole('button', { name: '删除', exact: true }).click()
    const dialog = page.getByRole('dialog', { name: '删除患者', exact: true })
    await expect(dialog.locator('.client-dialog')).toHaveCSS('width', '400px')
    await expect(dialog.locator('.client-dialog')).toHaveCSS('height', '200px')
    await expect(dialog).not.toContainText('原始数据保留')
    await dialog.getByRole('button', { name: '删除', exact: true }).click()
    await expect(dialog).toBeHidden()
    const message = page.locator('.el-message--success').filter({ hasText: '已删除 1 位患者' })
    await expect(message).toBeVisible()
    await expect(message).toBeHidden()
  }
})

test('窄屏长失败消息完整换行，保存草稿且不被弹窗遮挡', async ({ page }, info) => {
  await login(page, true)
  await page.setViewportSize({ width: 390, height: 800 })
  await page.goto('/#/admin')
  const detail = '账号已存在，请核对账号名称后重新填写。'.repeat(5)
  await page.route('**/api/admin/users', route => route.request().method() === 'POST' ? route.fulfill({ status: 409, json: { detail } }) : route.fulfill({ json: [] }))
  await page.getByRole('button', { name: '新建账号', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '新建账号', exact: true })
  await dialog.getByLabel('账号', { exact: true }).fill('messageDoctor')
  await dialog.getByRole('button', { name: '新建', exact: true }).click()
  const message = page.locator('.el-message--error')
  await expect(message).toContainText(detail)
  await expect(message).toBeInViewport({ ratio: 1 })
  expect(await message.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
  await expect(dialog.getByLabel('账号', { exact: true })).toHaveValue('messageDoctor')
  await page.screenshot({ path: info.outputPath('long-error-narrow.png'), animations: 'disabled' })
})

test('忽略设备成功后移出我的设备，失败时保留', async ({ page }) => {
  let fail = true
  const paired = { search_ip: null, search_port: null, paired_device_id: 55, paired_at: 1, updated_at: 1, updated_by: 1 }
  await page.route('**/api/settings/acquisition-box', route => route.fulfill({ json: paired }))
  await page.route('**/api/devices?*', route => route.fulfill({ json: [{ id: 55, name: '配对测试设备' }] }))
  await page.route(/\/api\/settings\/acquisition-box\/pairing(?:\?.*)?$/, route => fail ? route.fulfill({ status: 503, json: {} }) : route.fulfill({ json: { ...paired, paired_device_id: null, paired_at: null } }))
  await login(page)
  await page.getByRole('button', { name: '设置', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: '系统设置', exact: true })
  await dialog.getByRole('tab', { name: '采集盒设置', exact: true }).click()
  await dialog.getByRole('button', { name: '配对测试设备的详细信息' }).click()
  const detail = page.getByRole('dialog', { name: '设备详细信息' })
  await detail.getByRole('button', { name: '忽略此设备', exact: true }).click()
  await expect(page.locator('.el-message--error')).toBeVisible()
  await expect(page.locator('.el-message--success')).toHaveCount(0)
  fail = false
  await detail.getByRole('button', { name: '忽略此设备', exact: true }).click()
  await expect(page.locator('.el-message--success')).toHaveText('已忽略设备')
  await expect(detail).toHaveCount(0)
  await expect(dialog.getByText('尚未配对设备', { exact: true })).toBeVisible()
})
