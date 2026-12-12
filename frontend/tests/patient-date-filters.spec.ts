import { expect, test, type Page } from '@playwright/test'
import type { PatientPage } from '../src/types/patients'

async function open(page: Page) {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/#\/workstation\/patients$/)
}
const beijingDay = (seconds: number) => new Date(seconds * 1000 + 8 * 3600_000).toISOString().slice(0, 10)

test('患者表格按顺序显示，完整显示出生日期并保留分页序号', async ({ page }, info) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await page.route('**/api/patients?*', route => {
    const query = new URL(route.request().url()).searchParams
    const current = Number(query.get('page') || 1)
    const size = Number(query.get('page_size') || 20)
    const offset = (current - 1) * size
    const items = Array.from({ length: Math.min(size, 21 - offset) }, (_, i) => ({
      id: `p${offset + i}`, patient_code: `20261106${String(offset + i + 1).padStart(4, '0')}`,
      name: i === 0 ? '研究测试脑电患者' : `测试患者${i + 1}`, birth_date: '2000-08-28', sex: 'unknown',
      disease_type: i === 0 ? '需要完整阅读的较长疾病类型名称，保留原始档案内容' : '',
      created_at: 1793923200, last_assessment_at: i === 0 ? 1793926800 : null,
    }))
    return route.fulfill({ json: { items, total: 21, page: current, page_size: size } })
  })
  await open(page)
  const list = page.getByRole('region', { name: '患者列表', exact: true })
  await expect(list.getByRole('columnheader')).toHaveText(['', '序号', '姓名', 'ID', '出生日期', '性别', '疾病类型', '建档时间', '操作'])
  await expect(list.getByText('共 21 项数据', { exact: true })).toBeVisible()
  const firstRow = list.locator('.el-table__body tr').first()
  const birthDate = firstRow.getByRole('cell', { name: '2000-08-28', exact: true }).locator('.cell')
  const birthDateColumnWidth = 116
  await expect(birthDate).toHaveCSS('width', `${birthDateColumnWidth}px`)
  const dateWidth = await birthDate.evaluate(cell => {
    const text = document.createRange()
    text.selectNodeContents(cell)
    const { paddingLeft, paddingRight } = getComputedStyle(cell)
    return Math.ceil(text.getBoundingClientRect().width + parseFloat(paddingLeft) + parseFloat(paddingRight))
  })
  expect(dateWidth).toBeLessThanOrEqual(birthDateColumnWidth)
  const columns = firstRow.locator('td')
  const columnWidths = () => columns.evaluateAll(cells => cells.map(cell => cell.getBoundingClientRect().width))
  const desktopWidths = await columnWidths()
  for (const value of ['202611060001', '未说明', '2026-11-06 08:00']) {
    const cell = firstRow.getByRole('cell', { name: value, exact: true }).locator('.cell')
    expect(await cell.evaluate(element => element.scrollWidth <= element.clientWidth), value).toBe(true)
  }
  const name = firstRow.getByRole('button', { name: '查看患者 研究测试脑电患者' }).locator('span')
  expect(await name.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true)
  await page.setViewportSize({ width: 1920, height: 900 })
  await expect.poll(async () => (await columnWidths())[2]).toBeGreaterThan(desktopWidths[2]!)
  const wideWidths = await columnWidths()
  for (const index of [3, 6, 7]) expect(wideWidths[index]).toBeGreaterThan(desktopWidths[index]!)
  for (const index of [4, 5, 8]) expect(wideWidths[index]).toBe(desktopWidths[index])
  await page.setViewportSize({ width: 1600, height: 900 })
  const firstIndex = firstRow.locator('td').nth(1)
  await expect(firstIndex).toHaveText('1')
  await expect(firstRow).toContainText('2026-11-06 08:00')
  await list.screenshot({ path: info.outputPath('patient-columns.png'), animations: 'disabled' })
  await list.getByLabel('第 2 页', { exact: true }).click()
  await expect(firstIndex).toHaveText('21')
  await list.getByText('20条/页', { exact: true }).click()
  await page.getByRole('option', { name: '10条/页', exact: true }).click()
  await expect(firstIndex).toHaveText('1')
  const jump = list.locator('.el-pagination__jump input')
  await jump.fill('3')
  await jump.press('Enter')
  await expect(firstIndex).toHaveText('21')
})

