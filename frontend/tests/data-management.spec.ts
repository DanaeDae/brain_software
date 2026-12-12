import { expect, test, type Page } from '@playwright/test'

async function open(page: Page) {
  await page.goto('/#/login')
  await page.getByLabel('账号', { exact: true }).fill('demo')
  await page.getByLabel('密码', { exact: true }).fill('Demo123456')
  await page.getByRole('button', { name: '登录工作站' }).click()
  await expect(page).toHaveURL(/workstation/)
  const patientTable = page.locator('.patient-table')
  await expect(patientTable.locator('td.el-table__cell').first()).toBeVisible()
  const tableStyle = await patientTable.evaluate(root => {
    const header = getComputedStyle(root.querySelector('th.el-table__cell')!)
    const headerWrapper = getComputedStyle(root.querySelector('.el-table__header-wrapper')!)
    const cell = getComputedStyle(root.querySelector('td.el-table__cell')!)
    const footer = getComputedStyle(root.querySelector('.app-table__footer')!)
    const action = getComputedStyle(root.querySelector('td.table-actions .el-button')!)
    return {
      headerColor: header.color, headerBackground: header.backgroundColor, headerBorder: header.borderBottomWidth,
      headerHeight: header.height, headerWeight: header.fontWeight, headerRadius: headerWrapper.borderTopLeftRadius,
      cellColor: cell.color, cellBackground: cell.backgroundColor, cellBorder: cell.borderBottomColor,
      cellHeight: cell.height, cellWeight: cell.fontWeight, actionWeight: action.fontWeight,
      footerBackground: footer.backgroundColor, footerPadding: footer.paddingLeft, footerWeight: footer.fontWeight,
    }
  })
  await page.getByRole('menuitem', { name: '数据管理', exact: true }).click()
  await expect(page.getByRole('region', { name: '历史检查', exact: true }).getByText('记录管理测试', { exact: true })).toBeVisible()
  return tableStyle
}

