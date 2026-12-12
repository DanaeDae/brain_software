import { expect, test, type Page } from '@playwright/test'
import { writeFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { execFileSync } from 'node:child_process'

const documentation = JSON.parse(execFileSync(fileURLToPath(new URL('../../backend/.venv/bin/python', import.meta.url)), ['-c', 'import json; from eeg_backend.application.integration_documentation import documentation; print(json.dumps(documentation("https://192.168.1.10:8765/integration/v1")))'], { encoding: 'utf8' }))

const admin = { id: 1, username: 'admin', role: 'admin', must_change_password: false, advanced_access: true }
const initial = { id: 4, name: '科研平台', token_hint: 'eeg_…a9c2', active: true, created_at: 1730000000, last_used_at: null, expires_at: null }
async function mock(page: Page) {
  let config = { enabled: false, status: 'stopped', addresses: [] as string[], error: null as string | null }
  let clients = [initial]
  await page.route('**/api/admin/integration/documentation', r => r.fulfill({ json: documentation }))
  await page.route('**/api/admin/integration/documentation/file?format=*', r => r.fulfill({
    contentType: 'application/octet-stream', body: 'test-document-download',
  }))
  await page.route('**/api/auth/me', r => r.fulfill({ json: admin }))
  await page.route('**/api/settings/acquisition-box', r => r.fulfill({ json: { paired_device_id: null, search_ip: null, search_port: null } }))
  await page.route('**/api/system/controls/disk', r => r.fulfill({ json: { available_bytes: 800, used_bytes: 200, total_bytes: 1000 } }))
  await page.route('**/api/admin/messages?*', r => r.fulfill({ json: { items: [], total: 0, unread: 0 } }))
  await page.route('**/api/admin/users', r => r.fulfill({ json: [{ ...admin, active: true }, { id: 2, username: 'doctor', role: 'doctor', active: true }, { id: 3, username: 'disabled', active: false }] }))
  await page.route('**/api/admin/integration/config', async r => {
    if (r.request().method() === 'PUT') { const enabled = r.request().postDataJSON().enabled; config = { enabled, status: enabled ? 'running' : 'stopped', addresses: enabled ? ['https://192.168.1.10:8765/integration/v1'] : [], error: null } }
    await r.fulfill({ json: config })
  })
  await page.route('**/api/admin/integration/clients', async r => {
    if (r.request().method() === 'POST') { const body = r.request().postDataJSON(); const client = { ...initial, ...body, id: 5, token_hint: 'eeg_…abcd' }; clients = [...clients, client]; await r.fulfill({ status: 201, json: { ...client, token: 'fixture-secret-created' } }); return }
    await r.fulfill({ json: clients })
  })
  await page.route('**/api/admin/integration/clients/*', async r => {
    const body = r.request().postDataJSON(); clients = clients.map(c => ({ ...c, ...body })); await r.fulfill({ json: clients[0] })
  })
  await page.route('**/api/admin/integration/clients/*/active', async r => { clients = clients.map(c => ({ ...c, active: r.request().postDataJSON().active })); await r.fulfill({ json: clients[0] }) })
  await page.route('**/api/admin/integration/clients/*/rotate', r => r.fulfill({ json: { ...initial, token: 'fixture-secret-rotated' } }))
}

test('管理员共享导航、真实状态、地址与关闭确认', async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await mock(page)
  await page.context().grantPermissions(['clipboard-read', 'clipboard-write'])
  await page.goto('/#/admin')
  await page.getByRole('menuitem', { name: '三方对接管理' }).click()
  await expect(page).toHaveURL(/#\/admin\/integration$/)
  await expect(page.getByRole('heading', { name: '三方对接管理' })).toBeVisible()
  for (const name of [/^三方接口/, /^应用 Token$/]) {
    const heading = page.getByRole('heading', { name, level: 2 })
    await expect(heading).toHaveCSS('font-weight', '700')
    await expect(heading).toHaveCSS('font-size', '16px')
    const marker = await heading.evaluate(el => {
      const style = getComputedStyle(el, '::before')
      return [style.width, style.height, style.backgroundColor]
    })
    expect(marker).toEqual(['3px', '14px', 'rgb(39, 94, 255)'])
  }
  const help = (await page.getByRole('button', { name: '三方接口调用帮助' }).boundingBox())!
  const interfaceSwitch = (await page.getByRole('switch', { name: '开启三方接口' }).locator('..').boundingBox())!
  const gap = interfaceSwitch.x - help.x - help.width
  expect(gap).toBeGreaterThanOrEqual(0)
  expect(gap).toBeLessThanOrEqual(12)
  expect(interfaceSwitch.y + interfaceSwitch.height / 2).toBeCloseTo(help.y + help.height / 2)
  await expect(page.getByText('已停止', { exact: true })).toBeVisible()
  await page.getByRole('switch', { name: '开启三方接口' }).press('Space')
  await expect(page.getByText('运行中', { exact: true })).toBeVisible()
  const address = page.getByText('https://192.168.1.10:8765/integration/v1', { exact: true })
  await expect(address).toBeVisible()
  const label = page.getByText('接口地址', { exact: true })
  const copy = page.getByRole('button', { name: '复制地址' }).getByText('复制', { exact: true })
  const textTop = (locator: typeof address) => locator.evaluate(el => {
    const range = document.createRange()
    range.selectNodeContents(el)
    return range.getClientRects()[0].top
  })
  const [labelTop, addressTop, copyTop] = await Promise.all([textTop(label), textTop(address), textTop(copy)])
  expect(Math.abs(labelTop - addressTop)).toBeLessThanOrEqual(1)
  expect(Math.abs(labelTop - copyTop)).toBeLessThanOrEqual(1)
  await page.getByRole('button', { name: '复制地址' }).click()
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe('https://192.168.1.10:8765/integration/v1')
  await expect(page.getByText('三方接口已开启', { exact: true })).toBeHidden()
  await page.mouse.move(0, 0)
  await page.screenshot({ path: info.outputPath('integration-main.png'), animations: 'disabled' })
  await page.getByRole('switch', { name: '开启三方接口' }).press('Space')
  const dialog = page.getByRole('dialog', { name: '关闭三方接口' })
  await expect(dialog).toContainText('无法继续访问')
  await expect(dialog.getByRole('button', { name: '确认关闭' })).toHaveCSS('background-color', 'rgb(245, 108, 108)')
  await page.screenshot({ path: info.outputPath('integration-stop-confirm.png'), animations: 'disabled' })
  await dialog.getByRole('button', { name: '取消' }).click()
  await expect(page.getByRole('switch', { name: '开启三方接口' })).toBeChecked()
  await page.getByRole('switch', { name: '开启三方接口' }).press('Space')
  await page.getByRole('dialog').getByRole('button', { name: '确认关闭' }).click()
  await expect(page.getByText('已停止', { exact: true })).toBeVisible()
  await page.getByRole('menuitem', { name: '账号管理', exact: true }).click()
  await expect(page).toHaveURL(/#\/admin$/)
})

test('新建应用与一次性密钥清理、编辑、停用和重新生成', async ({ page }, info) => {
  await mock(page)
  await page.goto('/#/admin/integration')
  await page.getByRole('button', { name: '新建应用' }).click()
  const form = page.getByRole('dialog', { name: '新建应用' })
  await expect(form.getByLabel('授权账号')).toHaveCount(0)
  await expect(form).not.toContainText('完整临床文件可能包含患者资料')
  await form.getByRole('button', { name: '创建应用' }).click()
  await expect(page.locator('.el-message--error')).toContainText('应用名称')
  await form.getByLabel('应用名称').fill('数据平台')
  await form.getByRole('button', { name: '创建应用' }).click()
  const secret = page.getByRole('dialog', { name: '保存应用 Token' })
  await expect(secret.getByRole('textbox', { name: '应用 Token', exact: true })).toHaveValue('fixture-secret-created')
  await expect(secret).toContainText('仅显示一次')
  await page.screenshot({ path: info.outputPath('integration-token-once.png'), animations: 'disabled' })
  await secret.getByRole('button', { name: '已妥善保存' }).click()
  await expect(page.getByRole('textbox', { name: '应用 Token', exact: true })).toHaveCount(0)
  expect(await page.evaluate(() => JSON.stringify({ ...localStorage, ...sessionStorage }))).not.toContain('fixture-secret')
  const row = page.getByRole('row').filter({ hasText: '科研平台' })
  await row.getByRole('button', { name: '编辑', exact: true }).click()
  await page.getByRole('dialog').getByLabel('应用名称').fill('院内平台')
  await page.getByRole('dialog').getByRole('button', { name: '保存修改' }).click()
  await expect(page.getByRole('row').filter({ hasText: '院内平台' }).first()).toBeVisible()
  await page.getByRole('row').filter({ hasText: '院内平台' }).first().getByRole('button', { name: '停用', exact: true }).click()
  await page.getByRole('dialog').getByRole('button', { name: '确认停用' }).click()
  await expect(page.getByRole('row').filter({ hasText: '院内平台' }).first().getByRole('button', { name: '启用', exact: true })).toBeVisible()
  await page.getByRole('row').filter({ hasText: '院内平台' }).first().getByRole('button', { name: '重新生成 Token' }).click()
  await page.screenshot({ path: info.outputPath('integration-rotate-confirm.png'), animations: 'disabled' })
  await page.getByRole('dialog').getByRole('button', { name: '确认重新生成' }).click()
  await expect(page.getByRole('dialog').getByRole('textbox', { name: '应用 Token', exact: true })).toHaveValue('fixture-secret-rotated')
  await page.getByRole('dialog').getByRole('button', { name: '关闭', exact: true }).click()
  await expect(page.getByRole('textbox', { name: '应用 Token', exact: true })).toHaveCount(0)
})

test('启动失败与窄视口保持操作可达', async ({ page }, info) => {
  await mock(page)
  await page.route('**/api/admin/integration/config', r => r.fulfill({ json: { enabled: true, status: 'error', addresses: [], error: 'port_in_use' } }))
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#/admin')
  await page.getByRole('menuitem', { name: '三方对接管理', exact: true }).click()
  await expect(page.getByText('启动失败', { exact: true })).toBeVisible()
  await expect(page.getByText('接口启动失败，请检查端口占用后重试。')).toBeVisible()
  await expect(page.getByText('port_in_use')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '新建应用' })).toBeInViewport()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  const navigation = page.getByRole('navigation', { name: '管理后台导航' })
  const navBox = (await navigation.boundingBox())!
  const labelBox = (await navigation.getByRole('menuitem', { name: '三方对接管理' }).locator('span').boundingBox())!
  expect(labelBox.x + labelBox.width).toBeLessThanOrEqual(navBox.x + navBox.width)
  await page.screenshot({ path: info.outputPath('integration-narrow-error.png'), animations: 'disabled' })
  await page.getByRole('button', { name: '新建应用' }).click()
  await expect(page.getByRole('dialog').getByRole('button', { name: '创建应用' })).toBeInViewport()
  await page.screenshot({ path: info.outputPath('integration-narrow-form.png'), animations: 'disabled' })
})