test('患者接口支持建档日期、评估日期和关键词组合筛选', async ({ page }) => {
  await open(page)
  const keyword = '记录管理测试'
  const baseline = await page.request.get('/api/patients', { params: { keyword } })
  await expect(baseline).toBeOK()
  const data: PatientPage = await baseline.json()
  expect(data.items).toHaveLength(1)
  const patient = data.items[0]!
  expect(patient.last_assessment_at).toEqual(expect.any(Number))
  const created = beijingDay(patient.created_at)
  const assessment = beijingDay(patient.last_assessment_at!)
  const filters = {
    keyword, created_from: created, created_to: created,
    assessment_from: assessment, assessment_to: assessment,
  }
  const matching = await page.request.get('/api/patients', { params: filters })
  await expect(matching).toBeOK()
  const results: PatientPage = await matching.json()
  expect(results.items.map(item => item.id)).toEqual([patient.id])
  for (const params of [
    { ...filters, keyword: '不存在的患者' },
    { ...filters, created_from: '2000-01-01', created_to: '2000-01-01' },
    { ...filters, assessment_from: '2000-01-01', assessment_to: '2000-01-01' },
  ]) {
    const response = await page.request.get('/api/patients', { params })
    await expect(response).toBeOK()
    expect((await response.json()).items).toEqual([])
  }
})

test('患者接口拒绝非法日期与逆序日期', async ({ page }) => {
  await open(page)
  const invalidDate = await page.request.get('/api/patients', { params: { created_from: '2026-02-31' } })
  expect(invalidDate.status()).toBe(422)
  const reversedDates = await page.request.get('/api/patients', {
    params: { created_from: '2026-11-06', created_to: '2026-11-05' },
  })
  expect(reversedDates.status()).toBe(422)
})

for (const width of [1920, 1440, 800, 360]) {
  test(`${width}px患者搜索与工具栏可达，表格保留内部滚动区域`, async ({ page }, info) => {
    await page.setViewportSize({ width, height: width === 1920 ? 1080 : 900 })
    await open(page)
    const list = page.getByRole('region', { name: '患者列表', exact: true })
    const input = list.getByRole('searchbox', { name: '搜索姓名或患者 ID', exact: true })
    await input.scrollIntoViewIfNeeded()
    await expect(input).toBeInViewport()
    const createButton = list.getByRole('button', { name: '新建患者', exact: true })
    await expect(createButton).toBeInViewport({ ratio: 1 })
    await expect(list.getByRole('button', { name: '删除患者', exact: true })).toBeInViewport({ ratio: 1 })
    await expect(page.getByRole('banner').locator('time')).toBeInViewport({ ratio: 1 })
    const card = await list.boundingBox()
    const buttonBox = await createButton.boundingBox()
    expect(buttonBox!.y + buttonBox!.height).toBeLessThanOrEqual(card!.y + card!.height)
    await expect(list).toHaveCSS('padding', '0px')
    await expect.poll(async () => (await list.locator('.patient-table .app-table__body').boundingBox())?.height ?? 0).toBeGreaterThan(100)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    const parameters = page.getByRole('region', { name: '采集参数设置' })
    await expect(page.getByRole('navigation', { name: '工作站导航' }).getByRole('button', { name: '设置', exact: true })).toHaveCount(0)
    await expect(parameters.getByRole('heading', { name: '采集参数', exact: true })).toBeVisible()
    await expect(parameters.getByRole('combobox', { name: '信号来源', exact: true })).toHaveCount(0)
    const actions = parameters.locator('.parameter-actions')
    await expect(actions.getByRole('button', { name: '开始采集' })).toBeVisible()
    await expect(actions.getByRole('button', { name: '阻抗检测' })).toBeVisible()
    await expect(list.locator('.patient-search .el-input__prefix .app-icon')).toBeVisible()
    const sampleRate = parameters.getByRole('combobox', { name: '采样频率', exact: true })
      .locator('xpath=ancestor::div[contains(@class, "el-select__wrapper")]')
    const lowCutoff = parameters.getByRole('spinbutton', { name: '低截止频率' }).locator('..')
    const controls = [(await sampleRate.boundingBox())!, (await lowCutoff.boundingBox())!]
    expect(controls[0].x).toBe(controls[1].x)
    for (const control of controls) {
      expect(control.height).toBe(40)
      if (width >= 800) expect(control.width).toBe(160)
      else expect(control.width).toBeLessThanOrEqual(160)
    }
    await expect(sampleRate).toHaveCSS('border-radius', '10px')
    expect(await parameters.evaluate(el => getComputedStyle(el, '::before').backgroundImage)).toContain('acquisition-parameter-logo-4x.png')
    const parametersBox = (await parameters.boundingBox())!
    if (width >= 800) expect(parametersBox.width).toBe(300)
    else expect(parametersBox.width).toBeLessThanOrEqual(300)
    if (width === 1920) {
      const workspace = page.getByRole('main', { name: '数据采集' })
      const workspaceBox = (await workspace.boundingBox())!
      expect(card!.x - workspaceBox.x).toBe(24)
      expect(parametersBox.y - workspaceBox.y).toBe(24)
      expect(parametersBox.x - card!.x - card!.width).toBe(24)
      expect(controls[0].x - parametersBox.x).toBe(124)
      expect(controls[0].y - parametersBox.y).toBe(76)
      const startButton = (await actions.getByRole('button', { name: '开始采集' }).boundingBox())!
      expect(startButton.x + startButton.width).toBe(controls[0].x + controls[0].width)
      await expect(list.getByRole('columnheader', { name: '序号' })).toHaveCSS('background-color', 'rgb(245, 246, 247)')
      await expect(list.getByRole('columnheader', { name: '序号' })).toHaveCSS('border-bottom-width', '0px')
      await expect(list.locator('td.el-table__cell').first()).toHaveCSS('height', '56px')
      const row = list.locator('.el-table__body tr').first()
      for (const [label, file] of [['编辑', 'patient-edit'], ['删除', 'patient-remove']]) {
        const action = row.getByRole('button', { name: label, exact: true })
        await expect(action).toHaveCSS('color', 'rgb(42, 110, 233)')
        await expect(action.locator('.app-icon')).toHaveCSS('mask-image', new RegExp(`/${file}\\.svg`))
      }
      await expect(actions.getByRole('button', { name: '阻抗检测' })).toBeInViewport({ ratio: 1 })
      await parameters.screenshot({ path: info.outputPath('acquisition-parameters.png'), animations: 'disabled' })
    }
    await page.screenshot({ path: info.outputPath(`patient-search-${width}.png`), animations: 'disabled' })
  })
}