test('检查号、姓名和日期自动筛选，重置后恢复列表', async ({ page }, info) => {
  const acquisitionStyle = await open(page)
  const search = page.getByRole('search', { name: '历史检查筛选' })
  const table = page.getByRole('region', { name: '历史检查', exact: true })
  expect([
    acquisitionStyle.headerWeight, acquisitionStyle.cellWeight, acquisitionStyle.actionWeight, acquisitionStyle.footerWeight,
  ]).toEqual(['700', '700', '700', '700'])
  await expect(table.getByRole('checkbox', { name: '选择本页全部检查', exact: true }).locator('..')).toBeVisible()
  await expect(search.getByRole('button', { name: '删除记录', exact: true })).toBeDisabled()
  await expect(search.getByRole('button', { name: '导出', exact: true })).toBeDisabled()
  const header = table.locator('th.el-table__cell').first()
  await expect(header).toHaveCSS('color', acquisitionStyle.headerColor)
  await expect(header).toHaveCSS('background-color', acquisitionStyle.headerBackground)
  await expect(header).toHaveCSS('border-bottom-width', acquisitionStyle.headerBorder)
  await expect(header).toHaveCSS('height', acquisitionStyle.headerHeight)
  await expect(header).toHaveCSS('font-weight', '700')
  await expect(table.locator('.el-table__header-wrapper')).toHaveCSS('border-top-left-radius', acquisitionStyle.headerRadius)
  const cell = table.locator('td.el-table__cell').first()
  await expect(cell).toHaveCSS('color', acquisitionStyle.cellColor)
  await expect(cell).toHaveCSS('background-color', acquisitionStyle.cellBackground)
  await expect(cell).toHaveCSS('border-bottom-color', acquisitionStyle.cellBorder)
  await expect(cell).toHaveCSS('height', acquisitionStyle.cellHeight)
  await expect(cell).toHaveCSS('font-weight', '700')
  await expect(table.getByRole('button', { name: '回放', exact: true }).first()).toHaveCSS('font-weight', '700')
  await expect(table.locator('.app-table__footer')).toHaveCSS('background-color', acquisitionStyle.footerBackground)
  await expect(table.locator('.app-table__footer')).toHaveCSS('padding-left', acquisitionStyle.footerPadding)
  await expect(table.locator('.el-pagination__total')).toHaveCSS('font-weight', '700')
  await expect(table.locator('.el-pagination__jump')).toHaveCSS('font-weight', '700')
  await table.getByText('20条/页', { exact: true }).click()
  await expect(page.getByRole('option', { name: '20条/页', exact: true })).toHaveCSS('font-weight', '700')
  await page.keyboard.press('Escape')
  const keyword = search.getByRole('searchbox', { name: '检查号或患者姓名', exact: true })
  const numericFilter = page.waitForRequest(request =>
    new URL(request.url()).pathname === '/api/patients/records' && request.url().includes('123'),
  )
  await keyword.fill('123')
  await keyword.press('Enter')
  const numericParams = new URL((await numericFilter).url()).searchParams
  expect(numericParams.get('eeg_number')).toBe('123')
  expect(numericParams.has('keyword')).toBe(false)
  await expect(table.getByText('记录管理测试', { exact: true })).toBeVisible()
  await expect(table.getByRole('cell', { name: '配置快照测试', exact: true })).toHaveCount(0)
  await keyword.fill('配置快照测试')
  const snapshotRecord = table.getByRole('row').filter({ hasText: 'CONFIG-HISTORY-1' })
  await expect(snapshotRecord.getByRole('cell', { name: '配置快照测试', exact: true })).toBeVisible()
  await expect(table.getByText('记录管理测试', { exact: true })).toBeHidden()
  await search.getByLabel('开始日期', { exact: true }).fill('2000-01-01')
  await search.getByLabel('开始日期', { exact: true }).press('Tab')
  await search.getByLabel('结束日期', { exact: true }).fill('2000-01-02')
  await search.getByLabel('结束日期', { exact: true }).press('Tab')
  await expect(table.getByText('暂无搜索结果', { exact: true })).toBeVisible()
  await keyword.hover()
  await expect(search.locator('.el-input__clear')).toHaveCount(0)
  for (const label of ['开始日期', '结束日期']) {
    const field = search.getByLabel(label, { exact: true })
    await field.hover()
    await expect(search.locator('.clear-icon')).toHaveCount(0)
  }
  const reset = search.getByRole('button', { name: '重置', exact: true })
  await expect(reset).toHaveCSS('color', 'rgb(42, 110, 233)')
  await expect(reset).toHaveCSS('background-color', 'rgba(0, 0, 0, 0)')
  const resetIcon = reset.locator('.app-icon')
  const resetLabel = reset.getByText('重置', { exact: true })
  await expect(resetIcon).toBeVisible()
  await expect(resetIcon).toHaveCSS('width', '16px')
  await expect(resetLabel).toHaveCSS('font-size', '14px')
  await expect(resetLabel).toHaveCSS('font-weight', '700')
  await expect(resetLabel).toHaveCSS('line-height', '24px')
  await expect(resetLabel).toHaveCSS('margin-inline-start', '4px')
  await expect(resetLabel).toHaveCSS('text-decoration-line', 'none')
  await reset.click()
  await expect(keyword).toHaveValue('')
  await expect(search.getByLabel('开始日期', { exact: true })).toHaveValue('')
  await expect(search.getByLabel('结束日期', { exact: true })).toHaveValue('')
  await expect(table.getByText('记录管理测试', { exact: true })).toBeVisible()
  for (const name of ['详情', '删除', '导出']) await expect(table.getByRole('button', { name, exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '刷新', exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '指定日期', exact: true })).toHaveCount(0)
  expect((await search.boundingBox())!.y + (await search.boundingBox())!.height).toBeLessThanOrEqual((await table.boundingBox())!.y)
  await page.screenshot({ path: info.outputPath('data-management-desktop.png'), animations: 'disabled' })
  await page.mouse.move(0, 0)
  await page.screenshot({ path: info.outputPath('data-management-filter-reset.png'), animations: 'disabled',
    style: '.data-filter-inputs .filter-reset-button { outline: 2px solid #2a6ee9 !important; outline-offset: 3px; } .data-filter-inputs > :not(button), .data-records-actions { outline: 2px solid #87909c; }' })
  await page.setViewportSize({ width: 720, height: 900 })
  await expect(search.getByRole('button', { name: '导出', exact: true })).toBeInViewport()
  await expect(table.locator('.app-table__footer')).toBeInViewport()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.screenshot({ path: info.outputPath('data-management-narrow.png'), animations: 'disabled' })
})

