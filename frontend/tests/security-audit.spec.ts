import { expect, test } from '@playwright/test'
import { mockAcquisitionBox } from './fixtures/acquisitionBox'

test.use({ timezoneId: 'Asia/Shanghai' })

test('administrator can filter and inspect audit records', async ({ page }, info) => {
  await page.setViewportSize({ width: 1720, height: 900 })
  await page.clock.setFixedTime(new Date('2026-11-13T02:00:00.000Z'))
  let actor: string | null = null
  let queries = 0
  let filters = new URLSearchParams()
  let exportedFilters = new URLSearchParams()
  await mockAcquisitionBox(page, { paired: false })
  await page.route('**/api/admin/messages?*', route => route.fulfill({ json: { items: [], total: 0, unread: 0 } }))
  await page.route('**/api/system/controls/disk', route => route.fulfill({ json: { available_bytes: 800, used_bytes: 200, total_bytes: 1000 } }))
  await page.route('**/api/auth/me', route => route.fulfill({ json: {
    id: 1, username: 'admin', role: 'admin', must_change_password: false, advanced_access: true,
  } }))
  await page.route('**/api/admin/audit/events?*', route => {
    queries++
    filters = new URL(route.request().url()).searchParams
    actor = filters.get('actor')
    return route.fulfill({ json: {
      items: actor === '无匹配操作者' ? [] : [{ seq: 1, occurred_at: '2026-11-13T09:00:00+08:00', actor_type: 'account',
        actor: 'doctor', source: 'local', action: 'record.download', object_type: 'record',
        object_id: '42', result: 'interrupted' },
      { seq: 2, occurred_at: '2026-11-13T09:10:00+08:00', actor_type: 'account',
        actor: 'admin', source: 'local', action: 'device.firmware_upgrade', object_type: 'device',
        object_id: 'AB_EEG_9F817360', result: 'success' }],
      total: actor === '无匹配操作者' ? 0 : 2, coverage_from: '2026-11-13T09:00:00+08:00', status: { state: 'ready', missing_count: 0 },
    } })
  })
  await page.route('**/api/admin/audit/verify', route => route.fulfill({ json: { healthy: true } }))
  await page.route('**/api/admin/audit/export?*', route => {
    exportedFilters = new URL(route.request().url()).searchParams
    return route.fulfill({ contentType: 'text/csv', body: 'actor\ndoctor\n' })
  })
  await page.goto('/#/admin/audit')
  await expect(page.getByRole('heading', { name: '日志管理', exact: true })).toBeVisible()
  await expect(page.getByRole('tab', { name: '行为日志', selected: true })).toBeVisible()
  await expect(page.getByRole('cell', { name: '下载原始记录', exact: true })).toBeVisible()
  const audit = page.getByRole('region', { name: '安全审计记录' })
  const actions = audit.locator('form .admin-records-actions')
  await expect(actions.getByRole('button')).toHaveText(['查询', '重置', '核验记录', '导出审计记录'])
  for (const name of ['查询', '重置', '核验记录', '导出审计记录']) {
    const button = page.getByRole('button', { name, exact: true })
    await expect(button).toHaveCSS('height', '40px')
    await expect(button).toHaveCSS('border-radius', '10px')
  }
  await expect(page.getByRole('cell', { name: '升级采集盒固件', exact: true })).toBeVisible()
  const timeRange = audit.getByRole('combobox', { name: '时间范围', exact: true })
  await expect(timeRange).toBeVisible()
  const selectRange = async (name: string) => {
    await timeRange.press('Enter')
    await page.getByRole('option', { name, exact: true }).click()
  }
  const actorInput = page.getByRole('textbox', { name: '操作者' })
  const timeRangeField = audit.locator('.el-select').filter({
    has: page.getByRole('combobox', { name: '时间范围', exact: true }),
  })
  expect((await timeRangeField.boundingBox())!.y).toBeCloseTo((await actorInput.boundingBox())!.y)
  expect(filters.get('from')).toBe('2026-11-12T02:00:00.000Z')
  expect(filters.get('to')).toBe('2026-11-13T02:00:00.000Z')
  await page.mouse.move(0, 0)
  await page.screenshot({ path: info.outputPath('security-audit.png'), animations: 'disabled' })
  const reset = (await actions.getByRole('button', { name: '重置', exact: true }).boundingBox())!
  const verify = (await actions.getByRole('button', { name: '核验记录', exact: true }).boundingBox())!
  expect(verify.y).toBeCloseTo(reset.y)
  expect(verify.x).toBeGreaterThan(reset.x + reset.width)
  await expect.soft(page.getByText(/最早可查记录/)).toHaveCount(0)
  await selectRange('最近 7 天')
  expect(queries).toBe(1)
  await page.getByRole('textbox', { name: '操作者' }).fill('doctor')
  await page.getByRole('button', { name: '查询', exact: true }).click()
  await expect.poll(() => actor).toBe('doctor')
  expect(filters.get('from')).toBe('2026-11-06T02:00:00.000Z')
  await expect(page.getByRole('cell', { name: '中断', exact: true })).toBeVisible()
  await expect(audit.locator('.el-loading-mask')).toBeHidden()
  await selectRange('前 N 分钟')
  const minutes = audit.getByRole('spinbutton', { name: '分钟数', exact: true })
  await minutes.fill('0')
  await actions.getByRole('button', { name: '查询', exact: true }).click()
  await expect(audit.getByRole('alert')).toContainText('请输入 1 至 21600 的整数分钟数。')
  expect(queries).toBe(2)
  await minutes.fill('15')
  await minutes.press('Enter')
  await expect.poll(() => filters.get('from')).toBe('2026-11-13T01:45:00.000Z')
  await expect(audit.locator('.el-loading-mask')).toBeHidden()
  await page.mouse.move(0, 0)
  await page.screenshot({ path: info.outputPath('security-audit-minutes.png'), animations: 'disabled' })
  const previousQueries = queries
  await selectRange('自定义时间')
  const start = audit.getByRole('combobox', { name: '开始时间' })
  const end = audit.getByRole('combobox', { name: '结束时间' })
  await expect(start).toHaveValue('2026-11-13 09:45:00')
  await expect(end).toHaveValue('2026-11-13 10:00:00')
  await start.fill('2026-11-12 09:00:00')
  await start.press('Enter')
  await start.blur()
  await page.mouse.move(0, 0)
  await page.screenshot({ path: info.outputPath('security-audit-custom.png'), animations: 'disabled' })
  await actions.getByRole('button', { name: '核验记录' }).click()
  await expect(page.getByText('审计记录完整性校验通过')).toBeVisible()
  await actions.getByRole('button', { name: '导出审计记录' }).click()
  const dialog = page.getByRole('dialog', { name: '导出审计记录' })
  const download = page.waitForEvent('download')
  await dialog.getByRole('button', { name: '导出 CSV' }).click()
  expect((await download).suggestedFilename()).toBe('eeg-audit.csv')
  expect(exportedFilters.get('actor')).toBe('doctor')
  expect(exportedFilters.get('from')).toBe('2026-11-13T01:45:00.000Z')
  expect(queries).toBe(previousQueries)
  await page.setViewportSize({ width: 390, height: 800 })
  await expect(page.getByRole('button', { name: '查询', exact: true })).toBeVisible()
  await page.screenshot({ path: info.outputPath('security-audit-narrow.png'), animations: 'disabled' })
  await actorInput.fill('无匹配操作者')
  await page.getByRole('button', { name: '查询', exact: true }).click()
  await expect(audit.getByText('暂无搜索结果', { exact: true })).toBeVisible()
  expect(filters.get('from')).toBe('2026-11-12T01:00:00.000Z')
  await actions.getByRole('button', { name: '重置', exact: true }).click()
  await expect(start).toBeHidden()
  await expect(actorInput).toHaveValue('')
  await expect.poll(() => filters.get('from')).toBe('2026-11-12T02:00:00.000Z')
  expect(filters.get('actor')).toBeNull()
})