test('证书配置失败时提示管理员检查证书', async ({ page }) => {
  await mock(page)
  await page.route('**/api/admin/integration/config', route => route.fulfill({
    json: { enabled: true, status: 'error', addresses: [], error: 'tls_unavailable' },
  }))
  await page.goto('/#/admin/integration')
  await expect(page.getByRole('alert').filter({ hasText: '请联系管理员检查 HTTPS 证书和私钥' })).toBeVisible()
  await expect(page.getByRole('button', { name: '重试启动' })).toHaveCount(0)
})

test('请求结果未知时顶部提示并阻止重复生成密钥', async ({ page }, info) => {
  await mock(page)
  let rotations = 0
  await page.route('**/api/admin/integration/clients/*/rotate', async r => { rotations++; await r.abort() })
  await page.goto('/#/admin/integration')
  await page.getByRole('button', { name: '重新生成 Token' }).click()
  await page.getByRole('dialog').getByRole('button', { name: '确认重新生成' }).click()
  await expect(page.locator('.el-message--warning')).toContainText('结果未确认')
  await expect(page.getByRole('dialog').getByRole('button', { name: '确认重新生成' })).toBeDisabled()
  expect(rotations).toBe(1)
  await page.screenshot({ path: info.outputPath('integration-uncertain.png'), animations: 'disabled' })
})

