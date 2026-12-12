import { test, expect, type Page } from '@playwright/test'

const admin = { id: 1, username: 'admin', role: 'admin', must_change_password: false, advanced_access: true }
const count = 121
async function mock(page: Page) {
  const patients = Array.from({ length: count }, (_, i) => ({ id: `P${i + 1}`, name: `分页患者${i + 1}`, display_name: `分页患者${i + 1}`, birth_date: '1990-01-01', sex: 'male', disease_type: '待评估', created_at: 1793923200, last_assessment_at: null }))
  const records = patients.map((p, i) => ({ id: i + 1, patient_id: p.id, patient_name: p.name, eeg_number: `RECORD-${i + 1}`, recorded_at: 1793923200, ended_at: 1793923260, duration_seconds: 60, sample_rate: 500, channel_count: 32, filename: `record-${i + 1}.eegrecord.zip`, size_bytes: 1024, device_name: 'AB-32', available: false }))
  await page.route('**/api/auth/me', r => r.fulfill({ json: admin }))
  await page.route('**/api/settings/acquisition-box', r => r.fulfill({ json: { paired_device_id: null } }))
  await page.route('**/api/system/controls/disk', r => r.fulfill({ json: { total_bytes: 100, used_bytes: 50, available_bytes: 50 } }))
  await page.route('**/api/admin/messages?*', r => r.fulfill({ json: { items: [], total: 0, unread: 0 } }))
  await page.route('**/api/acquisition/sessions/active', r => r.fulfill({ json: null }))
  await page.route('**/api/acquisition/sessions/exit-status', r => r.fulfill({ json: { active: false } }))
  await page.route('**/api/settings/bandpass-presets', r => r.fulfill({ json: [] }))
  for (const [path, matchingItems] of [
    ['patients', () => patients],
    ['patients/records', (keyword: string) => records.filter(record =>
      [record.eeg_number, record.patient_name].some(value => value.includes(keyword)))],
  ] as const) {
    await page.route(`**/api/${path}?*`, r => {
      const url = new URL(r.request().url())
      const current = Number(url.searchParams.get('page')), size = Number(url.searchParams.get('page_size'))
      const items = matchingItems(url.searchParams.get('keyword') ?? '')
      return r.fulfill({ json: { items: items.slice((current - 1) * size, current * size), total: items.length, page: current, page_size: size } })
    })
  }
  await page.route('**/api/admin/users', r => r.fulfill({ json: Array.from({ length: count }, (_, i) => ({ id: i + 1, username: `account${i + 1}`, active: true, role: i ? 'doctor' : 'admin' })) }))
  await page.route('**/api/admin/integration/config', r => r.fulfill({ json: { enabled: false, status: 'stopped', addresses: [], error: null } }))
  await page.route('**/api/admin/integration/clients', r => r.fulfill({ json: Array.from({ length: count }, (_, i) => ({ id: i + 1, name: `应用${i + 1}`, token_hint: 'eeg_…demo', active: true, created_at: 1793923200, last_used_at: null, expires_at: null })) }))
  return { patients }
}

for (const width of [1440, 360]) for (const [section, path] of [
  ['数据采集', '/#/workstation/patients'], ['数据管理', '/#/workstation/data-management'], ['账号管理', '/#/admin'], ['三方对接管理', '/#/admin'],
] as const) {
  test(`${section} ${width}px完整组合分页切换条数与跳页`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: 1000 })
    await mock(page)
    await page.goto(path)
    if (section === '三方对接管理') {
      await page.getByRole('menuitem', { name: section, exact: true }).click()
      await expect(page).toHaveURL(/#\/admin\/integration$/)
    }
    const pagination = page.locator('.el-pagination')
    if (section === '数据采集') {
      await expect(page.getByRole('region', { name: '患者列表' }).getByText('共 121 项数据', { exact: true })).toBeVisible()
    } else {
      await expect(pagination.locator('.el-pagination__total')).toHaveText('共 121 条')
    }
    const sizes = pagination.locator('.el-pagination__sizes')
    await expect(sizes).toBeVisible()
    await expect(sizes.locator('.el-select__selected-item').filter({ hasText: '20条/页' })).toHaveCSS('font-size', '14px')
    await expect(pagination.locator('.el-pagination__jump')).toBeVisible()
    const rows = page.locator('.el-table__body tr')
    await expect(rows).toHaveCount(20)
    await pagination.getByRole('button', { name: '下一页', exact: true }).click()
    await expect(pagination.getByLabel('第 2 页', { exact: true })).toHaveAttribute('aria-current', 'true')
    await sizes.locator('.el-select__wrapper').click()
    await page.getByRole('option', { name: /^10\s*条\/页$/ }).click()
    await expect(rows).toHaveCount(10)
    await expect(pagination.getByLabel('第 1 页', { exact: true })).toHaveAttribute('aria-current', 'true')
    await pagination.getByRole('button', { name: '下一页', exact: true }).click()
    await expect(pagination.getByLabel('第 2 页', { exact: true })).toHaveAttribute('aria-current', 'true')
    if (section === '数据采集' || section === '数据管理') await expect(rows.first().locator('.table-index')).toHaveText('11')
    if (section === '账号管理') await expect(rows.first().getByRole('cell', { name: 'account11', exact: true })).toBeVisible()
    if (section === '三方对接管理') await expect(rows.first().getByRole('cell', { name: '应用11', exact: true })).toBeVisible()
    await sizes.locator('.el-select__wrapper').click()
    await page.getByRole('option', { name: /50\s*条\/页/ }).click()
    await expect(rows).toHaveCount(50)
    await expect(pagination.getByLabel('第 1 页', { exact: true })).toHaveAttribute('aria-current', 'true')
    const jump = pagination.locator('.el-pagination__jump input')
    await jump.fill('3')
    await jump.press('Enter')
    await expect(pagination.getByLabel('第 3 页', { exact: true })).toHaveAttribute('aria-current', 'true')
    await expect(rows).toHaveCount(21)
    if (section === '数据采集' || section === '数据管理') await expect(rows.first().locator('.table-index')).toHaveText('101')
    if (section === '账号管理') await expect(rows.first().getByRole('cell', { name: 'account101', exact: true })).toBeVisible()
    if (section === '三方对接管理') await expect(rows.first().getByRole('cell', { name: '应用101', exact: true })).toBeVisible()
    await pagination.scrollIntoViewIfNeeded()
    await expect(sizes).toBeInViewport()
    await expect(jump).toBeInViewport()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({ path: info.outputPath(`${section}-${width}.png`), animations: 'disabled' })
  })
}