test('关键词搜索清除选择，翻页保留关键词，修改关键词后回到第一页', async ({ page }) => {
  const requests: URLSearchParams[] = []
  await page.route('**/api/patients?*', route => {
    const query = new URL(route.request().url()).searchParams
    requests.push(query)
    const current = Number(query.get('page') || 1)
    return route.fulfill({ json: { items: [{ id: 'filter-test', name: '条件保留患者', birth_date: '1990-01-01',
      sex: 'unknown', disease_type: '', created_at: 1793923200, last_assessment_at: null }],
    total: 21, page: current, page_size: 20 } })
  })
  await open(page)
  const list = page.getByRole('region', { name: '患者列表', exact: true })
  const patient = list.getByRole('button', { name: '查看患者 条件保留患者' })
  const remove = list.getByRole('button', { name: '删除患者', exact: true })
  const search = list.getByRole('searchbox', { name: '搜索姓名或患者 ID' })
  await expect(list).toHaveAttribute('aria-busy', 'false')
  await patient.click()
  await expect(patient).toHaveAttribute('aria-pressed', 'true')
  await expect(remove).toBeEnabled()
  await expect(remove).toHaveText('删除患者（1）')
  await search.fill(' 条件 ')
  await expect.poll(() => requests.at(-1)?.get('keyword')).toBe('条件')
  await expect(patient).toHaveAttribute('aria-pressed', 'false')
  await expect(remove).toBeDisabled()

  await list.getByLabel('第 2 页', { exact: true }).click()
  const rowNumber = list.locator('.el-table__body tr').first().locator('td').nth(1)
  await expect(rowNumber).toHaveText('21')
  expect(requests.at(-1)?.get('keyword')).toBe('条件')

  await search.fill('保留')
  await expect.poll(() => requests.at(-1)?.get('keyword')).toBe('保留')
  expect(requests.at(-1)?.get('page')).toBe('1')
  await expect(rowNumber).toHaveText('1')
})
