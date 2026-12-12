import { expect, test } from '@playwright/test'
import { mockAcquisitionBox } from './fixtures/acquisitionBox'

test.beforeEach(async ({ page }) => {
  await mockAcquisitionBox(page, { paired: false })
  await page.route('**/api/system/controls/disk', route => route.fulfill({ json: { available_bytes: 800, used_bytes: 200, total_bytes: 1000 } }))
})

test('reading a message leaves a continuing disk fault visible', async ({ page }, info) => {
  const date = '2026-11-13T09:00:00+08:00'
  let read = false
  await page.route('**/api/auth/me', route => route.fulfill({ json: {
    id: 1, username: 'admin', role: 'admin', must_change_password: false,
  } }))
  await page.route('**/api/admin/messages*', route => route.fulfill({ json: {
    unread: read ? 0 : 1, total: 1, items: [{
      id: 'disk', kind: 'disk_low', resource: 'data', active: true, read,
      first_at: date, last_at: date, count: 2, details: { available_bytes: 1024 },
    }],
  } }))
  await page.route('**/api/admin/messages/disk/read', route => {
    read = true
    return route.fulfill({ status: 204 })
  })
  await page.goto('/#/admin/messages')
  await expect(page.getByText('数据盘空间不足', { exact: true })).toBeVisible()
  const list = page.getByRole('region', { name: '异常消息' })
  const action = list.getByRole('button', { name: '标为已读' })
  const textLeft = (element: Element) => {
    const range = document.createRange()
    range.selectNodeContents(element)
    return range.getBoundingClientRect().left
  }
  const headingLeft = () => list.getByRole('columnheader', { name: '操作' }).locator('.cell').evaluate(textLeft)
  expect.soft(await action.locator('span').evaluate(textLeft)).toBeCloseTo(await headingLeft())

  const footer = list.locator('.app-table__footer')
  const footerGap = () => footer.evaluate(el => {
    const main = el.closest('main')!
    return main.getBoundingClientRect().bottom - parseFloat(getComputedStyle(main).paddingBottom) - el.getBoundingClientRect().bottom
  })
  expect.soft(await footerGap()).toBeCloseTo(0)
  await page.setViewportSize({ width: 1280, height: 900 })
  expect.soft(await footerGap()).toBeCloseTo(0)
  await page.screenshot({ path: info.outputPath('admin-messages.png'), animations: 'disabled' })

  await action.click()
  await expect(action).toHaveCount(0)
  expect(await list.getByText('已读', { exact: true }).evaluate(textLeft)).toBeCloseTo(await headingLeft())
  await expect(list.getByRole('cell', { name: '未恢复', exact: true })).toBeVisible()
  expect(await footerGap()).toBeCloseTo(0)
})

test('查询才应用消息状态和阅读状态筛选', async ({ page }, info) => {
  await page.route('**/api/auth/me', route => route.fulfill({ json: {
    id: 1, username: 'admin', role: 'admin', must_change_password: false,
  } }))
  const requests: URLSearchParams[] = []
  await page.route('**/api/admin/messages?*', route => {
    requests.push(new URL(route.request().url()).searchParams)
    return route.fulfill({ json: { unread: 0, total: 0, items: [] } })
  })
  await page.goto('/#/admin/messages')
  for (const name of ['查询', '刷新']) {
    const button = page.getByRole('button', { name, exact: true })
    await expect(button).toHaveCSS('height', '40px')
    await expect(button).toHaveCSS('border-radius', '10px')
  }
  const filters = page.getByRole('region', { name: '异常消息' }).locator('form')
  const search = filters.getByRole('button', { name: '查询', exact: true })
  const refresh = filters.getByRole('button', { name: '刷新', exact: true })
  await expect(filters).toHaveCSS('margin-top', '0px')
  const searchBox = (await search.boundingBox())!
  const refreshBox = (await refresh.boundingBox())!
  expect(refreshBox.y).toBeCloseTo(searchBox.y)
  expect(refreshBox.x - searchBox.x - searchBox.width).toBeCloseTo(12)
  const select = async (field: string, value: string) => {
    await page.locator('.el-select').filter({ has: page.getByRole('combobox', { name: field }) }).click()
    await page.getByRole('option', { name: value, exact: true }).click()
  }
  await select('恢复状态', '已恢复')
  await select('阅读状态', '未读')
  await select('异常类型', '磁盘空间不足')
  const beforeRefresh = requests.length
  await refresh.click()
  await expect.poll(() => requests.length).toBeGreaterThan(beforeRefresh)
  expect(requests.some(query => query.has('active') || query.has('read') || query.has('kind'))).toBe(false)
  await page.getByRole('button', { name: '查询', exact: true }).click()
  await expect.poll(() => requests.some(query =>
    query.get('active') === 'false' && query.get('read') === 'false' &&
    query.get('kind') === 'disk_low' && query.get('page') === '1',
  )).toBe(true)
  await expect(page.getByRole('button', { name: '查询', exact: true })).toBeEnabled()
  await expect(page.getByText('暂无搜索结果', { exact: true })).toBeVisible()
  await expect(page.locator('.app-table .el-loading-mask')).toBeHidden()
  await page.mouse.move(0, 0)
  await page.screenshot({ path: info.outputPath('admin-message-filters.png'), animations: 'disabled' })
  await page.setViewportSize({ width: 390, height: 800 })
  await expect(page.getByRole('navigation', { name: '管理后台导航' })).toHaveCSS('width', '112px')
  await expect(search).toBeInViewport()
  await expect(refresh).toBeInViewport()
  expect((await refresh.boundingBox())!.y).toBeCloseTo((await search.boundingBox())!.y)
  await page.screenshot({ path: info.outputPath('admin-message-filters-narrow.png'), animations: 'disabled' })
})