test('公共日期范围和关键词输入等高，窄屏适配', async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await open(page)
  const search = page.getByRole('search', { name: '历史检查筛选' })
  const keywordFrame = search.getByLabel('检查号或患者姓名', { exact: true }).locator('..')
  for (const width of [1440, 720, 360]) {
    await page.setViewportSize({ width, height: 900 })
    const keywordBox = (await keywordFrame.boundingBox())!
    const range = search.getByRole('group', { name: '日期范围' })
    await expect(range).toHaveCSS('background-color', 'rgb(246, 246, 246)')
    await expect(range).toHaveCSS('height', width === 360 ? '80px' : '40px')
    if (width === 1440) {
      await expect(range).toHaveCSS('width', '440px')
      expect(keywordBox.width).toBe(231)
    }
    for (const label of ['开始日期', '结束日期']) {
      const input = search.getByLabel(label, { exact: true })
      await input.focus()
      await expect(range).toHaveCSS('box-shadow', /0px 0px 0px 2px/)
      await expect(input.locator('..')).toHaveCSS('box-shadow', 'none')
      const bounds = await input.evaluate(field => {
        const frame = field.parentElement!.getBoundingClientRect()
        const editor = field.closest('.el-date-editor')!.getBoundingClientRect()
        const toolbar = field.closest('.data-filters')!.getBoundingClientRect()
        return { height: frame.height, top: frame.y, bottom: frame.bottom, editorTop: editor.y, toolbarBottom: toolbar.bottom }
      })
      expect(bounds.height, label).toBe(keywordBox.height)
      expect(bounds.top, label).toBeCloseTo(bounds.editorTop, 1)
      expect(bounds.bottom, label).toBeLessThanOrEqual(bounds.toolbarBottom + 0.1)
      if (width === 1440) expect(bounds.top, label).toBeCloseTo(keywordBox.y, 1)
    }
    await page.screenshot({ path: info.outputPath(`data-management-date-inputs-${width}.png`), animations: 'disabled' })
  }
})

test('翻页保留自动应用的条件，日期倒序暂停查询且可修正', async ({ page }) => {
  await open(page)
  const requests: URL[] = []
  let failNext = false
  await page.route('**/api/patients/records?*', route => {
    const url = new URL(route.request().url())
    requests.push(url)
    if (failNext) { failNext = false; return route.fulfill({ status: 503, json: { detail: '暂时不可用' } }) }
    return route.fulfill({ json: { items: [], total: 41, page: Number(url.searchParams.get('page')), page_size: 20 } })
  })
  const search = page.getByRole('search', { name: '历史检查筛选' })
  const table = page.getByRole('region', { name: '历史检查', exact: true })
  const keyword = search.getByRole('searchbox', { name: '检查号或患者姓名' })
  await keyword.fill('已提交')
  await expect.poll(() => requests.at(-1)?.searchParams.get('keyword')).toBe('已提交')
  await expect(table.getByText('暂无搜索结果', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '下一页', exact: true }).click()
  await expect.poll(() => requests.at(-1)?.searchParams.get('page')).toBe('2')
  expect(requests.at(-1)?.searchParams.get('keyword')).toBe('已提交')

  failNext = true
  await keyword.fill('失败查询')
  await expect(page.locator('.el-message--error').filter({ hasText: '本地服务暂不可用' })).toBeVisible()
  await expect(table.getByRole('alert')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '重试', exact: true })).toHaveCount(0)
  await keyword.fill('恢复查询')
  await expect.poll(() => requests.length).toBe(4)
  expect(requests.at(-1)?.searchParams.get('keyword')).toBe('恢复查询')
  expect(requests.at(-1)?.searchParams.get('page')).toBe('1')

  const start = search.getByLabel('开始日期', { exact: true })
  const end = search.getByLabel('结束日期', { exact: true })
  await start.fill('2026-11-05')
  await start.press('Tab')
  await expect.poll(() => requests.at(-1)?.searchParams.get('recorded_from')).toBe('2026-11-05')
  await end.fill('2026-11-04')
  await end.press('Tab')
  await expect(search.getByText('开始日期不能晚于结束日期')).toBeVisible()
  await expect(table.getByRole('button', { name: '下一页' })).toBeDisabled()
  await end.fill('2026-02-31')
  await end.press('Tab')
  await expect(search.getByText(/请输入有效日期/)).toBeVisible()
  await search.getByRole('button', { name: '重置', exact: true }).click()
  await expect.poll(() => requests.at(-1)?.searchParams.has('keyword')).toBe(false)
  expect(requests.at(-1)?.searchParams.get('page')).toBe('1')
  expect(requests.at(-1)?.searchParams.has('recorded_from')).toBe(false)
  expect(requests.at(-1)?.searchParams.has('recorded_to')).toBe(false)
  await expect(end).toHaveValue('')
  await expect(search.getByRole('alert')).toHaveCount(0)
  await expect(table.getByText('暂无数据', { exact: true })).toBeVisible()
})

test('表格操作区只展示回放与报告及其图标', async ({ page }) => {
  await open(page)
  const table = page.getByRole('region', { name: '历史检查', exact: true })
  await expect(table.getByRole('columnheader', { name: '数据文件', exact: true })).toHaveCount(0)
  const row = table.getByRole('row').filter({ hasText: '记录管理测试' })
  await expect(row.getByRole('button')).toHaveText(['回放', '报告'])
  for (const name of ['回放', '报告']) {
    await expect(row.getByRole('button', { name, exact: true }).locator('svg')).toBeVisible()
  }
})