test('医生不能通过深链接进入三方对接管理', async ({ page }) => {
  await mock(page)
  await page.route('**/api/auth/me', r => r.fulfill({ json: { ...admin, role: 'doctor' } }))
  await page.goto('/#/admin/integration')
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
  await expect(page.getByRole('heading', { name: '三方对接管理' })).toHaveCount(0)
})

test('配置和应用读取失败时顶部提示，重新打开后恢复', async ({ page }, info) => {
  await mock(page)
  await page.route('**/api/system/controls/disk', route => route.fulfill({ json: { available_bytes: 800, used_bytes: 200, total_bytes: 1000 } }))
  let failed = true
  await page.route('**/api/admin/integration/config', r => {
    if (failed || r.request().method() === 'PUT') return r.fulfill({ status: 503, json: { detail: 'private-server-error' } })
    return r.fulfill({ json: { enabled: false, status: 'stopped', addresses: [], error: null } })
  })
  await page.route('**/api/admin/integration/clients', r => failed ? r.fulfill({ status: 503 }) : r.fulfill({ json: [] }))
  await page.goto('/#/admin/integration')
  await expect(page.getByText('接口状态暂时无法读取，请重新打开三方对接管理。')).toBeVisible()
  await expect(page.getByText('应用列表暂时无法读取，请重新打开三方对接管理。')).toBeVisible()
  await expect(page.getByRole('switch')).toBeDisabled()
  await expect(page.getByText('暂无数据', { exact: true })).toHaveCount(0)
  await page.screenshot({ path: info.outputPath('integration-read-error.png'), animations: 'disabled' })
  failed = false
  await expect(page.getByRole('button', { name: '刷新检查' })).toHaveCount(0)
  await page.reload()
  await expect(page.getByText('已停止', { exact: true })).toBeVisible()
  await expect(page.getByText('暂无数据', { exact: true })).toBeVisible()
  await page.getByRole('switch').press('Space')
  await expect(page.locator('.el-message--warning').filter({ hasText: '开启接口结果未确认' })).toBeVisible()
  await expect(page.getByRole('switch')).not.toBeChecked()
  await expect(page.getByText('private-server-error')).toHaveCount(0)
})

