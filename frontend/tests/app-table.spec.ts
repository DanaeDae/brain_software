import { expect, test } from '@playwright/test'

test('独立复用表格无需工作站样式即可保持标准尺寸、分页和状态显示', async ({ page }, testInfo) => {
  await page.goto('/tests/fixtures/app-table.html')
  const table = page.getByRole('region', { name: '独立分页表格' })
  const plain = page.getByRole('region', { name: '无分页表格' })
  await expect(table.getByText('测试记录1', { exact: true })).toBeVisible()
  for (const region of [table, plain]) {
    await expect(region.locator('th.el-table__cell').first()).toHaveCSS('height', '40px')
    await expect(region.locator('td.el-table__cell').first()).toHaveCSS('height', '50px')
    await expect(region.locator('td .cell').first()).toHaveCSS('font-size', '14px')
  }
  await expect(table.locator('.app-table__footer')).toHaveCSS('height', '48px')
  await expect(table.getByRole('button', { name: '下一页' })).toHaveCSS('height', '32px')
  await expect(plain.locator('.el-pagination')).toHaveCount(0)
  expect(await plain.locator('.el-scrollbar__wrap').first().evaluate(el => el.scrollWidth > el.clientWidth)).toBe(true)
  await table.getByRole('row').filter({ hasText: '测试记录1', hasNotText: '测试记录10' }).first().click()
  await expect(table.getByRole('row').filter({ hasText: '测试记录1', hasNotText: '测试记录10' }).first().locator('td').first()).toHaveCSS('background-color', 'rgb(235, 240, 255)')
  await table.getByLabel('第 2 页', { exact: true }).click()
  await expect(table.getByText('测试记录21', { exact: true })).toBeVisible()
  await expect(table.getByLabel('第 2 页', { exact: true })).toHaveAttribute('aria-current', 'true')
  await expect(table.getByText('测试记录1', { exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: '切换加载' }).click()
  await expect(table.getByRole('status')).toContainText('正在加载')
  await expect(table.getByRole('button', { name: '上一页' })).toBeDisabled()
  await page.getByRole('button', { name: '切换加载' }).click()
  await page.getByRole('button', { name: '切换错误' }).click()
  await expect(table.getByRole('status')).toContainText('测试加载失败')
  await page.getByRole('button', { name: '清空数据' }).click()
  await expect(table.getByRole('alert')).toContainText('测试加载失败')
  await page.getByRole('button', { name: '切换错误' }).click()
  await expect(table.getByText('暂无数据', { exact: true })).toBeVisible()
  const image = table.locator('.el-empty__image img')
  await expect(image).toHaveAttribute('src', /table-empty.*\.svg/)
  await expect(image).toHaveCSS('width', '146px')
  await expect(image).toHaveCSS('height', '107px')
  const empty = (await table.locator('.el-table__empty-block').boundingBox())!
  const art = (await image.boundingBox())!
  const caption = (await table.getByText('暂无数据', { exact: true }).boundingBox())!
  expect(art.x + art.width / 2).toBeCloseTo(empty.x + empty.width / 2, 0)
  expect((art.y + caption.y + caption.height) / 2).toBeCloseTo(empty.y + empty.height / 2, 0)
  await page.getByRole('button', { name: '切换筛选' }).click()
  await expect(table.getByText('暂无搜索结果', { exact: true })).toBeVisible()
  await expect(image).toHaveAttribute('src', /table-no-results.*\.png/)
  await page.getByRole('button', { name: '切换加载' }).click()
  await expect(image).toHaveCount(0)
  await page.getByRole('button', { name: '切换加载' }).click()
  await page.screenshot({ path: testInfo.outputPath('standalone-tables.png'), animations: 'disabled' })
  await table.evaluate(el => { (el as HTMLElement).style.height = '220px' })
  await expect.poll(async () => (await image.boundingBox())!.height).toBeLessThan(107)
  const compactBody = (await table.locator('.el-table__body-wrapper').boundingBox())!
  const compactArt = (await image.boundingBox())!
  const compactCaption = (await table.getByText('暂无搜索结果', { exact: true }).boundingBox())!
  expect(compactArt.y).toBeGreaterThanOrEqual(compactBody.y)
  expect(compactCaption.y + compactCaption.height).toBeLessThanOrEqual(compactBody.y + compactBody.height)
})

test('窄表格的大量分页仍能完整操作', async ({ page }) => {
  await page.goto('/tests/fixtures/app-table.html?rows=240')
  const table = page.getByRole('region', { name: '独立分页表格' })
  await table.evaluate(el => { (el as HTMLElement).style.width = '300px' })
  const next = table.getByRole('button', { name: '下一页' })
  const bounds = await table.boundingBox()
  const button = await next.boundingBox()
  expect(button!.x + button!.width).toBeLessThanOrEqual(bounds!.x + bounds!.width)
  await next.click()
  await expect(table.getByText('测试记录21', { exact: true })).toBeVisible()
})