test('检查列表切换100条保留已应用筛选且只请求一次', async ({ page }) => {
  await mock(page)
  const requests: URL[] = []
  page.on('request', request => { if (request.url().includes('/api/patients/records?')) requests.push(new URL(request.url())) })
  await page.goto('/#/workstation/data-management')
  const search = page.getByRole('searchbox', { name: '检查号或患者姓名', exact: true })
  await search.fill('RECORD-')
  await expect.poll(() => requests.at(-1)?.searchParams.get('keyword')).toBe('RECORD-')
  await expect(page.locator('.el-table__body tr')).toHaveCount(20)
  await page.locator('.el-pagination').getByRole('button', { name: '下一页', exact: true }).click()
  await expect(page.locator('.el-pagination').getByLabel('第 2 页', { exact: true })).toHaveAttribute('aria-current', 'true')
  await expect(page.getByRole('cell', { name: 'RECORD-21', exact: true })).toBeVisible()
  const before = requests.length
  await page.locator('.el-pagination__sizes .el-select__wrapper').click()
  await page.getByRole('option', { name: /100\s*条\/页/ }).click()
  await expect(page.locator('.el-table__body tr')).toHaveCount(100)
  expect(requests.length).toBe(before + 1)
  expect(requests.at(-1)?.searchParams.get('page')).toBe('1')
  expect(requests.at(-1)?.searchParams.get('page_size')).toBe('100')
  expect(requests.at(-1)?.searchParams.get('keyword')).toBe('RECORD-')
})

test('患者每页50条删除最后一页全部患者后回退到有效末页并保留条数', async ({ page }) => {
  const { patients } = await mock(page)
  await page.route('**/api/patients/delete', r => {
    const ids = r.request().postDataJSON().ids as string[]
    for (let i = patients.length - 1; i >= 0; i--) if (ids.includes(patients[i]!.id)) patients.splice(i, 1)
    return r.fulfill({ status: 204 })
  })
  await page.goto('/#/workstation/patients')
  await page.locator('.el-pagination__sizes .el-select__wrapper').click()
  await page.getByRole('option', { name: /50\s*条\/页/ }).click()
  const jump = page.locator('.el-pagination__jump input')
  await jump.fill('3')
  await jump.press('Enter')
  await expect(page.locator('.el-table__body tr')).toHaveCount(21)
  await page.getByRole('checkbox', { name: '选择本页全部患者', exact: true }).locator('..').click()
  await page.getByRole('button', { name: '删除患者', exact: true }).click()
  await page.getByRole('dialog', { name: '删除患者', exact: true }).getByRole('button', { name: '删除', exact: true }).click()
  await expect(page.getByRole('dialog', { name: '删除患者', exact: true })).toHaveCount(0)
  await expect(page.locator('.el-table__body tr')).toHaveCount(50)
  await expect(page.locator('.el-pagination').getByLabel('第 2 页', { exact: true })).toHaveAttribute('aria-current', 'true')
  await expect(page.locator('.el-table__body tr').first().locator('.table-index')).toHaveText('51')
  await expect(page.locator('.el-pagination__sizes')).toContainText('50条/页')
})

test('患者第7页切换每页100条同步回第一页且只请求一次', async ({ page }) => {
  await mock(page)
  const requests: URL[] = []
  page.on('request', request => { if (/\/api\/patients\?/.test(request.url())) requests.push(new URL(request.url())) })
  await page.goto('/#/workstation/patients')
  const pagination = page.locator('.el-pagination')
  const jump = pagination.locator('.el-pagination__jump input')
  await jump.fill('7')
  await jump.press('Enter')
  await expect(pagination.getByLabel('第 7 页', { exact: true })).toHaveAttribute('aria-current', 'true')
  const before = requests.length
  await pagination.locator('.el-pagination__sizes .el-select__wrapper').click()
  await page.getByRole('option', { name: /100\s*条\/页/ }).click()
  await expect(page.locator('.el-table__body tr')).toHaveCount(100)
  await expect(pagination.getByLabel('第 1 页', { exact: true })).toHaveAttribute('aria-current', 'true')
  expect(requests.length).toBe(before + 1)
  expect(requests.at(-1)?.searchParams.get('page')).toBe('1')
})