test('创建结果未知不重复提交，重新进入页面不保留完整密钥', async ({ page }) => {
  await mock(page)
  let creates = 0
  await page.route('**/api/admin/integration/clients', async r => {
    if (r.request().method() === 'POST') { creates++; await r.abort(); return }
    await r.fulfill({ json: [initial] })
  })
  await page.goto('/#/admin/integration')
  await page.getByRole('button', { name: '新建应用' }).click()
  let dialog = page.getByRole('dialog')
  await dialog.getByLabel('应用名称').fill('临床平台')
  await dialog.getByRole('button', { name: '创建应用' }).click()
  await expect(page.locator('.el-message--warning')).toContainText('结果未确认')
  await expect(dialog.getByRole('button', { name: '创建应用' })).toBeDisabled()
  expect(creates).toBe(1)
  await dialog.getByRole('button', { name: '取消' }).click()
  await page.getByRole('button', { name: '重新生成 Token' }).click()
  await page.getByRole('dialog').getByRole('button', { name: '确认重新生成' }).click()
  dialog = page.getByRole('dialog', { name: '保存应用 Token' })
  await expect(dialog.getByRole('textbox', { name: '应用 Token', exact: true })).toBeVisible()
  await page.goto('/#/admin')
  await expect(page.getByRole('region', { name: '账号列表', exact: true })).toBeVisible()
  await page.goto('/#/admin/integration')
  await expect(page.getByRole('heading', { name: '三方对接管理', exact: true })).toBeVisible()
  await expect(page.getByRole('textbox', { name: '应用 Token', exact: true })).toHaveCount(0)
})

test('三方页面不加载账号，创建和编辑请求不携带账号字段', async ({ page }, info) => {
  await mock(page)
  const accountRequests: string[] = []
  page.on('request', r => { if (r.url().endsWith('/api/admin/users')) accountRequests.push(r.url()) })
  await page.goto('/#/admin/integration')
  await expect(page.getByRole('button', { name: '新建应用' })).toBeEnabled()
  expect(accountRequests).toHaveLength(0)
  await expect(page.getByRole('columnheader', { name: '授权账号' })).toHaveCount(0)
  await page.getByRole('button', { name: '新建应用' }).click()
  let dialog = page.getByRole('dialog')
  await expect(dialog.getByLabel('授权账号')).toHaveCount(0)
  await dialog.getByLabel('应用名称').fill('全局读取应用')
  await page.screenshot({ path: info.outputPath('integration-global-form.png'), animations: 'disabled' })
  const created = page.waitForRequest(r => r.url().endsWith('/api/admin/integration/clients') && r.method() === 'POST')
  await dialog.getByRole('button', { name: '创建应用' }).click()
  expect((await created).postDataJSON()).toEqual({ name: '全局读取应用', expires_at: null })
  await page.getByRole('dialog').getByRole('button', { name: '已妥善保存' }).click()
  await page.getByRole('row').filter({ hasText: '科研平台' }).getByRole('button', { name: '编辑', exact: true }).click()
  dialog = page.getByRole('dialog')
  const edited = page.waitForRequest(r => r.url().endsWith('/api/admin/integration/clients/4') && r.method() === 'PUT')
  await dialog.getByLabel('应用名称').fill('全局读取改名')
  await dialog.getByRole('button', { name: '保存修改' }).click()
  expect((await edited).postDataJSON()).toEqual({ name: '全局读取改名', expires_at: null })
  expect(accountRequests).toHaveLength(0)
})

test('帮助提供鉴权和完整调用示例，可复制且不混入实际密钥', async ({ page }, info) => {
  await mock(page)
  await page.context().grantPermissions(['clipboard-read', 'clipboard-write'])
  await page.goto('/#/admin/integration')
  const help = page.getByRole('button', { name: '三方接口调用帮助' })
  await help.focus()
  await page.keyboard.press('Enter')
  const dialog = page.getByRole('dialog', { name: '三方接口调用帮助' })
  await expect(dialog).toBeVisible()
  await expect(dialog).toContainText('Authorization: Bearer <TOKEN>')
  await expect(dialog).toContainText('examination_code')
  await expect(dialog).toContainText('/files')
  await expect(dialog).not.toContainText('/examinations')
  await expect(dialog).not.toContainText('Idempotency-Key')
  await expect(dialog).toContainText('X-Checksum-SHA256')
  await expect(dialog).toContainText('Java 调用示例')
  for (const format of ['Word', 'PDF']) {
    const downloaded = page.waitForEvent('download')
    await dialog.getByRole('button', { name: `导出 ${format}` }).click()
    expect((await downloaded).suggestedFilename()).toBe(`eeg-integration-v1.${format === 'Word' ? 'docx' : 'pdf'}`)
  }
  for (const code of ['401', '404', '409', '429']) await expect(dialog).toContainText(code)
  await expect(dialog).toContainText('过期')
  await page.screenshot({ path: info.outputPath('integration-help-desktop.png'), animations: 'disabled' })
  await dialog.getByRole('button', { name: '复制 Python 示例' }).click()
  const example = await page.evaluate(() => navigator.clipboard.readText())
  expect(example).toContain('YOUR_TOKEN')
  expect(example).toContain('/files?')
  expect(example).not.toContain('uuid')
  expect(example).not.toContain('fixture-secret')
  writeFileSync(info.outputPath('integration-example.py'), example)
  execFileSync('python3', ['-c', 'import ast, sys; ast.parse(sys.stdin.read())'], { input: example })
  await page.screenshot({ path: info.outputPath('integration-help-example.png'), animations: 'disabled' })
  await dialog.getByRole('button', { name: '复制 Java 示例' }).click()
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain('public class DownloadEeg')
  await page.keyboard.press('Escape')
  await expect(dialog).toHaveCount(0)
  await expect(help).toBeFocused()
  await page.getByRole('switch').press('Space')
  await expect(page.getByText('运行中', { exact: true })).toBeVisible()
  await help.click()
  await expect(page.getByRole('dialog')).toContainText('https://192.168.1.10:8765/integration/v1')
})

test('窄视口帮助可阅读滚动且关闭操作可达', async ({ page }, info) => {
  await mock(page)
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#/admin/integration')
  await page.getByRole('button', { name: '三方接口调用帮助' }).click()
  const dialog = page.getByRole('dialog', { name: '三方接口调用帮助' })
  await expect(dialog.getByRole('button', { name: '关闭帮助' })).toBeInViewport()
  const bounds = (await dialog.boundingBox())!
  expect(bounds.x).toBeGreaterThanOrEqual(0)
  expect(bounds.width).toBeLessThanOrEqual(390)
  await page.screenshot({ path: info.outputPath('integration-help-narrow.png'), animations: 'disabled' })
  await dialog.getByRole('heading', { name: 'Python 调用示例' }).scrollIntoViewIfNeeded()
  await page.screenshot({ path: info.outputPath('integration-help-narrow-example.png'), animations: 'disabled' })
  await dialog.getByRole('heading', { name: '常见情况' }).scrollIntoViewIfNeeded()
  await expect(dialog.getByRole('heading', { name: '常见情况' })).toBeInViewport()
  await expect(dialog.getByRole('heading', { name: '三方接口调用帮助', exact: true })).toBeInViewport()
  await expect(dialog.getByRole('button', { name: '关闭帮助' })).toBeInViewport()
  await page.screenshot({ path: info.outputPath('integration-help-narrow-errors.png'), animations: 'disabled' })
  await dialog.getByRole('button', { name: '关闭帮助' }).click()
  await expect(dialog).toHaveCount(0)
})


test('接口说明加载失败后可重新打开，文档导出失败保留帮助', async ({ page }) => {
  await mock(page)
  let fail = true
  await page.route('**/api/admin/integration/documentation', r => fail
    ? r.fulfill({ status: 503, json: { detail: 'unavailable' } })
    : r.fulfill({ json: documentation }))
  await page.goto('/#/admin/integration')
  await page.getByRole('button', { name: '三方接口调用帮助' }).click()
  const dialog = page.getByRole('dialog', { name: '三方接口调用帮助' })
  await expect(page.locator('.el-message--error').filter({ hasText: '接口说明暂时无法读取' })).toBeVisible()
  await expect(dialog).toHaveCount(0)
  await expect(page.getByRole('button', { name: '重试', exact: true })).toHaveCount(0)
  fail = false
  await page.getByRole('button', { name: '三方接口调用帮助' }).click()
  await expect(dialog).toContainText('获取 EDF/BDF 文件')
  await page.route('**/api/admin/integration/documentation/file?format=*', r => r.fulfill({ status: 503 }))
  await dialog.getByRole('button', { name: '导出 Word' }).click()
  await expect(page.locator('.el-message--error').filter({ hasText: '文档导出失败，请重试' })).toBeVisible()
  await expect(dialog.getByRole('button', { name: '关闭帮助' })).toBeEnabled()
})
